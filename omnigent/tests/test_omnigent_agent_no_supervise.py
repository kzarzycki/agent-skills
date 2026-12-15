"""Acceptance tests for #4290: omnigent_agent.py runs standalone leads without supervise.py."""

from __future__ import annotations

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "omnigent" / "skills" / "omnigent-agents" / "scripts" / "omnigent_agent.py"
LEAD_ROLE = ROOT / "loop" / "skills" / "engineering-loop" / "lead.md"


def _load_oa():
    spec = importlib.util.spec_from_file_location("omnigent_agent_no_sup", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_loop_plumbing_daemon_symbols_are_removed() -> None:
    """supervise_registry, Waits: parsers, READY FOR VERIFIER: dispatchers, and session_field_round are gone."""
    oa = _load_oa()
    removed = (
        "supervise_registry",
        "supervise",
        "session_field_round",
        "session_note",
        "wait_note",
        "ready_of",
        "verifier_plan",
        "verdict_message",
        "unread_message",
        "wait_line",
        "handback_line",
        "end_line",
        "trailer_items",
        "trailer_of",
        "wait_of",
        "waits_on",
        "session_waits_on",
        "untracked_wait",
        "heartbeat_problem",
        "write_heartbeat",
        "install_service",
        "uninstall_service",
        "edit_registry",
        "registered",
        "arm",
        "arm_quietly",
        "mark_direct",
        "followed_caller",
        "keep_archived",
        "take_archived",
        "restore_archived",
    )
    still_present = [name for name in removed if hasattr(oa, name)]
    assert still_present == [], f"retired supervisor symbols still present: {still_present}"
    assert "OMNIGENT_SUPERVISE_REGISTRY" not in SCRIPT.read_text(encoding="utf-8")


@pytest.mark.parametrize("cmd", ["supervise", "wait-on", "handback", "end-on", "direct"])
def test_retired_cli_subcommands_are_refused(cmd: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Removed supervisor CLI subcommands exit with argparse usage error (2)."""
    oa = _load_oa()
    with pytest.raises(SystemExit) as exc:
        oa.main([cmd])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_start_top_level_lead_succeeds_without_supervise_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """omnigent_agent.py start --top-level --role lead.md succeeds with no OMNIGENT_SUPERVISE_REGISTRY."""
    oa = _load_oa()
    cfg = tmp_path / "config.yaml"
    cfg.write_text("host:\n  host_id: host-1\n", encoding="utf-8")
    monkeypatch.setattr(oa, "CONFIG", cfg)
    monkeypatch.setattr(oa.Omnigent, "token", lambda self: "test-token")
    monkeypatch.delenv("OMNIGENT_SUPERVISE_REGISTRY", raising=False)
    monkeypatch.delenv("OMNIGENT_SESSION_ID", raising=False)
    monkeypatch.delenv("OMNIGENT_RUNNER_PRIMARY_SESSION_ID", raising=False)
    monkeypatch.delenv("OMNIGENT_TERMINAL_LAUNCH_SESSION_ID", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    monkeypatch.setenv("OMNIGENT_TOKEN", "test-token")
    monkeypatch.setenv("OMNIGENT_HOST_ID", "host-1")

    sid = "a" * 32
    posted_creates: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _send(self, code: int, body: dict[str, Any]) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path.startswith("/v1/agents"):
                self._send(
                    200,
                    {
                        "data": [
                            {
                                "id": "agent-claude",
                                "name": "claude-native-ui",
                                "harness": "claude-native",
                                "version": 1,
                            }
                        ]
                    },
                )
            elif self.path.startswith("/v1/hosts/") and self.path.endswith("/model-options"):
                self._send(200, {"models": []})
            elif self.path.startswith("/v1/hosts"):
                self._send(
                    200,
                    {
                        "hosts": [
                            {
                                "host_id": "host-1",
                                "name": "local",
                                "status": "online",
                                "capabilities": ["os:linux", "env:loop-work"],
                                "placement": "auto",
                            }
                        ]
                    },
                )
            elif self.path.startswith("/v1/projects"):
                self._send(200, {"data": [{"id": "proj-1", "name": "demo"}]})
            elif self.path == f"/v1/sessions/{sid}":
                self._send(
                    200,
                    {
                        "id": sid,
                        "title": "lead-test",
                        "status": "running",
                        "host_id": "host-1",
                        "workspace": str(tmp_path),
                        "agent_id": "agent-claude",
                        "agent_name": "claude-native",
                        "terminal_launch_args": [],
                    },
                )
            elif self.path.startswith(f"/v1/sessions/{sid}/items"):
                self._send(200, {"data": items, "has_more": False})
            else:
                self._send(200, {"data": []})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/v1/sessions":
                posted_creates.append(payload)
                self._send(201, {"id": sid})
            elif self.path == f"/v1/sessions/{sid}/events":
                messages.append(payload)
                data = payload.get("data") or {}
                items.append(
                    {
                        "id": "item-1",
                        "type": "message",
                        "role": data.get("role", "user"),
                        "content": data.get("content", []),
                    }
                )
                self._send(200, {"status": "accepted"})
            else:
                self._send(200, {"ok": True})

        def do_PATCH(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            self._send(200, {"ok": True})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        brief = tmp_path / "brief.md"
        brief.write_text("Work on #1", encoding="utf-8")
        report = tmp_path / "report.md"

        monkeypatch.setattr(oa, "COLD_START_SECONDS", 0.0)
        monkeypatch.setattr(oa, "POLL_SECONDS", 0.01)
        monkeypatch.setattr(oa, "pack_behind", lambda *a, **k: None)
        monkeypatch.setattr(oa, "refuse_pinned_checkout", lambda *a, **k: None)
        monkeypatch.setattr(oa, "place_by_needs", lambda *a, **k: None)
        monkeypatch.setattr(oa, "capacity", lambda *a, **k: (True, "ok"))
        monkeypatch.setattr(oa, "host_capacity", lambda *a, **k: (True, "ok"))

        rc = oa.main(
            [
                "--server",
                base_url,
                "start",
                "claude",
                "lead-test",
                str(brief),
                str(report),
                "--top-level",
                "--role",
                str(LEAD_ROLE),
                "--workspace",
                str(tmp_path),
                "--confirm-seconds",
                "5",
            ]
        )
        assert rc == 0, capsys.readouterr().err
        assert sid in capsys.readouterr().out
        assert len(posted_creates) == 1
        assert "parent_session_id" not in posted_creates[0]
        assert posted_creates[0]["labels"]["omni.role"] == "lead"
        assert len(messages) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_omnigent_create_passes_required_capabilities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Omnigent.create forwards required_capabilities in POST /v1/sessions when specified."""
    oa = _load_oa()
    cfg = tmp_path / "config.yaml"
    cfg.write_text("host:\n  host_id: host-1\n", encoding="utf-8")
    monkeypatch.setattr(oa, "CONFIG", cfg)
    monkeypatch.setattr(oa.Omnigent, "token", lambda self: "test-token")
    monkeypatch.setenv("OMNIGENT_TOKEN", "test-token")
    monkeypatch.setenv("OMNIGENT_HOST_ID", "host-1")
    og = oa.Omnigent("http://127.0.0.1:9")
    captured: list[tuple[str, str, dict[str, Any] | None]] = []

    def fake_call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        captured.append((method, path, body))
        if path.startswith("/v1/agents"):
            return {
                "data": [
                    {
                        "id": "agent-codex",
                        "name": "codex-native-ui",
                        "harness": "codex-native",
                        "version": 1,
                    }
                ]
            }
        if path.startswith("/v1/projects"):
            return {"data": []}
        if method == "POST" and path == "/v1/sessions":
            return {"id": "b" * 32}
        return {}

    monkeypatch.setattr(og, "call", fake_call)
    sid = og.create(
        "codex",
        "verify-pr",
        top_level=True,
        workspace="/tmp/ws",
        required_capabilities=["os:linux", "env:loop-work"],
    )
    assert sid == "b" * 32
    post = next(b for m, p, b in captured if m == "POST" and p == "/v1/sessions")
    assert post is not None
    assert post["required_capabilities"] == ["os:linux", "env:loop-work"]
