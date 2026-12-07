"""Tests for engineering/skills/demo/scripts/demo_inspect.py and demo/verify.md (#3710)."""

from __future__ import annotations

import http.server
import importlib.util
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
DEMO_DIR = REPO / "engineering" / "skills" / "demo"
INSPECT_PATH = DEMO_DIR / "scripts" / "demo_inspect.py"
VERIFY_MD = DEMO_DIR / "verify.md"
HEAD = "a" * 40


def _load_inspect() -> Any:
    spec = importlib.util.spec_from_file_location("demo_inspect", INSPECT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


demo_inspect = _load_inspect()


class _RedirectServer(socketserver.TCPServer):
    allow_reuse_address = True


def _start_server(
    handler_cls: type[http.server.BaseHTTPRequestHandler],
) -> tuple[_RedirectServer, int]:
    server = _RedirectServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_parse_demo_comment_extracts_head_attachments_and_not_demoable_ignoring_fences() -> None:
    body = (
        "## Demo\n\n"
        "```\nHead: " + ("b" * 40) + "\nDemo: not-demoable\nReason: example\n```\n\n"
        f"Head: {HEAD}\n"
        "![shot](https://github.com/user-attachments/assets/1111-2222)\n"
        "https://github.com/user-attachments/assets/3333-4444\n"
        "https://github.com/user-attachments/assets/1111-2222\n"
    )
    parsed = demo_inspect.parse_demo_comment(body)
    assert parsed["head"] == HEAD
    assert parsed["not_demoable"] is False
    assert parsed["urls"] == [
        "https://github.com/user-attachments/assets/1111-2222",
        "https://github.com/user-attachments/assets/3333-4444",
    ]

    nd = demo_inspect.parse_demo_comment(
        f"## Demo\n\nHead: {HEAD}\nDemo: not-demoable\nReason: internal refactor\n"
    )
    assert nd["head"] == HEAD and nd["not_demoable"] is True and nd["reason"] == "internal refactor"


def test_select_demo_comment_skips_minimized_and_strangers() -> None:
    comments = [
        {
            "body": f"## Demo\n\nHead: {HEAD}\nfirst",
            "is_minimized": False,
            "author": "owner",
            "association": "OWNER",
        },
        {
            "body": f"## Demo\n\nHead: {HEAD}\noutdated",
            "is_minimized": True,
            "author": "owner",
            "association": "OWNER",
        },
        {
            "body": f"## Demo\n\nHead: {HEAD}\nstranger",
            "is_minimized": False,
            "author": "rando",
            "association": "NONE",
        },
    ]
    picked = demo_inspect.select_demo_comment("pr-author", comments)
    assert picked is not None and "first" in picked["body"]


def test_download_attachment_sends_auth_to_github_and_strips_it_on_cross_host_redirect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen_headers: list[tuple[str, str | None]] = []
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

    class _TargetHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen_headers.append(("target", self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            self.wfile.write(png_bytes)

        def log_message(self, *_args: Any) -> None:
            pass

    target_srv, target_port = _start_server(_TargetHandler)

    class _AuthHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen_headers.append(("auth", self.headers.get("Authorization")))
            self.send_response(302)
            # Redirect to localhost (distinct hostname from 127.0.0.1 in AUTH_HOSTS).
            self.send_header("Location", f"http://localhost:{target_port}/blob")
            self.end_headers()

        def log_message(self, *_args: Any) -> None:
            pass

    auth_srv, auth_port = _start_server(_AuthHandler)
    try:
        monkeypatch.setattr(demo_inspect, "AUTH_HOSTS", {"127.0.0.1"})
        entry = demo_inspect.download_attachment(
            f"http://127.0.0.1:{auth_port}/user-attachments/assets/abc",
            tmp_path,
            1,
            "secret-tok",
        )
    finally:
        auth_srv.shutdown()
        target_srv.shutdown()

    assert seen_headers == [("auth", "Bearer secret-tok"), ("target", None)]
    assert entry["kind"] == "image" and entry["mime"] == "image/png"
    assert Path(entry["path"]).name == "media-1.png"
    assert Path(entry["path"]).read_bytes() == png_bytes


def test_inspect_pr_verifies_head_handles_not_demoable_and_extracts_capped_keyframes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Head mismatch fails loudly.
    monkeypatch.setattr(
        demo_inspect,
        "fetch_pr_demo_data",
        lambda _pr: (
            HEAD,
            "me",
            [
                {
                    "body": f"## Demo\n\nHead: {'b' * 40}\nhttps://github.com/user-attachments/assets/x",
                    "is_minimized": False,
                    "author": "me",
                    "association": "OWNER",
                }
            ],
        ),
    )
    with pytest.raises(demo_inspect.InspectError, match="not PR head"):
        demo_inspect.inspect_pr(7, out_dir=tmp_path)

    # 2. Valid not-demoable succeeds with no downloads.
    monkeypatch.setattr(
        demo_inspect,
        "fetch_pr_demo_data",
        lambda _pr: (
            HEAD,
            "me",
            [
                {
                    "body": f"## Demo\n\nHead: {HEAD}\nDemo: not-demoable\nReason: refactor only\n",
                    "is_minimized": False,
                    "author": "me",
                    "association": "OWNER",
                }
            ],
        ),
    )
    nd = demo_inspect.inspect_pr(7, out_dir=tmp_path)
    assert nd["status"] == "not-demoable" and nd["reason"] == "refactor only"
    text = demo_inspect.format_manifest(nd)
    assert "Status: not-demoable" in text and "Reason: refactor only" in text

    # 3. Video attachment with native mode skips ffmpeg; both mode extracts capped keyframes.
    monkeypatch.setattr(
        demo_inspect,
        "fetch_pr_demo_data",
        lambda _pr: (
            HEAD,
            "me",
            [
                {
                    "body": f"## Demo\n\nHead: {HEAD}\nhttps://github.com/user-attachments/assets/v1\n",
                    "is_minimized": False,
                    "author": "me",
                    "association": "OWNER",
                }
            ],
        ),
    )
    monkeypatch.setattr(demo_inspect, "github_token", lambda: "tok")

    def fake_download(url: str, out_dir: Path, idx: int, _token: str | None) -> dict[str, Any]:
        p = out_dir / f"media-{idx}.mp4"
        p.write_bytes(b"\x00\x00\x00\x18ftypisom")
        return {"url": url, "path": str(p), "mime": "video/mp4", "kind": "video", "bytes": 12}

    monkeypatch.setattr(demo_inspect, "download_attachment", fake_download)
    native = demo_inspect.inspect_pr(7, out_dir=tmp_path / "native", mode="native")
    assert native["media"][0]["path"].endswith("media-1.mp4")
    assert native["media"][0]["keyframes"] == []

    # Fake ffmpeg + ffprobe producing start/mid/end + scene frames, capped at max_frames=4.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ffprobe").write_text("#!/bin/sh\necho 6.0\n")
    (bin_dir / "ffprobe").chmod(0o755)
    (bin_dir / "ffmpeg").write_text(
        "#!/bin/sh\n"
        "for last; do :; done\n"
        'case "$last" in\n'
        "  *scene-%02d.png)\n"
        '    dir="$(dirname "$last")"\n'
        '    printf "PNG" > "$dir/scene-01.png"\n'
        '    printf "PNG" > "$dir/scene-02.png"\n'
        '    printf "PNG" > "$dir/scene-03.png"\n'
        "    ;;\n"
        '  *) printf "PNG" > "$last" ;;\n'
        "esac\n"
    )
    (bin_dir / "ffmpeg").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    both = demo_inspect.inspect_pr(7, out_dir=tmp_path / "both", mode="both", max_frames=4)
    frames = both["media"][0]["keyframes"]
    assert len(frames) == 4
    assert [Path(f).name for f in frames] == ["start.png", "mid.png", "end.png", "scene-01.png"]
    manifest_text = demo_inspect.format_manifest(both)
    assert "media-1.mp4" in manifest_text and "keyframes (4):" in manifest_text

    # max_frames < 3 caps anchor frames (start/mid/end) as well.
    capped_two = demo_inspect.inspect_pr(7, out_dir=tmp_path / "cap2", mode="both", max_frames=2)
    assert [Path(f).name for f in capped_two["media"][0]["keyframes"]] == ["start.png", "mid.png"]
    capped_one = demo_inspect.inspect_pr(7, out_dir=tmp_path / "cap1", mode="both", max_frames=1)
    assert [Path(f).name for f in capped_one["media"][0]["keyframes"]] == ["start.png"]


def test_cli_json_output_and_rest_fallback_via_fake_gh(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # GraphQL fails (403); REST returns PR + comments cleanly.
    (bin_dir / "gh").write_text(
        "#!/usr/bin/env bash\n"
        'case "$*" in\n'
        '  "api graphql"*) echo "use REST" >&2; exit 1 ;;\n'
        '  "api repos/{owner}/{repo} --jq .full_name") echo "o/r" ;;\n'
        '  "api repos/{owner}/{repo}/pulls/7") echo \'{"head":{"sha":"'
        + HEAD
        + '"},"user":{"login":"me"}}\' ;;\n'
        '  "api repos/{owner}/{repo}/issues/7/comments --paginate")\n'
        '    echo \'[{"body":"## Demo\\n\\nHead: '
        + HEAD
        + '\\nDemo: not-demoable\\nReason: pure refactor","user":{"login":"me"},"author_association":"OWNER"}]\' ;;\n'
        '  "auth token") echo "tok" ;;\n'
        "  *) exit 1 ;;\n"
        "esac\n"
    )
    (bin_dir / "gh").chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"}
    done = subprocess.run(
        [sys.executable, str(INSPECT_PATH), "7", "--json"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    data = json.loads(done.stdout)
    assert data["pr"] == 7 and data["head"] == HEAD and data["status"] == "not-demoable"


def test_verify_md_is_concise_and_worker_verifier_roles_have_zero_demo_bloat() -> None:
    text = VERIFY_MD.read_text()
    lines = [line for line in text.splitlines() if line.strip()]
    assert len(lines) <= 25
    assert "demo_inspect.py" in text and "not-demoable" in text and "Demo: verified" in text
    # Zero optional demo prose embedded in worker.md or verifier.md.
    for role in ("worker.md", "verifier.md"):
        role_text = (REPO / "loop" / "skills" / "engineering-loop" / role).read_text()
        assert not re.search(r"demo_inspect|not-demoable|demo/verify\.md", role_text)
