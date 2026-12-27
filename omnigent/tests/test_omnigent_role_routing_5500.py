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


# ── F4: Env-var precedence aligned with role_directory.py ────────────────────


def test_env_var_precedence_both_set_matches_role_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cos_scripts = (
        Path(__file__).resolve().parents[2]
        / "chief-of-staff"
        / "skills"
        / "chief-of-staff"
        / "scripts"
    )
    if str(cos_scripts) not in sys.path:
        sys.path.insert(0, str(cos_scripts))
    import role_directory

    dir_file = _write_roles(
        tmp_path / "dir_roles.json",
        {"cos": {"backend": "omnigent", "target_id": "from-role-dir-env", "previous_id": None}},
    )
    cos_file = _write_roles(
        tmp_path / "cos_roles.json",
        {"cos": {"backend": "omnigent", "target_id": "from-cos-env", "previous_id": None}},
    )
    monkeypatch.setenv("ROLE_DIRECTORY_FILE", str(dir_file))
    monkeypatch.setenv("COS_ROLES_FILE", str(cos_file))

    assert omnigent_agent.find_role_directory() == dir_file.resolve()
    assert role_directory.default_roles_path() == dir_file.resolve()
    assert omnigent_agent.resolve_role_target("role:cos", None) == "from-role-dir-env"

    rc = omnigent_agent.main(["resolve-role", "role:cos", "--standalone"])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "from-role-dir-env"

    monkeypatch.delenv("ROLE_DIRECTORY_FILE")
    assert omnigent_agent.find_role_directory() == cos_file.resolve()
    assert role_directory.default_roles_path() == cos_file.resolve()
    assert omnigent_agent.resolve_role_target("role:cos", None) == "from-cos-env"


# ── F5: YAML # preservation and PyYAML requirement ───────────────────────────


def test_resolve_role_yaml_preserves_hash_in_target_id(tmp_path: Path) -> None:
    roles_yml = tmp_path / "roles.yml"
    roles_yml.write_text(
        'schema_version: 1\nroles:\n  cos:\n    backend: native\n    target_id: "team#2"\n'
        "  pm:\n    backend: native\n    target_id: team#2\n",
        encoding="utf-8",
    )
    assert omnigent_agent.resolve_role_target("role:cos", None, roles_file=roles_yml) == "team#2"
    assert omnigent_agent.resolve_role_target("role:pm", None, roles_file=roles_yml) == "team#2"


def test_resolve_role_yaml_requires_pyyaml_while_json_stays_stdlib(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roles_yml = tmp_path / "roles.yml"
    roles_yml.write_text(
        "schema_version: 1\nroles:\n  cos:\n    backend: native\n    target_id: team#2\n",
        encoding="utf-8",
    )
    roles_json = _write_roles(
        tmp_path / "roles.json",
        {"cos": {"backend": "native", "target_id": "json-cos-1", "previous_id": None}},
    )

    monkeypatch.setitem(sys.modules, "yaml", None)
    with pytest.raises(omnigent_agent.Fail, match="requires PyYAML"):
        omnigent_agent.load_role_directory(roles_yml)

    # JSON remains 100% stdlib-only even when PyYAML is absent
    assert (
        omnigent_agent.resolve_role_target("role:cos", None, roles_file=roles_json) == "json-cos-1"
    )


# ── F8: Remaining mutation gaps ──────────────────────────────────────────────


def test_find_role_directory_yaml_only_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ROLE_DIRECTORY_FILE", raising=False)
    monkeypatch.delenv("COS_ROLES_FILE", raising=False)
    roles_yml = tmp_path / "roles.yml"
    roles_yml.write_text(
        "schema_version: 1\nroles:\n  cos:\n    backend: herdr\n    target_id: yaml-only-1\n",
        encoding="utf-8",
    )
    found = omnigent_agent.find_role_directory(start=tmp_path)
    assert found == roles_yml.resolve()
    assert omnigent_agent.resolve_role_target("role:cos", None, roles_file=found) == "yaml-only-1"


def test_resolve_role_falls_back_when_native_alias_is_unbound(tmp_path: Path) -> None:
    roles_file = _write_roles(
        tmp_path / "roles.json",
        {"cos": {"backend": "omnigent", "target_id": "file-fallback-cos", "previous_id": None}},
    )
    # Server supports GET /v1/roles/<role> (HTTP 200) but role is unbound (target_id: None)
    og = _StubOmnigent({("GET", "/v1/roles/cos"): {"role": "cos", "target_id": None}})
    og.roles_file = roles_file
    assert og.session_id("role:cos") == "file-fallback-cos"


def test_resolve_role_cli_standalone_does_not_connect_to_omnigent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    roles_file = _write_roles(
        tmp_path / "roles.json",
        {"cos": {"backend": "native", "target_id": "standalone-cos", "previous_id": None}},
    )

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Omnigent() must not be constructed in --standalone mode")

    monkeypatch.setattr(omnigent_agent, "Omnigent", boom)
    rc = omnigent_agent.main(
        ["resolve-role", "role:cos", "--standalone", "--roles-file", str(roles_file)]
    )
    assert rc == 0
    assert capsys.readouterr().out.strip() == "standalone-cos"


def test_cli_role_resolution_for_owner_said_withdraw_approve_wait_and_broadcast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    roles_file = _write_roles(
        tmp_path / "roles.json",
        {
            "cos": {"backend": "omnigent", "target_id": "sess-cos-99", "previous_id": None},
            "pm-a": {"backend": "omnigent", "target_id": "sess-pma-11", "previous_id": None},
            "pm-b": {"backend": "omnigent", "target_id": "sess-pmb-22", "previous_id": None},
        },
    )
    og = _StubOmnigent(
        {
            (
                "GET",
                f"/v1/sessions/sess-cos-99{omnigent_agent.SLIM}",
            ): {"id": "sess-cos-99", "host_id": "host-1", "workspace": str(tmp_path)},
        }
    )
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *_a, **_kw: og)

    seen: dict[str, Any] = {}

    def fake_owner_said(_og: Any, sid: str, quote: str) -> tuple[bool, str]:
        seen["owner-said"] = (sid, quote)
        return True, f"matched {sid}"

    def fake_withdraw(_og: Any, sid: str, card: str | None) -> list[str]:
        seen["withdraw"] = (sid, card)
        return [f"withdrew {sid}"]

    def fake_approve(_og: Any, sid: str, decline: bool) -> tuple[list[str], bool]:
        seen["approve"] = (sid, decline)
        return [f"approved {sid}"], False

    def fake_cover(_og: Any, sid: str, _ended: dict[str, str]) -> None:
        seen["wait_cover"] = sid

    def fake_wait(_og: Any, sid: str, *_args: Any, **_kwargs: Any) -> str:
        seen["wait"] = sid
        return f"waited {sid}"

    def fake_broadcast_targets(
        _og: Any,
        _leads: Any,
        _active_hours: Any,
        include: list[str],
        _project: Any,
        _host: Any,
        exclude: list[str],
    ) -> tuple[list[tuple[str, str]], list[str]]:
        seen["broadcast"] = (list(include), list(exclude))
        return [(s, s) for s in include if s not in exclude], []

    monkeypatch.setattr(omnigent_agent, "owner_said", fake_owner_said)
    monkeypatch.setattr(omnigent_agent, "withdraw", fake_withdraw)
    monkeypatch.setattr(omnigent_agent, "approve", fake_approve)
    monkeypatch.setattr(omnigent_agent, "cover", fake_cover)
    monkeypatch.setattr(omnigent_agent, "wait", fake_wait)
    monkeypatch.setattr(omnigent_agent, "told_at", lambda *_a, **_kw: None)
    monkeypatch.setattr(omnigent_agent, "report_cold_start", lambda *_a, **_kw: None)
    monkeypatch.setattr(omnigent_agent, "finish_delivered", lambda *_a, **_kw: None)
    monkeypatch.setattr(omnigent_agent, "broadcast_targets", fake_broadcast_targets)

    assert (
        omnigent_agent.main(["--roles-file", str(roles_file), "owner-said", "role:cos", "ship it"])
        == 0
    )
    assert seen["owner-said"] == ("sess-cos-99", "ship it")

    assert omnigent_agent.main(["--roles-file", str(roles_file), "withdraw", "role:cos"]) == 0
    assert seen["withdraw"] == ("sess-cos-99", "")

    assert omnigent_agent.main(["--roles-file", str(roles_file), "approve", "role:cos"]) == 0
    assert seen["approve"] == ("sess-cos-99", False)

    report_path = tmp_path / "report.md"
    assert (
        omnigent_agent.main(["--roles-file", str(roles_file), "wait", "role:cos", str(report_path)])
        == 0
    )
    assert seen["wait_cover"] == "sess-cos-99"
    assert seen["wait"] == "sess-cos-99"

    assert (
        omnigent_agent.main(
            [
                "--roles-file",
                str(roles_file),
                "broadcast",
                "stop now",
                "--dry-run",
                "--include",
                "role:pm-a",
                "--exclude",
                "role:pm-b",
            ]
        )
        == 0
    )
    assert seen["broadcast"] == (["sess-pma-11"], ["sess-pmb-22"])
    capsys.readouterr()


# ── P3 F7: Validation parity between role_directory.py and omnigent_agent.py ──


@pytest.mark.parametrize(
    "label,payload",
    [
        (
            "embedded_newline_target_id",
            {"schema_version": 1, "roles": {"cos": {"backend": "omnigent", "target_id": "s1\ns2"}}},
        ),
        (
            "non_integer_schema_version_str",
            {"schema_version": "not-a-number", "roles": {"cos": {"target_id": "s1"}}},
        ),
        (
            "bool_schema_version",
            {"schema_version": True, "roles": {"cos": {"target_id": "s1"}}},
        ),
        (
            "float_schema_version",
            {"schema_version": 1.5, "roles": {"cos": {"target_id": "s1"}}},
        ),
        (
            "non_string_backend",
            {"schema_version": 1, "roles": {"cos": {"backend": 123, "target_id": "s1"}}},
        ),
        (
            "non_string_non_null_previous_id",
            {
                "schema_version": 1,
                "roles": {"cos": {"backend": "omnigent", "target_id": "s1", "previous_id": 42}},
            },
        ),
        (
            "empty_previous_id",
            {
                "schema_version": 1,
                "roles": {"cos": {"backend": "omnigent", "target_id": "s1", "previous_id": ""}},
            },
        ),
        (
            "invalid_sibling_entry_pm_target_id_42",
            {
                "schema_version": 1,
                "roles": {
                    "cos": {"backend": "omnigent", "target_id": "s1"},
                    "pm": {"backend": "omnigent", "target_id": 42},
                },
            },
        ),
        (
            "invalid_role_key_double_dot",
            {
                "schema_version": 1,
                "roles": {
                    "cos": {"backend": "omnigent", "target_id": "s1"},
                    "a..b": {"backend": "omnigent", "target_id": "s2"},
                },
            },
        ),
    ],
)
def test_both_readers_reject_malformed_role_entries(
    tmp_path: Path,
    label: str,
    payload: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    cos_scripts = (
        Path(__file__).resolve().parents[2]
        / "chief-of-staff"
        / "skills"
        / "chief-of-staff"
        / "scripts"
    )
    if str(cos_scripts) not in sys.path:
        sys.path.insert(0, str(cos_scripts))
    import role_directory

    roles_file = tmp_path / f"{label}.json"
    roles_file.write_text(json.dumps(payload), encoding="utf-8")

    # 1) role_directory.py rejects via API and CLI
    with pytest.raises(role_directory.RoleDirectoryError):
        role_directory.resolve_role("role:cos", path=roles_file)
    assert role_directory.main(["resolve", "role:cos", "--file", str(roles_file)]) == 1
    assert "error:" in capsys.readouterr().err

    # 2) omnigent_agent.py rejects via API and standalone CLI
    with pytest.raises(omnigent_agent.Fail):
        omnigent_agent.resolve_role_target("role:cos", None, roles_file=roles_file)
    rc = omnigent_agent.main(
        ["resolve-role", "role:cos", "--standalone", "--roles-file", str(roles_file)]
    )
    assert rc != 0
    capsys.readouterr()


@pytest.mark.parametrize("bad_target", ["role:a..b", "role:../escape", "role:bad name", "role:"])
def test_both_readers_reject_invalid_role_name_targets(
    tmp_path: Path,
    bad_target: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cos_scripts = (
        Path(__file__).resolve().parents[2]
        / "chief-of-staff"
        / "skills"
        / "chief-of-staff"
        / "scripts"
    )
    if str(cos_scripts) not in sys.path:
        sys.path.insert(0, str(cos_scripts))
    import role_directory

    roles_file = _write_roles(
        tmp_path / "roles.json",
        {"cos": {"backend": "omnigent", "target_id": "s1", "previous_id": None}},
    )

    # 1) role_directory.py rejects invalid role target via API and CLI
    with pytest.raises(role_directory.RoleDirectoryError):
        role_directory.resolve_role(bad_target, path=roles_file)
    assert role_directory.main(["resolve", bad_target, "--file", str(roles_file)]) == 1
    assert "error:" in capsys.readouterr().err

    # 2) omnigent_agent.py rejects invalid role target via API (with and without native resolver)
    #    and standalone CLI, and never invokes the native alias resolver.
    og = _StubOmnigent({})
    og.roles_file = roles_file
    alias_calls: list[str] = []
    real_resolve_alias = og.resolve_role_alias

    def spy_resolve_alias(role_name: str) -> str | None:
        alias_calls.append(role_name)
        return real_resolve_alias(role_name)

    og.resolve_role_alias = spy_resolve_alias  # type: ignore[method-assign]

    with pytest.raises(omnigent_agent.Fail):
        omnigent_agent.resolve_role_target(bad_target, None, roles_file=roles_file)
    with pytest.raises(omnigent_agent.Fail):
        omnigent_agent.resolve_role_target(bad_target, og, roles_file=roles_file)
    with pytest.raises(omnigent_agent.Fail):
        og.session_id(bad_target)
    assert alias_calls == []
    assert og.calls == []

    rc = omnigent_agent.main(
        ["resolve-role", bad_target, "--standalone", "--roles-file", str(roles_file)]
    )
    assert rc != 0
    capsys.readouterr()


# ── P3 F8: Malformed YAML through omnigent_agent.py ──────────────────────────


def test_omnigent_agent_rejects_malformed_yaml(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad_yml = tmp_path / "roles.yml"
    bad_yml.write_text("schema_version: 1\nroles: [unclosed\n", encoding="utf-8")

    with pytest.raises(omnigent_agent.Fail, match="malformed YAML"):
        omnigent_agent.load_role_directory(bad_yml)

    with pytest.raises(omnigent_agent.Fail, match="malformed YAML"):
        omnigent_agent.resolve_role_target("role:cos", None, roles_file=bad_yml)

    rc = omnigent_agent.main(
        ["resolve-role", "role:cos", "--standalone", "--roles-file", str(bad_yml)]
    )
    assert rc != 0
    assert "malformed YAML" in capsys.readouterr().err
