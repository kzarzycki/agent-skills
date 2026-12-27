"""Unit tests for the backend-agnostic role routing directory and atomic takeover (#5500)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import role_directory


def test_multi_role_set_get_list_resolve_and_previous_tracking(tmp_path: Path) -> None:
    roles_file = tmp_path / "roles.json"

    first = role_directory.set_role(
        "cos",
        target_id="sess-cos-1",
        backend="omnigent",
        reason="initial setup",
        path=roles_file,
    )
    assert first["updated"] is True
    assert first["role"] == "cos"
    assert first["backend"] == "omnigent"
    assert first["target_id"] == "sess-cos-1"
    assert first["previous_id"] is None
    assert first["updated_at"].endswith("Z")

    pm_a = role_directory.set_role(
        "project-a-pm",
        target_id="herdr-pm-a",
        backend="herdr",
        path=roles_file,
    )
    pm_b = role_directory.set_role(
        "project-b-pm",
        target_id="native-pm-b",
        backend="native",
        path=roles_file,
    )
    assert pm_a["backend"] == "herdr"
    assert pm_b["backend"] == "native"

    # Updating cos automatically shifts previous target_id into previous_id
    second = role_directory.set_role(
        "cos",
        target_id="sess-cos-2",
        backend="omnigent",
        expected_etag=pm_b["etag"],
        path=roles_file,
    )
    assert second["target_id"] == "sess-cos-2"
    assert second["previous_id"] == "sess-cos-1"

    # Stale etag fails closed
    with pytest.raises(role_directory.RoleConflictError, match="etag mismatch"):
        role_directory.set_role(
            "cos",
            target_id="sess-cos-3",
            expected_etag=first["etag"],
            path=roles_file,
        )

    # get, list, and resolve with role:<name> and bare name
    got = role_directory.get_role("role:cos", path=roles_file)
    assert got["target_id"] == "sess-cos-2"
    assert got["previous_id"] == "sess-cos-1"

    listed = role_directory.list_roles(path=roles_file)
    assert sorted(listed["roles"].keys()) == ["cos", "project-a-pm", "project-b-pm"]

    resolved = role_directory.resolve_role("role:project-a-pm", path=roles_file)
    assert resolved["target_id"] == "herdr-pm-a"
    assert resolved["backend"] == "herdr"

    with pytest.raises(role_directory.RoleDirectoryError, match="bound to backend"):
        role_directory.resolve_role("role:project-a-pm", backend="omnigent", path=roles_file)

    with pytest.raises(role_directory.RoleNotFoundError):
        role_directory.get_role("unknown-role", path=roles_file)


def test_yaml_file_roundtrip_and_invalid_role_names(tmp_path: Path) -> None:
    roles_yml = tmp_path / "roles.yml"
    role_directory.set_role("cos", target_id="sess-1", backend="omnigent", path=roles_yml)
    got = role_directory.get_role("cos", path=roles_yml)
    assert got["target_id"] == "sess-1"
    assert got["backend"] == "omnigent"

    for bad in ("", "role:", "../escape", "bad name", "role/slash"):
        with pytest.raises(role_directory.RoleDirectoryError):
            role_directory.normalize_role_name(bad)


def test_takeover_updates_roles_board_and_calls_omnigent_rebind(tmp_path: Path) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_file.write_text(
        "# Coordinator Board\n\n## Owner contact\n\n- Host: example-host\n\n## Follow\n\n- none\n",
        encoding="utf-8",
    )

    role_directory.set_role("cos", target_id="sess-old", backend="omnigent", path=roles_file)

    captured: list[tuple[str, str, dict[str, Any]]] = []

    def fake_rebind(server: str, role: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        captured.append((server, role, payload))
        return 200, {"ok": True, "transferred_subscriptions": 3, "superseded_by": "sess-new"}

    res = role_directory.takeover(
        "cos",
        target_id="sess-new",
        backend="omnigent",
        path=roles_file,
        board_path=board_file,
        server="https://omnigent.example",
        reason="rotation",
        rebind_fn=fake_rebind,
    )

    assert res["role"] == "cos"
    assert res["target_id"] == "sess-new"
    assert res["previous_id"] == "sess-old"
    assert res["rebind_status"] == "rebound"
    assert res["rebind_detail"]["transferred_subscriptions"] == 3
    assert res["board"]["updated"] is True

    # Verify rebind payload
    assert len(captured) == 1
    assert captured[0][0] == "https://omnigent.example"
    assert captured[0][1] == "cos"
    assert captured[0][2]["target_id"] == "sess-new"
    assert captured[0][2]["previous_id"] == "sess-old"
    assert captured[0][2]["transfer_subscriptions"] is True
    assert captured[0][2]["set_superseded_by"] is True

    # Verify board.md updated in place under ## Owner contact
    board_text = board_file.read_text(encoding="utf-8")
    assert "## Owner contact" in board_text
    assert "- Role `cos`: `sess-new` (backend: `omnigent`, previous: `sess-old`" in board_text
    assert "## Follow" in board_text

    # Second takeover replaces the existing role line cleanly rather than duplicating it
    role_directory.takeover(
        "cos",
        target_id="sess-newer",
        backend="omnigent",
        path=roles_file,
        board_path=board_file,
        server="https://omnigent.example",
        rebind_fn=fake_rebind,
    )
    board_text_2 = board_file.read_text(encoding="utf-8")
    assert board_text_2.count("- Role `cos`:") == 1
    assert "`sess-newer`" in board_text_2
    assert "previous: `sess-new`" in board_text_2


@pytest.mark.parametrize("status_code", [404, 405, 501])
def test_takeover_falls_back_gracefully_when_rebind_unsupported(
    tmp_path: Path, status_code: int
) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_file.write_text("# Board\n", encoding="utf-8")
    role_directory.set_role("cos", target_id="sess-1", backend="omnigent", path=roles_file)

    def unsupported_rebind(server: str, role: str, payload: dict[str, Any]) -> tuple[int, str]:
        return status_code, "Not Found"

    res = role_directory.takeover(
        "cos",
        target_id="sess-2",
        backend="omnigent",
        path=roles_file,
        board_path=board_file,
        server="https://omnigent.example",
        rebind_fn=unsupported_rebind,
    )
    assert res["target_id"] == "sess-2"
    assert res["previous_id"] == "sess-1"
    assert res["rebind_status"] == "fallback"
    assert f"HTTP {status_code}" in res["rebind_detail"]
    assert role_directory.get_role("cos", path=roles_file)["target_id"] == "sess-2"
    assert "## Owner contact" in board_file.read_text(encoding="utf-8")


def test_takeover_skips_rebind_on_non_omnigent_backend(tmp_path: Path) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_file.write_text("# PM Board\n", encoding="utf-8")

    called = False

    def should_not_call(*_args: Any) -> tuple[int, dict[str, Any]]:
        nonlocal called
        called = True
        return 200, {}

    res = role_directory.takeover(
        "project-a-pm",
        target_id="herdr-new",
        backend="herdr",
        path=roles_file,
        board_path=board_file,
        server="https://omnigent.example",
        rebind_fn=should_not_call,
    )
    assert called is False
    assert res["rebind_status"] == "skipped"
    assert res["target_id"] == "herdr-new"
    assert "- Role `project-a-pm`: `herdr-new` (backend: `herdr`" in board_file.read_text(
        encoding="utf-8"
    )


def test_cli_commands_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_file.write_text("# Board\n", encoding="utf-8")

    assert (
        role_directory.main(
            [
                "set",
                "cos",
                "--target",
                "sess-a",
                "--backend",
                "omnigent",
                "--file",
                str(roles_file),
                "--json",
            ]
        )
        == 0
    )
    out = json.loads(capsys.readouterr().out)
    assert out["target_id"] == "sess-a"

    assert role_directory.main(["resolve", "role:cos", "--file", str(roles_file)]) == 0
    assert capsys.readouterr().out.strip() == "sess-a"

    assert role_directory.main(["get", "cos", "--file", str(roles_file), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["target_id"] == "sess-a"

    assert role_directory.main(["list", "--file", str(roles_file), "--json"]) == 0
    assert "cos" in json.loads(capsys.readouterr().out)["roles"]

    assert (
        role_directory.main(
            [
                "takeover",
                "cos",
                "--target",
                "sess-b",
                "--file",
                str(roles_file),
                "--board",
                str(board_file),
                "--skip-rebind",
                "--json",
            ]
        )
        == 0
    )
    take_out = json.loads(capsys.readouterr().out)
    assert take_out["target_id"] == "sess-b"
    assert take_out["previous_id"] == "sess-a"
    assert take_out["rebind_status"] == "skipped"
    assert take_out["board"]["updated"] is True

    # Unknown role exits 1 cleanly
    assert role_directory.main(["get", "missing", "--file", str(roles_file)]) == 1
    assert "error:" in capsys.readouterr().err
