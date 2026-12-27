"""Tests for role:<name> routing resolution and atomic rebind in omnigent_agent.py (#5500)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "omnigent_agent",
    Path(__file__).resolve().parents[1]
    / "skills"
    / "omnigent-agents"
    / "scripts"
    / "omnigent_agent.py",
)
assert _SPEC and _SPEC.loader
omnigent_agent = importlib.util.module_from_spec(_SPEC)
sys.modules["omnigent_agent"] = omnigent_agent
_SPEC.loader.exec_module(omnigent_agent)


class _StubOmnigent(omnigent_agent.Omnigent):
    """Minimal Omnigent subclass that routes REST calls to an in-memory map."""

    def __init__(self, responses: dict[tuple[str, str], Any]) -> None:
        self.base = "https://omnigent.test"
        self.host_id = "host-1"
        self._token = "tok"
        self.loops = {}
        self.responses = responses
        self.calls: list[tuple[str, str, Any]] = []
        self.roles_file: Path | None = None

    def call(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        owner: bool = False,
        timeout: float | None = None,
        raw: bool = False,
    ) -> Any:
        self.calls.append((method, path, body))
        key = (method, path)
        if key not in self.responses:
            err = omnigent_agent.Fail(f"{method} {path}: HTTP 404 Not Found")
            err.status = 404
            raise err
        val = self.responses[key]
        if isinstance(val, Exception):
            raise val
        return val


def _write_roles(path: Path, roles: dict[str, dict[str, Any]]) -> Path:
    path.write_text(
        json.dumps({"schema_version": 1, "roles": roles}, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def test_resolve_role_prefers_omnigent_native_alias(tmp_path: Path) -> None:
    roles_file = _write_roles(
        tmp_path / "roles.json",
        {"cos": {"backend": "omnigent", "target_id": "file-cos-id", "previous_id": None}},
    )
    og = _StubOmnigent({("GET", "/v1/roles/cos"): {"role": "cos", "target_id": "native-cos-id"}})
    og.roles_file = roles_file

    assert og.session_id("role:cos") == "native-cos-id"
    assert ("GET", "/v1/roles/cos", None) in og.calls


@pytest.mark.parametrize("status_code", [404, 405, 501])
def test_resolve_role_falls_back_to_file_directory_when_alias_unsupported(
    tmp_path: Path, status_code: int
) -> None:
    roles_file = _write_roles(
        tmp_path / "roles.json",
        {"project-a-pm": {"backend": "omnigent", "target_id": "pm-sess-42", "previous_id": None}},
    )
    err = omnigent_agent.Fail(f"GET /v1/roles/project-a-pm: HTTP {status_code}")
    err.status = status_code
    og = _StubOmnigent({("GET", "/v1/roles/project-a-pm"): err})
    og.roles_file = roles_file

    assert og.session_id("role:project-a-pm") == "pm-sess-42"


def test_resolve_role_standalone_without_omnigent(tmp_path: Path) -> None:
    roles_file = _write_roles(
        tmp_path / "roles.json",
        {"project-b-pm": {"backend": "herdr", "target_id": "herdr-77", "previous_id": None}},
    )
    assert (
        omnigent_agent.resolve_role_target("role:project-b-pm", None, roles_file=roles_file)
        == "herdr-77"
    )
    # Non-role targets pass through untouched
    assert omnigent_agent.resolve_role_target("raw-session-1", None, roles_file=roles_file) == (
        "raw-session-1"
    )

    with pytest.raises(omnigent_agent.Fail, match="not found in role directory"):
        omnigent_agent.resolve_role_target("role:unknown", None, roles_file=roles_file)


def test_resolve_role_yaml_file_fallback(tmp_path: Path) -> None:
    roles_yml = tmp_path / "roles.yml"
    roles_yml.write_text(
        "schema_version: 1\nroles:\n  cos:\n    backend: native\n    target_id: native-cos-9\n",
        encoding="utf-8",
    )
    assert (
        omnigent_agent.resolve_role_target("role:cos", None, roles_file=roles_yml) == "native-cos-9"
    )


def test_relay_resolves_role_target_programmatically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roles_file = _write_roles(
        tmp_path / "roles.json",
        {"cos": {"backend": "omnigent", "target_id": "sess-cos-live", "previous_id": None}},
    )
    og = _StubOmnigent(
        {
            (
                "GET",
                f"/v1/sessions/sess-cos-live{omnigent_agent.SLIM}",
            ): {"id": "sess-cos-live", "status": "idle", "pending_elicitations": []},
        }
    )
    og.roles_file = roles_file

    sent_to: list[str] = []

    def fake_send(_og: Any, sid: str, _text: str, *_args: Any, **_kwargs: Any) -> tuple[str, bool]:
        sent_to.append(sid)
        return "delivered", True

    monkeypatch.setattr(omnigent_agent, "send", fake_send)
    monkeypatch.setattr(omnigent_agent, "still_open", lambda *_args: "")

    line = omnigent_agent.relay(og, "role:cos", "hello coordinator", 5.0)
    assert sent_to == ["sess-cos-live"]
    assert "sess-cos-live: delivered" in line


def test_rebind_role_success_and_graceful_fallback() -> None:
    og_ok = _StubOmnigent(
        {
            ("POST", "/v1/roles/cos/rebind"): {
                "ok": True,
                "transferred_subscriptions": 2,
                "superseded_by": "sess-2",
            }
        }
    )
    res = og_ok.rebind_role("cos", "sess-2", previous_id="sess-1")
    assert res is not None
    assert res["transferred_subscriptions"] == 2
    assert og_ok.calls[0] == (
        "POST",
        "/v1/roles/cos/rebind",
        {
            "target_id": "sess-2",
            "previous_id": "sess-1",
            "transfer_subscriptions": True,
            "set_superseded_by": True,
        },
    )

    og_old = _StubOmnigent({})
    assert og_old.rebind_role("cos", "sess-2", previous_id="sess-1") is None


def test_resolve_role_cli_standalone(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    roles_file = _write_roles(
        tmp_path / "roles.json",
        {"cos": {"backend": "herdr", "target_id": "herdr-cos-1", "previous_id": None}},
    )
    rc = omnigent_agent.main(
        ["resolve-role", "role:cos", "--standalone", "--roles-file", str(roles_file)]
    )
    assert rc == 0
    assert capsys.readouterr().out.strip() == "herdr-cos-1"
