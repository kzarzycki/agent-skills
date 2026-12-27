from __future__ import annotations

import ast
import concurrent.futures
import hashlib
import json
import os
import stat
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
COS_OPS_SRC = PLUGIN_ROOT / "cos-ops" / "src"

sys.path.insert(0, str(COS_OPS_SRC))
from cos_ops.cli import main as cli_main
from cos_ops.mcp_server import dispatch_tool, handle_request, list_tools
from cos_ops.operations import (
    ConflictError,
    CosOpsContext,
    CosOpsError,
    SecurityError,
    _atomic_write_text,
    _default_http_json,
)


@pytest.fixture
def cos_home(tmp_path: Path) -> Path:
    home = tmp_path / "cos-home"
    home.mkdir()
    (home / "cos.yml").write_text(
        "board: chief-of-staff.md\nregistry: leads.registry\ndecisions:\n  file: decisions.md\n",
        encoding="utf-8",
    )
    return home


def test_core_board_decision_registry_on_duty_and_values_flow(cos_home: Path) -> None:
    ctx = CosOpsContext(home=cos_home)

    vals = ctx.cos_values_get(key="board")
    assert vals["key"] == "board"
    assert vals["is_set"] is True

    # Board read -> optimistic etag update -> stale etag rejected + mode preserved
    board_path = cos_home / "chief-of-staff.md"
    first = ctx.cos_board_read()
    assert first["exists"] is False
    updated = ctx.cos_board_update(
        content="# Board\n\n## Active\n\n- lead-1\n",
        expected_etag=first["etag"],
    )
    assert updated["updated"] is True
    assert updated["size_warning"] is None
    assert stat.S_IMODE(board_path.stat().st_mode) == 0o644

    with pytest.raises(ConflictError, match="etag mismatch"):
        ctx.cos_board_update(content="stale write", expected_etag=first["etag"])

    # Section update + size warning
    sec = ctx.cos_board_update(
        section="Needs the owner",
        content="- Approve Phase 0 specs",
        expected_etag=updated["etag"],
    )
    read_sec = ctx.cos_board_read(section="Needs the owner")
    assert "Approve Phase 0 specs" in (read_sec["content"] or "")
    assert read_sec["etag"] == sec["etag"]

    big = ctx.cos_board_update(content="x" * 5000, expected_etag=sec["etag"])
    assert big["size_warning"] is not None

    # Decision log + digest + mark_sent
    logged = ctx.cos_decision_log(
        what="Split CoS limits into two PRs",
        why="Keep review small",
        undo="Revert PRs",
        by="cos",
    )
    assert logged["logged"] is True
    dig = ctx.cos_decision_digest(mark_sent_via="inbox")
    assert "Split CoS limits into two PRs" in dig["digest"]
    assert dig["marked_sent"] is True

    # Real supervisor registry format (<session>=<report>\t<brief>\tfollow) + lock
    ctx.cos_registry_update(
        action="follow",
        session_id="sess-1",
        report="tmp/loop/lead-1.report.md",
        brief="tmp/loop/lead-1.brief.md",
    )
    raw_reg = (cos_home / "leads.registry").read_text(encoding="utf-8")
    assert raw_reg == "sess-1=tmp/loop/lead-1.report.md\ttmp/loop/lead-1.brief.md\tfollow\n"
    assert (cos_home / "leads.registry.lock").exists()

    listed = ctx.cos_registry_list()
    assert listed["entries"] == [
        {
            "session_id": "sess-1",
            "report": "tmp/loop/lead-1.report.md",
            "brief": "tmp/loop/lead-1.brief.md",
            "follow": True,
        }
    ]
    unfollowed = ctx.cos_registry_update(action="unfollow", session_id="sess-1")
    assert unfollowed["previously_present"] is True
    assert ctx.cos_registry_list()["entries"] == []

    # Invalid session_id with control chars or '=' rejected
    for bad_id in ("bad\nid", "bad\tid", "bad=id", "   "):
        with pytest.raises(CosOpsError, match="Invalid session_id"):
            ctx.cos_registry_update(action="follow", session_id=bad_id, report="r.md")

    # Replaceable on-duty async event sink pointer (multi-CoS safe via locked etag)
    duty0 = ctx.cos_on_duty_get()
    assert duty0["exists"] is False
    assert duty0["session_id"] is None
    duty1 = ctx.cos_on_duty_set(
        session_id="cos-sess-a", expected_etag=duty0["etag"], reason="initial takeover"
    )
    assert duty1["session_id"] == "cos-sess-a"
    with pytest.raises(ConflictError, match="on-duty etag mismatch"):
        ctx.cos_on_duty_set(session_id="cos-sess-b", expected_etag=duty0["etag"])
    duty2 = ctx.cos_on_duty_set(
        session_id="cos-sess-b", expected_etag=duty1["etag"], reason="handover"
    )
    assert duty2["session_id"] == "cos-sess-b"
    assert ctx.cos_on_duty_get()["session_id"] == "cos-sess-b"


def test_concurrent_etag_locks_prevent_lost_updates_on_duty_and_board(cos_home: Path) -> None:
    ctx = CosOpsContext(home=cos_home)
    initial_etag = ctx.cos_on_duty_get()["etag"]
    barrier = threading.Barrier(4)

    def claim(idx: int) -> bool:
        barrier.wait()
        try:
            ctx.cos_on_duty_set(session_id=f"cos-{idx}", expected_etag=initial_etag)
            return True
        except ConflictError:
            return False

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(claim, range(4)))
    assert results.count(True) == 1
    assert results.count(False) == 3

    # Board update lock must also serialize concurrent same-etag writes
    for trial in range(10):
        board_etag = ctx.cos_board_read()["etag"]
        board_barrier = threading.Barrier(4)

        def write_board(
            idx: int,
            *,
            _etag: str = board_etag,
            _trial: int = trial,
            _barrier: threading.Barrier = board_barrier,
        ) -> bool:
            _barrier.wait()
            try:
                ctx.cos_board_update(content=f"## Active\n- t{_trial}-{idx}\n", expected_etag=_etag)
                return True
            except ConflictError:
                return False

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            board_results = list(pool.map(write_board, range(4)))
        assert board_results.count(True) == 1
        assert board_results.count(False) == 3


def test_start_gate_hard_denies_verifier_and_worker_including_padded_and_http_hosts(
    cos_home: Path,
) -> None:
    http_calls: list[tuple[str, str]] = []

    def fake_http(method: str, url: str, *, headers: dict[str, str], body=None):
        http_calls.append((method, url))
        return {
            "hosts": [
                {"name": "manual-box", "placement": "manual", "capabilities": ["os:linux"]},
                {"name": "worker-1", "placement": "auto", "capabilities": ["os:linux"]},
            ]
        }

    (cos_home / "cos.yml").write_text(
        "server: https://orchestrator.example:6767\n", encoding="utf-8"
    )
    ctx = CosOpsContext(home=cos_home, http_json=fake_http)

    for forbidden_role in (
        "verifier",
        "worker",
        " verifier ",
        "\tworker\n",
        "roles/verifier.md",
        "roles/worker.md",
    ):
        denied = ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role=forbidden_role)
        assert denied["allowed"] is False
        assert any(
            Path(forbidden_role.strip()).stem in reason.lower() for reason in denied["reasons"]
        )
    # Hard-deny MUST short-circuit before making any network call
    assert http_calls == []

    # Even if cos.yml is invalid AND the remote server would fail, hard-deny short-circuits first
    bad_home = cos_home.parent / "bad-cos-home"
    bad_home.mkdir()
    (bad_home / "cos.yml").write_text("board: 5\n", encoding="utf-8")

    def failing_http(_method: str, _url: str, *, headers: dict[str, str], body=None):
        raise AssertionError("network must not be called on role hard-deny")

    strict_ctx = CosOpsContext(home=bad_home, http_json=failing_http)
    assert (
        strict_ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="verifier")[
            "allowed"
        ]
        is False
    )
    assert (
        strict_ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="worker")[
            "allowed"
        ]
        is False
    )

    # Manual host denied without owner_requested, fetched via HTTP (zero subprocess)
    manual = ctx.cos_start_gate_check(repo="example/repo", host="manual-box", role="lead")
    assert manual["allowed"] is False
    assert http_calls == [("GET", "https://orchestrator.example:6767/v1/hosts")]

    allowed = ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert allowed["allowed"] is True
    assert allowed["reasons"] == []


def test_start_gate_loads_auth_token_from_auth_tokens_json_fallback(
    cos_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    monkeypatch.delenv("OMNIGENT_TOKEN", raising=False)
    monkeypatch.delenv("OMNIGENT_API_TOKEN", raising=False)
    monkeypatch.delenv("OMNIGENT_RUNNER_TOKEN", raising=False)
    data_dir = tmp_path / "omnigent-data"
    data_dir.mkdir()
    monkeypatch.setenv("OMNIGENT_DATA_DIR", str(data_dir))
    (cos_home / "cos.yml").write_text(
        "server: https://orchestrator.example:6767/\n", encoding="utf-8"
    )

    seen_headers: list[dict[str, str]] = []

    def fake_http(_method: str, _url: str, *, headers: dict[str, str], body=None):
        seen_headers.append(dict(headers))
        return {"hosts": []}

    # 0. Missing auth_tokens.json file falls back gracefully (no Authorization header)
    ctx = CosOpsContext(home=cos_home, http_json=fake_http)
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert "Authorization" not in seen_headers[-1]

    # 1. Valid stored token (normalized without trailing slash) is sent as Bearer
    tokens_file = data_dir / "auth_tokens.json"
    tokens_file.write_text(
        json.dumps(
            {
                "https://orchestrator.example:6767": {
                    "token": "stored-jwt-token",
                    "expires_at": time.time() + 3600,
                }
            }
        ),
        encoding="utf-8",
    )
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert seen_headers[-1].get("Authorization") == "Bearer stored-jwt-token"

    # 1b. Missing server key (only other server present) and non-dict entry fall back gracefully
    tokens_file.write_text(
        json.dumps(
            {
                "https://other-server.example:6767": {
                    "token": "other-token",
                    "expires_at": time.time() + 3600,
                }
            }
        ),
        encoding="utf-8",
    )
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert "Authorization" not in seen_headers[-1]

    tokens_file.write_text(
        json.dumps({"https://orchestrator.example:6767": "not-a-dict"}),
        encoding="utf-8",
    )
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert "Authorization" not in seen_headers[-1]

    # 2. Trailing slash in auth_tokens.json key also matches
    tokens_file.write_text(
        json.dumps(
            {
                "https://orchestrator.example:6767/": {
                    "token": "slash-jwt-token",
                    "expires_at": time.time() + 3600,
                }
            }
        ),
        encoding="utf-8",
    )
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert seen_headers[-1].get("Authorization") == "Bearer slash-jwt-token"

    # 3. Expired token is ignored (no Authorization header)
    tokens_file.write_text(
        json.dumps(
            {
                "https://orchestrator.example:6767": {
                    "token": "expired-jwt",
                    "expires_at": time.time() - 60,
                }
            }
        ),
        encoding="utf-8",
    )
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert "Authorization" not in seen_headers[-1]

    # 4. Pointer-only record (no token) and corrupt JSON fall back gracefully
    tokens_file.write_text(
        json.dumps(
            {
                "https://orchestrator.example:6767": {
                    "auth_type": "databricks",
                    "workspace_host": "https://ws.example.com",
                }
            }
        ),
        encoding="utf-8",
    )
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert "Authorization" not in seen_headers[-1]

    tokens_file.write_text("{corrupt json", encoding="utf-8")
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert "Authorization" not in seen_headers[-1]

    # 5. Env vars take precedence over auth_tokens.json (OMNIGENT_TOKEN > OMNIGENT_API_TOKEN > file)
    tokens_file.write_text(
        json.dumps(
            {
                "https://orchestrator.example:6767": {
                    "token": "file-token",
                    "expires_at": time.time() + 3600,
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("OMNIGENT_API_TOKEN", "api-env-token")
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert seen_headers[-1].get("Authorization") == "Bearer api-env-token"

    monkeypatch.setenv("OMNIGENT_TOKEN", "primary-env-token")
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert seen_headers[-1].get("Authorization") == "Bearer primary-env-token"


def test_path_traversal_symlink_and_non_registry_targets_rejected(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("secret", encoding="utf-8")

    home = tmp_path / "home"
    home.mkdir()
    (home / "cos.yml").write_text("board: ../outside.md\n", encoding="utf-8")
    ctx = CosOpsContext(home=home)
    with pytest.raises(SecurityError, match="escapes configured cos_home jail"):
        ctx.cos_board_read()

    # Symlink escape inside cos_home
    link_home = tmp_path / "link-home"
    link_home.mkdir()
    (link_home / "cos.yml").write_text("board: board-link.md\n", encoding="utf-8")
    (link_home / "board-link.md").symlink_to(outside)
    ctx_link = CosOpsContext(home=link_home)
    with pytest.raises(SecurityError, match="escapes configured cos_home jail"):
        ctx_link.cos_board_read()

    # Registry allowlist and symlink/dir rejection tested against a VALID cos.yml
    valid_home = tmp_path / "valid-home"
    valid_home.mkdir()
    (valid_home / "cos.yml").write_text(
        "board: chief-of-staff.md\nregistry: leads.registry\n", encoding="utf-8"
    )
    (valid_home / "chief-of-staff.md").write_text("## Active\n", encoding="utf-8")
    (valid_home / "evil.registry").symlink_to(valid_home / "cos.yml")
    (valid_home / "dir.registry").mkdir()
    valid_ctx = CosOpsContext(home=valid_home)
    for bad_reg in (
        "../outside.md",
        "cos.yml",
        "chief-of-staff.md",
        "decisions.md",
        "on-duty.json",
        ".",
        "evil.registry",
        "dir.registry",
    ):
        with pytest.raises(SecurityError):
            valid_ctx.cos_registry_list(registry=bad_reg)
        with pytest.raises(SecurityError):
            valid_ctx.cos_registry_update(action="unfollow", session_id="x", registry=bad_reg)
    assert (valid_home / "cos.yml").read_text(encoding="utf-8") == (
        "board: chief-of-staff.md\nregistry: leads.registry\n"
    )


def test_atomic_write_preserves_original_on_replace_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "board.md"
    target.write_text("original", encoding="utf-8")

    def boom(_src: str, _dst: Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        _atomic_write_text(target, "corrupted")
    assert target.read_text(encoding="utf-8") == "original"
    assert list(tmp_path.iterdir()) == [target]


def test_tracker_tools_allowlist_validation_and_no_post_redirect(
    cos_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GH_TOKEN", "t")  # a tracker write refuses with no token (#4351)
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_http(
        method: str, url: str, *, headers: dict[str, str], body: dict[str, Any] | None = None
    ):
        calls.append((method, url, body))
        return {"ok": True, "url": url}

    # Disabled by default for BOTH read and issue tools
    disabled_ctx = CosOpsContext(home=cos_home, enable_tracker=False, http_json=fake_http)
    assert len(list_tools(disabled_ctx)) == 13
    with pytest.raises(SecurityError, match="disabled"):
        disabled_ctx.cos_tracker_read(repo="example/repo", kind="issue", number=1)
    with pytest.raises(SecurityError, match="disabled"):
        disabled_ctx.cos_tracker_issue(action="create", repo="example/repo", title="x")
    with pytest.raises(CosOpsError, match="Unknown or disabled tool"):
        dispatch_tool(
            disabled_ctx,
            "cos_tracker_issue",
            {"action": "create", "repo": "example/repo", "title": "x"},
        )

    # Enabled in standalone mode
    ctx = CosOpsContext(home=cos_home, enable_tracker=True, http_json=fake_http)
    assert len(list_tools(ctx)) == 15

    ctx.cos_tracker_read(repo="example/repo", kind="pr", number=42)
    ctx.cos_tracker_issue(
        action="create", repo="example/repo", title="New issue", body="Details", labels=["bug"]
    )
    ctx.cos_tracker_issue(action="comment", repo="example/repo", number=42, body="Hello")
    ctx.cos_tracker_issue(action="label", repo="example/repo", number=42, labels=["size:S"])

    assert calls[0][0] == "GET"
    assert calls[0][1] == "https://api.github.com/repos/example/repo/pulls/42"
    assert calls[1][0] == "POST"
    assert calls[1][1] == "https://api.github.com/repos/example/repo/issues"
    assert calls[2][1] == "https://api.github.com/repos/example/repo/issues/42/comments"
    assert calls[3][1] == "https://api.github.com/repos/example/repo/issues/42/labels"

    # String labels rejected instead of iterating characters
    with pytest.raises(CosOpsError, match="list of non-empty strings"):
        ctx.cos_tracker_issue(action="create", repo="example/repo", title="x", labels="bug")  # type: ignore[arg-type]

    # Forbidden actions & repo traversal/injection rejected
    for forbidden in ("merge", "merge_pr", "approve", "push", "delete"):
        with pytest.raises(SecurityError, match="forbidden"):
            ctx.cos_tracker_issue(action=forbidden, repo="example/repo", number=42)

    for bad_repo in ("example/repo/pulls/1/merge", "example/..repo", "../repo"):
        with pytest.raises(SecurityError, match="Invalid repository"):
            ctx.cos_tracker_read(repo=bad_repo, kind="issue")

    # POST redirect refused rather than downgraded to GET
    class RedirectHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.send_response(301)
            self.send_header("Location", "/redirected")
            self.end_headers()

        def log_message(self, _fmt: str, *_args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), RedirectHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(CosOpsError, match="Refusing HTTP 301 redirect on POST"):
            _default_http_json(
                "POST",
                f"http://127.0.0.1:{server.server_port}/repos/example/repo/issues",
                headers={"Content-Type": "application/json"},
                body={"title": "x"},
            )
    finally:
        server.shutdown()
        server.server_close()


def test_mcp_server_survives_unexpected_tool_errors_and_cli_subparser_flags(
    cos_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def failing_http(_method: str, _url: str, *, headers: dict[str, str], body=None):
        raise RuntimeError("network unreachable")

    (cos_home / "cos.yml").write_text(
        "server: https://orchestrator.example:6767\n", encoding="utf-8"
    )
    ctx = CosOpsContext(home=cos_home, http_json=failing_http)

    resp1 = handle_request(
        ctx,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "cos_start_gate_check", "arguments": {"repo": "a/b", "host": "h1"}},
        },
    )
    assert resp1 is not None and resp1["result"]["isError"] is True
    assert "network unreachable" in resp1["result"]["content"][0]["text"]

    # Server still handles subsequent requests cleanly
    resp2 = handle_request(
        ctx,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "cos_board_read", "arguments": {}},
        },
    )
    assert resp2 is not None and resp2["result"]["isError"] is False

    # Subparser flags accepted AFTER subcommand (cos-ops tools --home ... --enable-tracker)
    rc = cli_main(["tools", "--home", str(cos_home), "--enable-tracker"])
    assert rc == 0
    tools_out = json.loads(capsys.readouterr().out)
    assert len(tools_out) == 15


def test_source_contains_zero_shell_or_merge_endpoints() -> None:
    for py_file in (COS_OPS_SRC / "cos_ops").glob("*.py"):
        src = py_file.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "subprocess", f"unexpected subprocess import in {py_file}"
            elif isinstance(node, ast.ImportFrom):
                assert node.module != "subprocess", f"unexpected subprocess import in {py_file}"
            elif isinstance(node, ast.Attribute):
                assert node.attr not in ("system", "popen"), (
                    f"unexpected os.{node.attr} in {py_file}"
                )
        assert "/merge" not in src, f"unexpected merge endpoint in {py_file}"


@pytest.mark.slow  # spawns the stdio MCP server subprocess to prove end-to-end JSON-RPC framing
def test_stdio_mcp_roundtrip_all_core_tools(cos_home: Path) -> None:
    env = {**os.environ, "PYTHONPATH": str(COS_OPS_SRC)}
    empty_etag = hashlib.sha256(b"").hexdigest()
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "cos_values_get", "arguments": {"key": "board"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "cos_start_gate_check",
                "arguments": {"repo": "example/repo", "host": "worker-1", "role": "verifier"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "cos_board_read", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "cos_board_update",
                "arguments": {"content": "# Board\n", "expected_etag": empty_etag},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "cos_decision_log",
                "arguments": {"what": "Test decision", "why": "Smoke check", "undo": "Remove"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": "cos_decision_digest", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {
                "name": "cos_registry_update",
                "arguments": {"action": "follow", "session_id": "s1", "report": "r.md"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "cos_registry_list", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "cos_on_duty_get", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {
                "name": "cos_on_duty_set",
                "arguments": {
                    "session_id": "cos-1",
                    "expected_etag": empty_etag,
                    "reason": "claim",
                },
            },
        },
    ]
    # Also proves documented subcommand flag placement: `cos-ops mcp --home <dir>`
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "cos_ops.cli", "mcp", "--home", str(cos_home)],
        input="\n".join(json.dumps(r) for r in requests) + "\n",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(responses) == 12
    assert responses[0]["result"]["serverInfo"]["name"] == "cos-ops"
    tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
    assert "cos_board_read" in tool_names
    assert "cos_on_duty_get" in tool_names
    assert "cos_tracker_issue" not in tool_names
    for resp in responses[2:]:
        assert resp["result"]["isError"] is False, resp

    gate_result = json.loads(responses[3]["result"]["content"][0]["text"])
    assert gate_result["allowed"] is False

    # Direct dispatch unknown tool fails cleanly
    ctx = CosOpsContext(home=cos_home)
    with pytest.raises(CosOpsError, match="Unknown or disabled tool"):
        dispatch_tool(ctx, "cos_tracker_issue", {"action": "create", "repo": "a/b", "title": "x"})


def test_standalone_fallback_parity_with_in_tree_scripts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Vendored cos_values/decisions are byte-for-byte synced and _standalone start_gate matches."""
    import cos_values as real_values
    import start_gate as real_gate
    from cos_ops import _standalone

    scripts_dir = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
    vendored_dir = COS_OPS_SRC / "cos_ops" / "_vendored"
    for filename in ("cos_values.py", "decisions.py", "rules.py"):
        vendored_src = (
            (vendored_dir / filename)
            .read_text(encoding="utf-8")
            .replace(
                "from datetime import UTC, datetime", "from datetime import datetime, timezone"
            )
            .replace("datetime.now(UTC)", "datetime.now(timezone.utc)")
        )
        canonical_src = (
            (scripts_dir / filename)
            .read_text(encoding="utf-8")
            .replace(
                "from datetime import UTC, datetime", "from datetime import datetime, timezone"
            )
            .replace("datetime.now(UTC)", "datetime.now(timezone.utc)")
        )
        assert vendored_src == canonical_src, (
            f"{filename} drifted between scripts/ and cos_ops/_vendored/"
        )

    # Full cos_values schema works (including hygiene.repos, parked) and wrong types fail closed
    rich = tmp_path / "rich"
    rich.mkdir()
    (rich / "cos.yml").write_text(
        "board: chief-of-staff.md\n"
        "registry: leads.registry\n"
        "hygiene:\n"
        "  repos:\n"
        "    - example/repo\n"
        "parked:\n"
        "  - item: deferred\n",
        encoding="utf-8",
    )
    loaded = real_values.load(home=rich)
    assert loaded.get("hygiene.repos") == ["example/repo"]

    bad_type = tmp_path / "bad-type"
    bad_type.mkdir()
    (bad_type / "cos.yml").write_text("board: 5\n", encoding="utf-8")
    with pytest.raises(real_values.ValuesError):
        real_values.load(home=bad_type)

    # Valid config: _standalone.start_gate_refusals matches real start_gate.refusals
    good = tmp_path / "good"
    good.mkdir()
    (good / "cos.yml").write_text(
        "board: chief-of-staff.md\n"
        "registry: leads.registry\n"
        "managers:\n"
        "  - scope: [example/repo]\n"
        "    registry: mgr.registry\n"
        "    board: mgr.md\n",
        encoding="utf-8",
    )
    rv = real_values.load(home=good)
    hosts = [
        {"name": "box", "host_id": "1", "capabilities": ["orchestration"], "placement": "manual"}
    ]
    assert bool(
        real_gate.refusals(rv, repo="example/repo", host="box", role="lead", hosts=hosts)
    ) == bool(
        _standalone.start_gate_refusals(
            rv, repo="example/repo", host="box", role="lead", hosts=hosts
        )
    )
    assert bool(
        real_gate.refusals(rv, repo="example/repo", host="other", role="lead", hosts=hosts)
    ) == bool(
        _standalone.start_gate_refusals(
            rv, repo="example/repo", host="other", role="lead", hosts=hosts
        )
    )

    # _load_hosts forwards Bearer token when OMNIGENT_TOKEN is set
    seen_headers: list[dict[str, str]] = []

    def fake_http(method: str, url: str, *, headers: dict[str, str], body=None):
        seen_headers.append(headers)
        return {"hosts": []}

    (good / "cos.yml").write_text("server: https://orchestrator.example:6767\n", encoding="utf-8")
    monkeypatch.setenv("OMNIGENT_TOKEN", "test-token-value")
    ctx = CosOpsContext(home=good, http_json=fake_http)
    ctx.cos_start_gate_check(repo="example/repo", host="box", role="lead")
    assert seen_headers[0].get("Authorization") == "Bearer test-token-value"


# ── #4400: a lean cos_registry_list, and the runner's token on GET /v1/hosts


def _write_state(home: Path, state: dict[str, Any]) -> None:
    (home / "leads.registry").write_text("sess-1\treport=r.md\tfollow\n", encoding="utf-8")
    (home / "leads.state.json").write_text(json.dumps(state), encoding="utf-8")


def test_registry_list_omits_history_unless_asked(cos_home: Path) -> None:
    state = {
        "schema": "cos-state/1",
        "leads": {"sess-1": {"status": "running"}},
        "events": {f"ref-{n}": {"sha": "a" * 40, "told": True} for n in range(500)},
        "cards": {"sess-1:question_1": 1765000000},
        "attention": [{"id": "e1", "text": "PR #1 waits for a go"}],
    }
    _write_state(cos_home, state)
    ctx = CosOpsContext(home=cos_home)

    lean = ctx.cos_registry_list()
    assert lean["entries"][0]["session_id"] == "sess-1"
    assert lean["state"] == {"cards": state["cards"], "attention": state["attention"]}
    assert len(json.dumps(lean)) < len(json.dumps(state)) // 10

    assert ctx.cos_registry_list(include_history=True)["state"] == state
    via_mcp = dispatch_tool(ctx, "cos_registry_list", {"include_history": True})
    assert via_mcp["state"]["events"] == state["events"]
    schema = next(t for t in list_tools(ctx) if t["name"] == "cos_registry_list")["inputSchema"]
    assert schema["properties"]["include_history"] == {"type": "boolean"}


def test_registry_list_with_no_state_file_or_an_old_one(cos_home: Path) -> None:
    ctx = CosOpsContext(home=cos_home)
    assert ctx.cos_registry_list()["state"] is None
    _write_state(cos_home, {"schema": "cos-state/1", "events": {}})
    assert ctx.cos_registry_list()["state"] == {}


def test_start_gate_sends_the_runner_token_a_restricted_session_holds(
    cos_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("OMNIGENT_TOKEN", "OMNIGENT_API_TOKEN", "OMNIGENT_RUNNER_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    data_dir = tmp_path / "no-login"  # a restricted session: no auth_tokens.json at all
    data_dir.mkdir()
    monkeypatch.setenv("OMNIGENT_DATA_DIR", str(data_dir))
    (cos_home / "cos.yml").write_text(
        "server: https://orchestrator.example:6767\n", encoding="utf-8"
    )
    seen: list[tuple[str, dict[str, str]]] = []

    def fake_http(_method: str, url: str, *, headers: dict[str, str], body=None):
        seen.append((url, dict(headers)))
        return {"hosts": [{"name": "worker-1", "host_id": "h1", "status": "online"}]}

    ctx = CosOpsContext(home=cos_home, http_json=fake_http)
    monkeypatch.setenv("OMNIGENT_RUNNER_TOKEN", " runner-token \n")
    assert ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")["allowed"]
    assert seen[-1] == (
        "https://orchestrator.example:6767/v1/hosts",
        {"Accept": "application/json", "Authorization": "Bearer runner-token"},
    )

    # an explicit token still wins over the runner's
    monkeypatch.setenv("OMNIGENT_API_TOKEN", "explicit-token")
    ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert seen[-1][1]["Authorization"] == "Bearer explicit-token"


# ── #5494: typed rule ledger tools (cos_rules_list / cos_rules_active)


def test_cos_rules_list_and_active_tools(cos_home: Path) -> None:
    (cos_home / "rules.yml").write_text(
        "rules:\n"
        "  - id: global-rule\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Keep boards short.\n"
        "    source: chat 2026-11-01\n"
        "  - id: expired-rule\n"
        "    scope: global\n"
        "    kind: temporary\n"
        "    rule: Pause deploys.\n"
        "    source: chat 2026-11-10\n"
        "    expires: 2026-11-20T00:00:00Z\n",
        encoding="utf-8",
    )
    proj_dir = cos_home / "projects" / "alpha"
    proj_dir.mkdir(parents=True)
    (proj_dir / "rules.yml").write_text(
        "rules:\n"
        "  - id: alpha-wa\n"
        "    scope: alpha\n"
        "    kind: workaround\n"
        "    rule: Skip flaky job.\n"
        "    source: issue example/alpha#9\n"
        "    until_closed: example/alpha#9\n",
        encoding="utf-8",
    )

    ctx = CosOpsContext(home=cos_home)
    listed = dispatch_tool(ctx, "cos_rules_list", {"now": "2026-11-25T12:00:00Z"})
    assert listed["errors"] == []
    assert [r["id"] for r in listed["rules"]] == ["global-rule", "expired-rule", "alpha-wa"]

    active = dispatch_tool(
        ctx, "cos_rules_active", {"scope": "alpha", "now": "2026-11-25T12:00:00Z"}
    )
    assert active["scope"] == "alpha"
    assert [r["id"] for r in active["rules"]] == ["global-rule", "alpha-wa"]

    # Path traversal in scope is refused by the jail
    for bad_scope in ("../outside", "alpha/beta", ".."):
        with pytest.raises(SecurityError, match="Invalid rule scope"):
            ctx.cos_rules_active(scope=bad_scope)


def test_cos_rules_update_add_update_retire_supersede_and_jail(
    cos_home: Path, tmp_path: Path
) -> None:
    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"

    # 1. Add global and project rules
    added = dispatch_tool(
        ctx,
        "cos_rules_update",
        {
            "action": "add",
            "id": "global-policy",
            "scope": "global",
            "kind": "permanent",
            "rule": "Keep boards short.",
            "source": "chat 2026-11-25",
            "now": now,
        },
    )
    assert added["action"] == "add"
    assert added["rule"]["id"] == "global-policy"

    # Schema validation errors are rejected
    with pytest.raises(CosOpsError, match="until_closed"):
        dispatch_tool(
            ctx,
            "cos_rules_update",
            {
                "action": "add",
                "id": "bad-wa",
                "scope": "alpha",
                "kind": "workaround",
                "rule": "Broken workaround.",
                "source": "chat 2026-11-25",
                "until_closed": "TBD",
                "now": now,
            },
        )

    # 2. Update existing rule
    updated = dispatch_tool(
        ctx,
        "cos_rules_update",
        {
            "action": "update",
            "id": "global-policy",
            "rule": "Keep boards under 4 KB.",
            "confirmed_at": "2026-11-25",
            "now": now,
        },
    )
    assert updated["rule"]["rule"] == "Keep boards under 4 KB."
    assert updated["rule"]["confirmed_at"] == "2026-11-25"

    # 3. Supersede replaces and archives the old rule atomically
    superseded = dispatch_tool(
        ctx,
        "cos_rules_update",
        {
            "action": "supersede",
            "id": "global-policy-v2",
            "scope": "global",
            "kind": "permanent",
            "rule": "Keep boards under 3 KB.",
            "source": "chat 2026-11-25",
            "supersedes": ["global-policy"],
            "now": now,
        },
    )
    assert superseded["retired_ids"] == ["global-policy"]
    assert superseded["archive_file"] == "archive/rules-2026-11-25.yml"
    active = dispatch_tool(ctx, "cos_rules_active", {"scope": "global", "now": now})
    assert [r["id"] for r in active["rules"]] == ["global-policy-v2"]

    # 4. Retire archives and removes the rule
    retired = dispatch_tool(
        ctx,
        "cos_rules_update",
        {
            "action": "retire",
            "id": "global-policy-v2",
            "reason": "no longer needed",
            "now": now,
        },
    )
    assert retired["action"] == "retire"
    assert dispatch_tool(ctx, "cos_rules_active", {"scope": "global", "now": now})["rules"] == []

    # 5. Active conflict is rejected without modifying rules.yml (F16)
    dispatch_tool(
        ctx,
        "cos_rules_update",
        {
            "action": "add",
            "id": "live-base",
            "scope": "global",
            "kind": "permanent",
            "rule": "Active base rule.",
            "source": "chat 2026-11-25",
            "now": now,
        },
    )
    ledger_path = cos_home / "rules.yml"
    ledger_before = ledger_path.read_text(encoding="utf-8")
    with pytest.raises(CosOpsError, match="unresolved supersedes conflict"):
        dispatch_tool(
            ctx,
            "cos_rules_update",
            {
                "action": "add",
                "id": "conflicting-add",
                "scope": "global",
                "kind": "permanent",
                "rule": "Attempts to supersede active rule via add.",
                "source": "chat 2026-11-25",
                "supersedes": ["live-base"],
                "now": now,
            },
        )
    assert ledger_path.read_text(encoding="utf-8") == ledger_before

    # 6. Symlinked project rule file escaping cos_home is refused by resolved-path jail (F16)
    outside = tmp_path / "outside-rules.yml"
    outside_before = "rules: []\n"
    outside.write_text(outside_before, encoding="utf-8")
    evil_dir = cos_home / "projects" / "evil"
    evil_dir.mkdir(parents=True)
    (evil_dir / "rules.yml").symlink_to(outside)
    with pytest.raises(SecurityError, match="escapes configured cos_home jail"):
        ctx.cos_rules_list(now=now)
    with pytest.raises(SecurityError, match="escapes configured cos_home jail"):
        ctx.cos_rules_active(scope="evil", now=now)
    with pytest.raises(SecurityError, match="escapes configured cos_home jail"):
        ctx.cos_rules_update(
            action="add",
            id="evil-rule",
            scope="evil",
            kind="permanent",
            rule="Must not write outside jail.",
            source="chat 2026-11-25",
            now=now,
        )
    with pytest.raises(SecurityError, match="escapes configured cos_home jail"):
        ctx.cos_rules_update(
            action="add",
            id="global-blocked-by-evil-symlink",
            scope="global",
            kind="permanent",
            rule="Global add must also fail when an unrelated project ledger symlink escapes jail.",
            source="chat 2026-11-25",
            now=now,
        )
    assert outside.read_text(encoding="utf-8") == outside_before
    assert ledger_path.read_text(encoding="utf-8") == ledger_before


def test_cos_rules_update_rejects_bidirectional_supersedes_conflicts(cos_home: Path) -> None:
    """F4: cos_rules_update validates the full proposed ledger bidirectionally like rules.py check."""
    from cos_ops.operations import _rules

    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    ledger_path = cos_home / "rules.yml"

    # Seed an expired rule and an active replacement that supersedes it (valid state)
    ledger_path.write_text(
        "rules:\n"
        "  - id: old-temp\n"
        "    scope: global\n"
        "    kind: temporary\n"
        "    rule: Old temporary rule.\n"
        "    source: chat 2026-11-10\n"
        "    expires: 2026-11-20T00:00:00Z\n"
        "  - id: new-replacement\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Active replacement.\n"
        "    source: chat 2026-11-21\n"
        "    supersedes:\n"
        "      - old-temp\n"
        "      - retired-target\n",
        encoding="utf-8",
    )
    assert _rules.check_home(cos_home, now=now)["ok"] is True
    before = ledger_path.read_text(encoding="utf-8")

    # 1. Extending expires on old-temp would make it active alongside new-replacement -> rejected
    with pytest.raises(CosOpsError, match="unresolved supersedes conflict"):
        ctx.cos_rules_update(
            action="update",
            id="old-temp",
            expires="2026-12-01T00:00:00Z",
            now=now,
        )
    assert ledger_path.read_text(encoding="utf-8") == before
    assert _rules.check_home(cos_home, now=now)["ok"] is True

    # 2. Adding retired-target (already named by active new-replacement) -> rejected
    with pytest.raises(CosOpsError, match="unresolved supersedes conflict"):
        ctx.cos_rules_update(
            action="add",
            id="retired-target",
            scope="global",
            kind="permanent",
            rule="Re-introduced target.",
            source="chat 2026-11-25",
            now=now,
        )
    assert ledger_path.read_text(encoding="utf-8") == before
    assert _rules.check_home(cos_home, now=now)["ok"] is True


def test_cos_rules_retire_readded_id_preserves_both_archive_records(cos_home: Path) -> None:
    """F1: retiring a re-added rule with the same id preserves both distinct archive entries."""
    import yaml

    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"

    ctx.cos_rules_update(
        action="add",
        id="same-id",
        scope="global",
        kind="permanent",
        rule="Original rule text.",
        source="chat 2026-11-25",
        now=now,
    )
    ctx.cos_rules_update(action="retire", id="same-id", reason="first retire", now=now)

    ctx.cos_rules_update(
        action="add",
        id="same-id",
        scope="global",
        kind="permanent",
        rule="Updated distinct rule text.",
        source="chat 2026-11-25",
        now=now,
    )
    ctx.cos_rules_update(action="retire", id="same-id", reason="second retire", now=now)

    archive_file = cos_home / "archive" / "rules-2026-11-25.yml"
    archived = yaml.safe_load(archive_file.read_text(encoding="utf-8"))["rules"]
    assert [r["rule"] for r in archived] == [
        "Original rule text.",
        "Updated distinct rule text.",
    ]


def test_prune_preserves_concurrent_cos_rules_update_add(cos_home: Path) -> None:
    """F14: a rule added via cos_rules_update during prune's forge lookup survives prune intact."""
    from cos_ops.operations import _rules

    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    ctx.cos_rules_update(
        action="add",
        id="closing-workaround",
        scope="global",
        kind="workaround",
        rule="Skip flaky test while upstream is broken.",
        source="issue org/repo#42",
        until_closed="org/repo#42",
        now=now,
    )

    def _forge_with_concurrent_add(ref: str) -> str:
        assert ref == "org/repo#42"
        ctx.cos_rules_update(
            action="add",
            id="concurrently-added-rule",
            scope="global",
            kind="permanent",
            rule="Added mid-prune via MCP.",
            source="chat 2026-11-25",
            now=now,
        )
        return "closed"

    res = _rules.prune_home(cos_home, now=now, forge_checker=_forge_with_concurrent_add)
    assert [a["id"] for a in res["archived"]] == ["closing-workaround"]

    active = ctx.cos_rules_active(scope="global", now=now)
    assert [r["id"] for r in active["rules"]] == ["concurrently-added-rule"]


def test_cos_rules_update_refuses_archive_symlink_to_live_ledger(cos_home: Path) -> None:
    """F13: retire and supersede refuse when the daily archive symlink points at a live ledger."""
    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    ctx.cos_rules_update(
        action="add",
        id="live-rule",
        scope="global",
        kind="permanent",
        rule="Must never be erased by an archive symlink.",
        source="chat 2026-11-25",
        now=now,
    )
    ledger_path = cos_home / "rules.yml"
    ledger_before = ledger_path.read_text(encoding="utf-8")

    archive_dir = cos_home / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    daily_archive = archive_dir / "rules-2026-11-25.yml"
    daily_archive.symlink_to(ledger_path)

    with pytest.raises(CosOpsError, match="live rules ledger"):
        ctx.cos_rules_update(action="retire", id="live-rule", reason="try retire", now=now)
    assert ledger_path.read_text(encoding="utf-8") == ledger_before
    assert [r["id"] for r in ctx.cos_rules_active(scope="global", now=now)["rules"]] == [
        "live-rule"
    ]

    with pytest.raises(CosOpsError, match="live rules ledger"):
        ctx.cos_rules_update(
            action="supersede",
            id="live-rule-v2",
            scope="global",
            kind="permanent",
            rule="Replacement must not run when archive symlink targets live ledger.",
            source="chat 2026-11-25",
            supersedes=["live-rule"],
            now=now,
        )
    assert ledger_path.read_text(encoding="utf-8") == ledger_before
    assert [r["id"] for r in ctx.cos_rules_active(scope="global", now=now)["rules"]] == [
        "live-rule"
    ]


def test_cos_rules_retire_validates_remaining_supersedes_conflicts(cos_home: Path) -> None:
    """F19: retire succeeds when resolving a conflict and fails when leaving an unrelated conflict."""
    from cos_ops.operations import _rules

    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    ledger_path = cos_home / "rules.yml"
    ledger_path.write_text(
        "rules:\n"
        "  - id: base-a\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Base rule with an active conflict.\n"
        "    source: chat 2026-11-01\n"
        "  - id: repl-a\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Replacement conflicting with base-a.\n"
        "    source: chat 2026-11-10\n"
        "    supersedes:\n"
        "      - base-a\n"
        "  - id: unrelated-rule\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Unrelated active rule.\n"
        "    source: chat 2026-11-15\n",
        encoding="utf-8",
    )
    before = ledger_path.read_text(encoding="utf-8")
    archive_file = cos_home / "archive" / "rules-2026-11-25.yml"

    # Retiring an unrelated rule leaves the base-a/repl-a conflict -> fails before any write
    with pytest.raises(CosOpsError, match="unresolved supersedes conflict"):
        ctx.cos_rules_update(action="retire", id="unrelated-rule", now=now)
    assert ledger_path.read_text(encoding="utf-8") == before
    assert not archive_file.exists()

    # Retiring base-a resolves the conflict -> succeeds
    retired = ctx.cos_rules_update(action="retire", id="base-a", reason="resolve conflict", now=now)
    assert retired["action"] == "retire"
    assert retired["id"] == "base-a"
    assert _rules.check_home(cos_home, now=now)["ok"] is True
    assert [r["id"] for r in ctx.cos_rules_active(scope="global", now=now)["rules"]] == [
        "repl-a",
        "unrelated-rule",
    ]


def test_cos_rules_supersede_rejects_remaining_active_rule_superseding_new_id(
    cos_home: Path,
) -> None:
    """F22: supersede rejects when a remaining active rule supersedes the newly introduced ID."""
    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    ledger_path = cos_home / "rules.yml"
    ledger_path.write_text(
        "rules:\n"
        "  - id: old-rule\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Original rule to be superseded.\n"
        "    source: chat 2026-11-01\n"
        "  - id: blocker-rule\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Already supersedes new-rule.\n"
        "    source: chat 2026-11-10\n"
        "    supersedes:\n"
        "      - new-rule\n",
        encoding="utf-8",
    )
    before = ledger_path.read_text(encoding="utf-8")
    archive_file = cos_home / "archive" / "rules-2026-11-25.yml"

    with pytest.raises(CosOpsError, match="unresolved supersedes conflict"):
        ctx.cos_rules_update(
            action="supersede",
            id="new-rule",
            scope="global",
            kind="permanent",
            rule="Attempts to introduce an ID already superseded by blocker-rule.",
            source="chat 2026-11-25",
            supersedes=["old-rule"],
            now=now,
        )
    assert ledger_path.read_text(encoding="utf-8") == before
    assert not archive_file.exists()
    assert [r["id"] for r in ctx.cos_rules_active(scope="global", now=now)["rules"]] == [
        "old-rule",
        "blocker-rule",
    ]


def test_cos_rules_supersede_refuses_dangling_archive_symlink_to_new_project_ledger(
    cos_home: Path,
) -> None:
    """F13/F18: supersede into new project alpha refuses dangling daily archive symlink to absent projects/alpha/rules.yml."""
    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    ledger_path = cos_home / "rules.yml"
    ledger_path.write_text(
        "rules:\n"
        "  - id: old\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Global rule that must remain intact when archive symlink targets absent project ledger.\n"
        "    source: chat 2026-11-01\n",
        encoding="utf-8",
    )
    before = ledger_path.read_text(encoding="utf-8")
    alpha_dir = cos_home / "projects" / "alpha"
    assert not alpha_dir.exists()

    archive_dir = cos_home / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_link = archive_dir / "rules-2026-11-25.yml"
    archive_link.symlink_to(alpha_dir / "rules.yml")

    with pytest.raises(CosOpsError, match="live rules ledger"):
        ctx.cos_rules_update(
            action="supersede",
            id="new-alpha",
            scope="alpha",
            kind="permanent",
            rule="Attempts to supersede global old into new project alpha.",
            source="chat 2026-11-25",
            supersedes=["old"],
            now=now,
        )

    assert not alpha_dir.exists()
    assert ledger_path.read_text(encoding="utf-8") == before
    assert [r["id"] for r in ctx.cos_rules_active(scope="global", now=now)["rules"]] == ["old"]


def test_cos_rules_retire_holds_shared_rules_flock_during_writes(
    cos_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F20: cos_rules_update(action='retire') holds the exact same <home>/.rules.lock flock as rules.py."""
    import fcntl

    from cos_ops.operations import _rules

    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    ledger_path = cos_home / "rules.yml"
    ledger_path.write_text(
        "rules:\n"
        "  - id: retire-me\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Rule retired while verifying shared flock.\n"
        "    source: chat 2026-11-01\n",
        encoding="utf-8",
    )
    lock_file = cos_home / ".rules.lock"
    assert _rules.RULES_LOCK_NAME == ".rules.lock"
    real_atomic_write = _rules._atomic_write_yaml
    locked_writes: list[Path] = []

    def _checking_atomic_write(path: Path, payload: object) -> None:
        with lock_file.open("a+", encoding="utf-8") as probe, pytest.raises(BlockingIOError):
            fcntl.flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        locked_writes.append(path.resolve())
        real_atomic_write(path, payload)

    monkeypatch.setattr(_rules, "_atomic_write_yaml", _checking_atomic_write)

    res = ctx.cos_rules_update(action="retire", id="retire-me", reason="cleanup", now=now)
    assert res["action"] == "retire"
    expected_archive = (cos_home / "archive" / "rules-2026-11-25.yml").resolve()
    assert expected_archive in locked_writes
    assert ledger_path.resolve() in locked_writes

    with lock_file.open("a+", encoding="utf-8") as probe:
        fcntl.flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(probe.fileno(), fcntl.LOCK_UN)


@pytest.mark.parametrize("layout", ["projects_symlink", "project_entry_dangling_symlink"])
@pytest.mark.parametrize("action", ["supersede", "retire"])
def test_cos_rules_update_refuses_archive_symlink_across_symlinked_projects(
    cos_home: Path, layout: str, action: str
) -> None:
    """F13: supersede and retire refuse daily archive symlink -> projects/alpha/rules.yml under symlinked projects layouts."""
    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    ledger_path = cos_home / "rules.yml"
    ledger_path.write_text(
        "rules:\n"
        "  - id: old\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Global rule that must remain intact when archive symlink targets symlinked project ledger.\n"
        "    source: chat 2026-11-01\n",
        encoding="utf-8",
    )
    before = ledger_path.read_text(encoding="utf-8")

    if layout == "projects_symlink":
        store = cos_home / "store"
        store.mkdir()
        (cos_home / "projects").symlink_to("store")
        absent_target = store / "alpha"
    else:
        projects_dir = cos_home / "projects"
        projects_dir.mkdir()
        (projects_dir / "alpha").symlink_to("../alpha-data")
        absent_target = cos_home / "alpha-data"

    assert not absent_target.exists()

    archive_dir = cos_home / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_link = archive_dir / "rules-2026-11-25.yml"
    archive_link.symlink_to(cos_home / "projects" / "alpha" / "rules.yml")

    with pytest.raises(CosOpsError, match="live rules ledger"):
        if action == "supersede":
            ctx.cos_rules_update(
                action="supersede",
                id="new-alpha",
                scope="alpha",
                kind="permanent",
                rule="Attempts to supersede global old into symlinked project alpha.",
                source="chat 2026-11-25",
                supersedes=["old"],
                now=now,
            )
        else:
            ctx.cos_rules_update(
                action="retire",
                id="old",
                reason="cleanup",
                now=now,
            )

    assert not absent_target.exists()
    assert ledger_path.read_text(encoding="utf-8") == before
    assert [r["id"] for r in ctx.cos_rules_active(scope="global", now=now)["rules"]] == ["old"]


def test_cos_decision_log_and_digest_structured_jsonl_parity(cos_home: Path) -> None:
    """cos_decision_log and cos_decision_digest support structured JSONL fields and HTML/markdown grouping."""
    ctx = CosOpsContext(home=cos_home)
    res1 = dispatch_tool(
        ctx,
        "cos_decision_log",
        {
            "what": "Restarted cache daemon on worker host",
            "why": "Disk cache reached 95%",
            "undo": "Re-enable warm cache flag in host config",
            "actor": "cos",
            "scope": "global",
            "kind": "ops",
            "refs": ["https://example.test/ops/1", "host-a#cache"],
            "now": "2026-11-30T22:00:00Z",
        },
    )
    assert res1["logged"] is True
    assert res1["kind"] == "ops"
    assert res1["actor"] == "cos"
    assert res1["scope"] == "global"
    assert res1["refs"] == ["https://example.test/ops/1", "host-a#cache"]
    assert res1["file"] == "decisions-2026-11.jsonl"

    res2 = dispatch_tool(
        ctx,
        "cos_decision_log",
        {
            "what": "Delegated go on alpha#99",
            "why": "Within standing policy",
            "undo": "Revert commit on main",
            "actor": "pm",
            "scope": "alpha",
            "kind": "delegated_go",
            "refs": ["https://example.test/pr/99"],
            "now": "2026-12-01T08:00:00Z",
        },
    )
    assert res2["file"] == "decisions-2026-12.jsonl"

    # Validation rejects invalid actor/kind/control chars
    with pytest.raises(CosOpsError, match="--actor"):
        ctx.cos_decision_log(what="w", why="y", undo="u", actor="unknown")
    with pytest.raises(CosOpsError, match="--kind"):
        ctx.cos_decision_log(what="w", why="y", undo="u", kind="routine_merge")
    with pytest.raises(CosOpsError, match="control characters"):
        ctx.cos_decision_log(what="bad\nline", why="y", undo="u")

    md_dig = dispatch_tool(ctx, "cos_decision_digest", {"format": "markdown"})
    assert md_dig["format"] == "markdown"
    assert "### Delegated Go" in md_dig["digest"]
    assert "### Ops" in md_dig["digest"]
    assert md_dig["digest"].index("### Delegated Go") < md_dig["digest"].index("### Ops")

    html_dig = dispatch_tool(ctx, "cos_decision_digest", {"format": "html"})
    assert html_dig["format"] == "html"
    assert html_dig["digest"].lstrip().startswith("<!doctype html>")
    assert 'data-kind="delegated_go"' in html_dig["digest"]
    assert 'data-kind="ops"' in html_dig["digest"]


def test_cos_rules_update_auto_emits_policy_decisions_when_configured(
    cos_home: Path, tmp_path: Path
) -> None:
    """cos_rules_update emits kind='policy' JSONL entries when decisions.file is configured and stays standalone otherwise."""
    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"

    ctx.cos_rules_update(
        action="add",
        id="hold-deploys",
        scope="global",
        kind="temporary",
        rule="Hold deploys during migration.",
        source="owner chat 2026-11-25",
        expires="2026-12-01T00:00:00Z",
        now=now,
    )
    ctx.cos_rules_update(
        action="update",
        id="hold-deploys",
        rule="Hold prod deploys during migration.",
        reason="Narrowed to prod only",
        now=now,
    )
    ctx.cos_rules_update(
        action="supersede",
        id="hold-deploys-v2",
        scope="global",
        kind="permanent",
        rule="Require smoke test before prod deploy.",
        source="owner chat 2026-11-25",
        supersedes=["hold-deploys"],
        now=now,
    )
    ctx.cos_rules_update(
        action="retire",
        id="hold-deploys-v2",
        reason="Replaced by CI check",
        now=now,
    )

    jsonl_path = cos_home / "decisions-2026-11.jsonl"
    assert jsonl_path.is_file()
    records = [json.loads(ln) for ln in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 4
    assert all(r["kind"] == "policy" and r["actor"] == "cos" for r in records)
    assert [r["summary"].split()[0] for r in records] == [
        "Added",
        "Updated",
        "Superseded",
        "Retired",
    ]

    # Standalone home without decisions.file configured emits nothing
    bare_home = tmp_path / "bare-rules-home"
    bare_home.mkdir()
    (bare_home / "cos.yml").write_text("board: board.md\n", encoding="utf-8")
    bare_ctx = CosOpsContext(home=bare_home)
    bare_ctx.cos_rules_update(
        action="add",
        id="standalone-rule",
        scope="global",
        kind="permanent",
        rule="Keep standalone.",
        source="chat 2026-11-25",
        now=now,
    )
    assert not list(bare_home.rglob("decisions-*.jsonl"))


def test_cos_decision_symlink_jail_blocks_before_io(cos_home: Path, tmp_path: Path) -> None:
    """F1: monthly JSONL and lock symlinks escaping cos_home fail with SecurityError before I/O."""
    from datetime import UTC, datetime

    ctx = CosOpsContext(home=cos_home)
    monthly = cos_home / "decisions-2026-09.jsonl"

    # 1. cos_decision_log write path
    outside_log = tmp_path / "outside-log.jsonl"
    monthly.symlink_to(outside_log)
    with pytest.raises(SecurityError):
        ctx.cos_decision_log(
            what="escape",
            why="w",
            undo="u",
            now="2026-09-01T00:00:00Z",
        )
    assert not outside_log.exists()
    monthly.unlink()

    # 2. cos_decision_digest(mark_sent_via=...) write path
    outside_sent = tmp_path / "outside-sent.jsonl"
    monthly.symlink_to(outside_sent)
    with pytest.raises(SecurityError):
        ctx.cos_decision_digest(mark_sent_via="chat", now="2026-09-01T01:00:00Z")
    assert not outside_sent.exists()
    monthly.unlink()

    # 3. cos_decision_digest read path (existing monthly symlink outside cos_home)
    outside_read = tmp_path / "outside-read.jsonl"
    outside_read.write_text(
        json.dumps(
            {
                "ts": "2026-08-01T00:00:00Z",
                "actor": "cos",
                "scope": "global",
                "kind": "ops",
                "summary": "secret",
                "why": "w",
                "undo": "u",
                "refs": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    monthly_read = cos_home / "decisions-2026-08.jsonl"
    monthly_read.symlink_to(outside_read)
    with pytest.raises(SecurityError):
        ctx.cos_decision_digest()
    monthly_read.unlink()

    # 4. _emit_rule_policy_decision write path
    outside_rule = tmp_path / "outside-rule.jsonl"
    monthly.symlink_to(outside_rule)
    with pytest.raises(SecurityError):
        ctx._emit_rule_policy_decision(
            scope="global",
            summary="Added rule",
            why="test",
            undo="revert",
            refs=["rules.yml#r1"],
            now_dt=datetime(2026, 9, 1, 2, 0, tzinfo=UTC),
        )
    assert not outside_rule.exists()
    monthly.unlink()

    # 5. Lock path symlink escape
    outside_lock = tmp_path / "outside.lock"
    lock_link = cos_home / ".decisions.lock"
    lock_link.symlink_to(outside_lock)
    with pytest.raises(SecurityError):
        ctx.cos_decision_log(
            what="lock-escape",
            why="w",
            undo="u",
            now="2026-09-01T03:00:00Z",
        )
    assert not outside_lock.exists()
    lock_link.unlink()


def test_cos_rules_update_handles_multiline_reason_and_source(
    cos_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F2: multi-line reason/source does not crash after rules.yml write, and LogError becomes CosOpsError."""
    from datetime import UTC, datetime

    import cos_ops.operations as ops

    ctx = CosOpsContext(home=cos_home)
    now = "2026-11-25T12:00:00Z"
    res = ctx.cos_rules_update(
        action="add",
        scope="global",
        id="no-force-push",
        kind="permanent",
        rule="Never force push main",
        source="owner chat\t2026-11-25\napproved",
        reason="Line 1\nLine 2\r\nLine 3\t!",
        now=now,
    )
    assert res["action"] == "add"
    assert (cos_home / "rules.yml").is_file()
    jsonl_path = cos_home / "decisions-2026-11.jsonl"
    records = [json.loads(ln) for ln in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    assert records[0]["kind"] == "policy"
    assert records[0]["why"] == "Line 1 Line 2 Line 3 !"

    # Also verify any LogError from emit_policy_decision is translated to CosOpsError
    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise ops._decisions.LogError("simulated log error")

    monkeypatch.setattr(ops._rules, "emit_policy_decision", _boom)
    with pytest.raises(CosOpsError, match="simulated log error"):
        ctx._emit_rule_policy_decision(
            scope="global",
            summary="Test",
            why="Test",
            undo="Undo",
            refs=[],
            now_dt=datetime(2026, 11, 25, 12, 5, tzinfo=UTC),
        )
