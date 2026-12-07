#!/usr/bin/env python3
"""Inspect a PR's newest `## Demo` comment locally for visual review.

    python3 scripts/demo_inspect.py <pr> [--out <dir>] [--mode both|native|keyframes] [--max-frames <N>] [--json]

Reads the newest trusted non-minimized `## Demo` comment, verifies `Head:` matches the PR head SHA,
downloads `user-attachments` media with GitHub auth to a local directory, optionally extracts capped
keyframes via `ffmpeg` (start/mid/end + scene changes), and prints a compact manifest. See `verify.md`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ATTACHMENT_RE = re.compile(r"https://github\.com/user-attachments/[^\s<>()\[\]\"'`]+")
HEAD_RE = re.compile(r"^Head:[ \t]*([0-9a-fA-F]{40})[ \t]*$")
NOT_DEMOABLE_RE = re.compile(r"^Demo:[ \t]*not-demoable[ \t]*$", re.IGNORECASE)
REASON_RE = re.compile(r"^Reason:[ \t]*(\S.*)$", re.IGNORECASE)
TRUSTED_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}
AUTH_HOSTS = {"github.com", "api.github.com"}

MIME_EXT = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
VIDEO_EXTS = {".mp4", ".mov", ".webm"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


class InspectError(Exception):
    """Refusal or operational error with a single-line reason for stderr."""


def _unquoted_lines(body: str) -> list[str]:
    """Stripped lines outside fenced code blocks."""
    out: list[str] = []
    fence: tuple[str, int] | None = None
    for raw in body.splitlines():
        m = re.match(r"^[ \t>]*(`{3,}|~{3,})(.*)$", raw)
        if m:
            ch, n, rest = m[1][0], len(m[1]), m[2]
            if fence is None and (ch == "~" or "`" not in rest):
                fence = (ch, n)
                continue
            if fence is not None and ch == fence[0] and n >= fence[1] and not rest.strip():
                fence = None
                continue
        if fence is None:
            out.append(raw.strip())
    return out


def parse_demo_comment(body: str) -> dict[str, Any]:
    """Extract `head`, `not_demoable`, `reason`, and ordered unique `user-attachments` URLs."""
    lines = _unquoted_lines(body)
    heads = [m[1].lower() for line in lines if (m := HEAD_RE.fullmatch(line))]
    not_demoable = any(NOT_DEMOABLE_RE.fullmatch(line) for line in lines)
    reasons = [m[1].strip() for line in lines if (m := REASON_RE.fullmatch(line))]
    urls = list(dict.fromkeys(ATTACHMENT_RE.findall(body)))
    return {
        "head": heads[-1] if heads else None,
        "not_demoable": not_demoable,
        "reason": reasons[-1] if reasons else None,
        "urls": urls,
    }


def _gh(*args: str) -> str:
    done = subprocess.run(["gh", *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        detail = (done.stderr or done.stdout).strip() or f"gh exited {done.returncode}"
        raise InspectError(detail)
    return done.stdout


def _repo_slug() -> tuple[str, str]:
    slug = _gh("api", "repos/{owner}/{repo}", "--jq", ".full_name").strip()
    if "/" not in slug:
        raise InspectError(f"could not resolve GitHub repository slug: {slug!r}")
    owner, repo = slug.split("/", 1)
    return owner, repo


def fetch_pr_demo_data(pr: int) -> tuple[str, str | None, list[dict[str, Any]]]:
    """Return `(head_sha, pr_author, comments)` via GraphQL, falling back to REST."""
    query = """
    query($owner: String!, $repo: String!, $pr: Int!) {
      repository(owner: $owner, name: $repo) {
        pullRequest(number: $pr) {
          headRefOid
          author { login }
          comments(last: 100) {
            nodes {
              body
              isMinimized
              authorAssociation
              author { login }
            }
          }
        }
      }
    }
    """
    try:
        owner, repo = _repo_slug()
        raw = _gh(
            "api",
            "graphql",
            "-f",
            f"query={query}",
            "-f",
            f"owner={owner}",
            "-f",
            f"repo={repo}",
            "-F",
            f"pr={pr}",
        )
        data = json.loads(raw)
        node = (((data.get("data") or {}).get("repository") or {}).get("pullRequest")) or None
        if node is None:
            raise InspectError(f"PR #{pr} not found")
        comments = [
            {
                "body": c.get("body") or "",
                "is_minimized": bool(c.get("isMinimized")),
                "author": (c.get("author") or {}).get("login"),
                "association": c.get("authorAssociation") or "",
            }
            for c in ((node.get("comments") or {}).get("nodes") or [])
        ]
        return (node["headRefOid"] or "").lower(), (node.get("author") or {}).get("login"), comments
    except (InspectError, json.JSONDecodeError, KeyError):
        pass

    pr_data = json.loads(_gh("api", f"repos/{{owner}}/{{repo}}/pulls/{pr}"))
    head = ((pr_data.get("head") or {}).get("sha") or "").lower()
    pr_author = (pr_data.get("user") or {}).get("login")
    raw_comments = _gh("api", f"repos/{{owner}}/{{repo}}/issues/{pr}/comments", "--paginate")
    items: list[dict[str, Any]] = []
    # `gh api --paginate` may emit concatenated JSON arrays across pages.
    decoder = json.JSONDecoder()
    idx = 0
    while idx < len(raw_comments):
        while idx < len(raw_comments) and raw_comments[idx].isspace():
            idx += 1
        if idx >= len(raw_comments):
            break
        chunk, idx = decoder.raw_decode(raw_comments, idx)
        if isinstance(chunk, list):
            items.extend(chunk)
    comments = [
        {
            "body": c.get("body") or "",
            "is_minimized": False,
            "author": (c.get("user") or {}).get("login"),
            "association": c.get("author_association") or "",
        }
        for c in items
    ]
    return head, pr_author, comments


def select_demo_comment(
    pr_author: str | None, comments: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Return the newest trusted non-minimized `## Demo` comment, or None."""
    for comment in reversed(comments):
        if comment.get("is_minimized"):
            continue
        author = comment.get("author")
        assoc = (comment.get("association") or "").upper()
        if assoc not in TRUSTED_ASSOCIATIONS and (not pr_author or author != pr_author):
            continue
        first_line = (comment.get("body") or "").lstrip().splitlines()[:1]
        if first_line and first_line[0].strip() == "## Demo":
            return comment
    return None


def github_token() -> str | None:
    """Return the GitHub auth token from `gh auth token` (fallback: `GITHUB_TOKEN`), or None."""
    done = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=False)
    if done.returncode == 0 and done.stdout.strip():
        return done.stdout.strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    return token or None


class _AuthRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Strip Authorization when redirecting away from trusted GitHub hosts so signed storage URLs succeed."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is None:
            return None
        host = (urllib.parse.urlparse(newurl).hostname or "").lower()
        if host not in AUTH_HOSTS:
            new_req.remove_header("Authorization")
            new_req.unredirected_hdrs.pop("Authorization", None)
        return new_req


def _sniff_extension(
    url: str, content_type: str, content_disposition: str, data: bytes
) -> tuple[str, str]:
    """Determine `(ext, mime)` from headers, filename, and magic bytes."""
    mime = content_type.split(";", 1)[0].strip().lower()
    if mime in MIME_EXT:
        return MIME_EXT[mime], mime
    for source in (content_disposition, urllib.parse.urlparse(url).path):
        m = re.search(r"\.(mp4|mov|webm|png|jpe?g|gif|webp)\b", source, re.IGNORECASE)
        if m:
            ext = "." + m[1].lower().replace("jpeg", "jpg")
            guessed = next(
                (k for k, v in MIME_EXT.items() if v == ext), mime or "application/octet-stream"
            )
            return ext, guessed
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif", "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp", "image/webp"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand == b"qt  ":
            return ".mov", "video/quicktime"
        return ".mp4", "video/mp4"
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return ".webm", "video/webm"
    return ".bin", mime or "application/octet-stream"


def download_attachment(url: str, out_dir: Path, index: int, token: str | None) -> dict[str, Any]:
    """Download one attachment to `out_dir`, sending auth only to trusted GitHub hosts."""
    headers = {"User-Agent": "demo-inspect"}
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if token and host in AUTH_HOSTS:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    opener = urllib.request.build_opener(_AuthRedirectHandler())
    try:
        with opener.open(req, timeout=60) as resp:
            data = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            cdisp = resp.headers.get("Content-Disposition", "")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise InspectError(f"failed to download {url}: {exc}") from exc
    if not data:
        raise InspectError(f"downloaded attachment is empty: {url}")
    ext, mime = _sniff_extension(url, ctype, cdisp, data)
    path = out_dir / f"media-{index}{ext}"
    path.write_bytes(data)
    kind = "video" if ext in VIDEO_EXTS else "image" if ext in IMAGE_EXTS else "file"
    return {"url": url, "path": str(path), "mime": mime, "kind": kind, "bytes": len(data)}


def _probe_duration(video: Path) -> float | None:
    if ffprobe := shutil.which("ffprobe"):
        done = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode == 0:
            try:
                value = float(done.stdout.strip())
                if value > 0:
                    return value
            except ValueError:
                pass
    if ffmpeg := shutil.which("ffmpeg"):
        done = subprocess.run(
            [ffmpeg, "-i", str(video)], capture_output=True, text=True, check=False
        )
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", done.stderr)
        if m:
            return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    return None


def extract_keyframes(video: Path, frames_dir: Path, max_frames: int) -> list[str]:
    """Extract up to `max_frames` PNG keyframes (start/mid/end + scene changes) via `ffmpeg`."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise InspectError("ffmpeg is required for keyframe extraction (or pass --mode native)")
    frames_dir.mkdir(parents=True, exist_ok=True)
    duration = _probe_duration(video)
    anchors: list[tuple[str, float]] = [("start", 0.0)]
    if duration is not None and duration > 0.2:
        anchors.append(("mid", duration / 2.0))
        anchors.append(("end", max(0.0, duration - 0.1)))
    anchors = anchors[:max_frames]
    extracted: list[str] = []
    for label, ts in anchors:
        out = frames_dir / f"{label}.png"
        done = subprocess.run(
            [
                ffmpeg,
                "-loglevel",
                "error",
                "-y",
                "-ss",
                f"{ts:.3f}",
                "-i",
                str(video),
                "-frames:v",
                "1",
                str(out),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode == 0 and out.is_file() and out.stat().st_size > 0:
            extracted.append(str(out))
    remaining = max_frames - len(extracted)
    if remaining > 0:
        pattern = frames_dir / "scene-%02d.png"
        subprocess.run(
            [
                ffmpeg,
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(video),
                "-vf",
                "select='gt(scene,0.3)'",
                "-vsync",
                "vfr",
                "-frames:v",
                str(remaining),
                str(pattern),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        for frame in sorted(frames_dir.glob("scene-*.png")):
            if len(extracted) >= max_frames:
                frame.unlink(missing_ok=True)
                continue
            if frame.stat().st_size > 0:
                extracted.append(str(frame))
    return extracted


def inspect_pr(
    pr: int,
    *,
    out_dir: Path | None = None,
    mode: str = "both",
    max_frames: int = 8,
) -> dict[str, Any]:
    """Inspect PR `#pr`'s newest `## Demo` comment and return a structured manifest dict."""
    if max_frames < 1:
        raise InspectError("--max-frames must be at least 1")
    pr_head, pr_author, comments = fetch_pr_demo_data(pr)
    if not pr_head:
        raise InspectError(f"PR #{pr}: could not determine PR head SHA")
    comment = select_demo_comment(pr_author, comments)
    if comment is None:
        raise InspectError(f"PR #{pr}: no trusted non-minimized `## Demo` comment found")
    parsed = parse_demo_comment(comment["body"])
    if not parsed["head"]:
        raise InspectError(
            f"PR #{pr}: newest `## Demo` comment has no `Head: <sha>` line (PR head is {pr_head})"
        )
    if parsed["head"] != pr_head:
        raise InspectError(
            f"PR #{pr}: newest `## Demo` comment is for {parsed['head']}, not PR head {pr_head}"
        )
    if parsed["not_demoable"]:
        if not parsed["reason"]:
            raise InspectError(
                f"PR #{pr}: `Demo: not-demoable` comment is missing a `Reason:` line"
            )
        return {
            "pr": pr,
            "head": pr_head,
            "status": "not-demoable",
            "reason": parsed["reason"],
            "out_dir": None,
            "media": [],
        }
    if not parsed["urls"]:
        raise InspectError(
            f"PR #{pr}: newest `## Demo` comment contains no `user-attachments` media URLs"
        )
    target = (
        out_dir if out_dir is not None else Path(tempfile.mkdtemp(prefix=f"demo-inspect-{pr}-"))
    )
    target.mkdir(parents=True, exist_ok=True)
    token = github_token()
    media: list[dict[str, Any]] = []
    for idx, url in enumerate(parsed["urls"], 1):
        entry = download_attachment(url, target, idx, token)
        keyframes: list[str] = []
        warning: str | None = None
        if entry["kind"] == "video" and mode in ("both", "keyframes"):
            try:
                keyframes = extract_keyframes(
                    Path(entry["path"]), target / f"media-{idx}-frames", max_frames
                )
            except InspectError as exc:
                if mode == "keyframes":
                    raise
                warning = str(exc)
        entry["keyframes"] = keyframes
        if warning:
            entry["warning"] = warning
        media.append(entry)
    return {
        "pr": pr,
        "head": pr_head,
        "status": "media",
        "reason": None,
        "out_dir": str(target),
        "media": media,
    }


def format_manifest(manifest: dict[str, Any]) -> str:
    """Format `manifest` as a compact text block for single-turn visual inspection."""
    lines = [
        f"PR: #{manifest['pr']}",
        f"Head: {manifest['head']} (matches PR head)",
        f"Status: {manifest['status']}",
    ]
    if manifest["status"] == "not-demoable":
        lines.append(f"Reason: {manifest['reason']}")
        return "\n".join(lines)
    lines.append(f"Output dir: {manifest['out_dir']}")
    lines.append(f"Media ({len(manifest['media'])}):")
    for idx, item in enumerate(manifest["media"], 1):
        lines.append(f"  {idx}. {item['mime']} ({item['kind']}) -> {item['path']}")
        if item.get("keyframes"):
            lines.append(f"     keyframes ({len(item['keyframes'])}):")
            for frame in item["keyframes"]:
                lines.append(f"       - {frame}")
        elif item.get("warning"):
            lines.append(f"     note: {item['warning']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("pr", type=int, help="PR number to inspect")
    parser.add_argument("--out", type=Path, help="directory for downloaded media and keyframes")
    parser.add_argument(
        "--mode",
        choices=("both", "native", "keyframes"),
        default="both",
        help="media output mode: native video only, capped keyframes, or both (default)",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=8,
        help="maximum keyframe PNGs extracted per video (default: 8)",
    )
    parser.add_argument("--json", action="store_true", help="print manifest as JSON")
    args = parser.parse_args(argv)
    try:
        manifest = inspect_pr(args.pr, out_dir=args.out, mode=args.mode, max_frames=args.max_frames)
    except InspectError as exc:
        print(f"demo_inspect: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(manifest, indent=2))
    else:
        print(format_manifest(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
