from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
COS_OPS_SRC = PLUGIN_ROOT / "cos-ops" / "src"

sys.path.insert(0, str(COS_OPS_SRC))
from cos_ops.mcp_server import dispatch_tool, list_tools
from cos_ops.operations import ConflictError, CosOpsContext, SecurityError


@pytest.fixture
def cos_home(tmp_path: Path) -> Path:
    home = tmp_path / "cos-home"
    home.mkdir()
    (home / "cos.yml").write_text(
        "board: chief-of-staff.md\nregistry: leads.registry\ndecisions:\n  file: decisions.md\n",
        encoding="utf-8",
    )
    return home


def test_core_board_decision_registry_and_values_flow(cos_home: Path) -> None:
    ctx = CosOpsContext(home=cos_home)

    vals = ctx.cos_values_get(key="board")
    assert vals["key"] == "board"
    assert vals["is_set"] is True

    # Board read -> optimistic etag update -> stale etag rejected
    first = ctx.cos_board_read()
    assert first["exists"] is False
    updated = ctx.cos_board_update(
        content="# Board\n\n## Active\n\n- lead-1\n",
        expected_etag=first["etag"],
    )
    assert updated["updated"] is True
    assert updated["size_warning"] is None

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

    # Registry follow / list / unfollow
    ctx.cos_registry_update(
        action="follow", session_id="sess-1", repo="example/repo", title="Lead 1"
    )
    listed = ctx.cos_registry_list()
    assert listed["entries"] == [
        {"session_id": "sess-1", "repo": "example/repo", "title": "Lead 1"}
    ]
    ctx.cos_registry_update(action="unfollow", session_id="sess-1")
    assert ctx.cos_registry_list()["entries"] == []

    # Replaceable on-duty async event sink pointer (multi-CoS safe via etag)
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


def test_start_gate_hard_denies_verifier_and_worker_on_any_host(cos_home: Path) -> None:
    ctx = CosOpsContext(home=cos_home)
    for forbidden_role in ("verifier", "worker"):
        denied = ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role=forbidden_role)
        assert denied["allowed"] is False
        assert any(forbidden_role in reason.lower() for reason in denied["reasons"])

    allowed = ctx.cos_start_gate_check(repo="example/repo", host="worker-1", role="lead")
    assert allowed["allowed"] is True
    assert allowed["reasons"] == []


def test_path_traversal_and_symlink_escape_rejected(tmp_path: Path) -> None:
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

    # Registry name traversal
    with pytest.raises(SecurityError, match="Invalid registry name"):
        ctx.cos_registry_list(registry="../outside.md")


def test_tracker_tools_allowlist_and_mock_http(cos_home: Path) -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_http(
        method: str, url: str, *, headers: dict[str, str], body: dict[str, Any] | None = None
    ):
        calls.append((method, url, body))
        return {"ok": True, "url": url}

    # Disabled by default
    disabled_ctx = CosOpsContext(home=cos_home, enable_tracker=False, http_json=fake_http)
    assert len(list_tools(disabled_ctx)) == 10
    with pytest.raises(SecurityError, match="disabled"):
        disabled_ctx.cos_tracker_read(repo="example/repo", kind="issue", number=1)

    # Enabled in standalone mode
    ctx = CosOpsContext(home=cos_home, enable_tracker=True, http_json=fake_http)
    assert len(list_tools(ctx)) == 12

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

    # Forbidden actions & repo injection rejected
    for forbidden in ("merge", "merge_pr", "approve", "push", "delete"):
        with pytest.raises(SecurityError, match="forbidden"):
            ctx.cos_tracker_issue(action=forbidden, repo="example/repo", number=42)

    with pytest.raises(SecurityError, match="Invalid repository"):
        ctx.cos_tracker_read(repo="example/repo/pulls/1/merge", kind="issue")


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


def test_stdio_mcp_roundtrip(cos_home: Path) -> None:
    env = {**os.environ, "PYTHONPATH": str(COS_OPS_SRC)}
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "cos_start_gate_check",
                "arguments": {"repo": "example/repo", "host": "worker-1", "role": "verifier"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "cos_board_read", "arguments": {}},
        },
    ]
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "cos_ops.cli", "--home", str(cos_home), "mcp"],
        input="\n".join(json.dumps(r) for r in requests) + "\n",
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(responses) == 4
    assert responses[0]["result"]["serverInfo"]["name"] == "cos-ops"
    tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
    assert "cos_board_read" in tool_names
    assert "cos_start_gate_check" in tool_names
    assert "cos_tracker_issue" not in tool_names

    gate_result = json.loads(responses[2]["result"]["content"][0]["text"])
    assert gate_result["allowed"] is False
    board_result = json.loads(responses[3]["result"]["content"][0]["text"])
    assert board_result["exists"] is False
    assert len(board_result["etag"]) == 64

    # Direct dispatch unknown tool fails cleanly
    ctx = CosOpsContext(home=cos_home)
    with pytest.raises(Exception, match="Unknown or disabled tool"):
        dispatch_tool(ctx, "cos_tracker_issue", {"action": "create", "repo": "a/b", "title": "x"})
