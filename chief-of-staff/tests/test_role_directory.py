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
        return 200, {
            "ok": True,
            "transferred_subscriptions": ["sub-1", "sub-2", "sub-3"],
            "superseded_by": "sess-new",
        }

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
    assert res["rebind_detail"]["transferred_subscriptions"] == ["sub-1", "sub-2", "sub-3"]
    assert res["board"]["updated"] is True

    # Verify rebind payload matches SessionAliasRebindRequest schema
    assert len(captured) == 1
    assert captured[0][0] == "https://omnigent.example"
    assert captured[0][1] == "cos"
    assert captured[0][2] == {
        "new_session_id": "sess-new",
        "previous_session_id": "sess-old",
    }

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


# ── F1: Atomic takeover transaction, lock serialization, and board failure rollback ──


def test_takeover_serializes_overlapping_takeovers_without_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_file.write_text("# Board\n\n## Owner contact\n\n- Session: init\n", encoding="utf-8")
    initial = role_directory.set_role(
        "cos", target_id="sess-init", backend="omnigent", path=roles_file
    )

    entered_rebind = threading.Event()
    release_rebind = threading.Event()
    second_entering_flock = threading.Event()
    second_acquired_flock = threading.Event()
    second_ident: list[int] = []
    acquired_before_release: list[bool] = []

    real_flock = role_directory.fcntl.flock

    def traced_flock(fd: int, operation: int) -> None:
        is_second_ex = (
            operation == role_directory.fcntl.LOCK_EX
            and bool(second_ident)
            and threading.get_ident() == second_ident[0]
        )
        if is_second_ex:
            second_entering_flock.set()
        real_flock(fd, operation)
        if is_second_ex:
            acquired_before_release.append(not release_rebind.is_set())
            second_acquired_flock.set()

    monkeypatch.setattr(role_directory.fcntl, "flock", traced_flock)

    def slow_rebind(
        _server: str, _role: str, _payload: dict[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        entered_rebind.set()
        release_rebind.wait(timeout=5.0)
        return 200, {"ok": True}

    def fast_rebind(
        _server: str, _role: str, _payload: dict[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        return 200, {"ok": True}

    results: dict[str, Any] = {}
    errors: dict[str, Exception] = {}

    def run_first() -> None:
        try:
            results["first"] = role_directory.takeover(
                "cos",
                target_id="sess-winner",
                backend="omnigent",
                path=roles_file,
                board_path=board_file,
                server="https://omnigent.example",
                expected_etag=initial["etag"],
                rebind_fn=slow_rebind,
            )
        except role_directory.RoleDirectoryError as exc:  # pragma: no cover - defensive
            errors["first"] = exc

    def run_second() -> None:
        second_ident.append(threading.get_ident())
        assert entered_rebind.wait(timeout=5.0)
        try:
            results["second"] = role_directory.takeover(
                "cos",
                target_id="sess-loser",
                backend="omnigent",
                path=roles_file,
                board_path=board_file,
                server="https://omnigent.example",
                expected_etag=initial["etag"],
                rebind_fn=fast_rebind,
            )
        except role_directory.RoleDirectoryError as exc:
            errors["second"] = exc

    t1 = threading.Thread(target=run_first)
    t2 = threading.Thread(target=run_second)
    t1.start()
    t2.start()
    assert entered_rebind.wait(timeout=5.0)
    assert second_entering_flock.wait(timeout=5.0)
    assert not second_acquired_flock.is_set()

    # F8: During paused rebind, both lock files must independently reject nonblocking LOCK_EX.
    for lock_file in (tmp_path / ".roles.json.lock", tmp_path / ".board.md.lock"):
        assert lock_file.exists()
        with lock_file.open("a+", encoding="utf-8") as probe, pytest.raises(BlockingIOError):
            real_flock(
                probe.fileno(),
                role_directory.fcntl.LOCK_EX | role_directory.fcntl.LOCK_NB,
            )

    release_rebind.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert second_acquired_flock.is_set()
    assert acquired_before_release and all(not flag for flag in acquired_before_release)
    assert "first" in results
    assert isinstance(errors.get("second"), role_directory.RoleConflictError)
    # Neither roles.json nor board.md drifted
    assert role_directory.get_role("cos", path=roles_file)["target_id"] == "sess-winner"
    board_text = board_file.read_text(encoding="utf-8")
    assert "`sess-winner`" in board_text
    assert "`sess-loser`" not in board_text


def test_takeover_rolls_back_directory_when_board_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_before = "# Board\n\n## Owner contact\n\n- Role `cos`: `sess-old` (backend: `omnigent`)\n"
    board_file.write_text(board_before, encoding="utf-8")
    role_directory.set_role("cos", target_id="sess-old", backend="omnigent", path=roles_file)
    roles_before = roles_file.read_text(encoding="utf-8")

    real_replace = role_directory.os.replace

    def failing_board_replace(src: Any, dst: Any) -> None:
        if Path(dst).resolve() == board_file.resolve():
            raise OSError("simulated board write failure")
        real_replace(src, dst)

    monkeypatch.setattr(role_directory.os, "replace", failing_board_replace)

    with pytest.raises(OSError, match="simulated board write failure"):
        role_directory.takeover(
            "cos",
            target_id="sess-new",
            backend="omnigent",
            path=roles_file,
            board_path=board_file,
            skip_rebind=True,
        )

    assert roles_file.read_text(encoding="utf-8") == roles_before
    assert board_file.read_text(encoding="utf-8") == board_before


# ── F2: Board replacement scoped strictly to ## Owner contact ────────────────


def test_takeover_board_update_scoped_to_owner_contact_section(tmp_path: Path) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_file.write_text(
        "# Coordinator Board\n\n"
        "## Owner contact\n\n"
        "- Session: one\n\n"
        "## Follow\n\n"
        "- Role `cos`: historical\n",
        encoding="utf-8",
    )
    role_directory.set_role("cos", target_id="sess-1", backend="omnigent", path=roles_file)

    role_directory.takeover(
        "cos",
        target_id="sess-2",
        backend="omnigent",
        path=roles_file,
        board_path=board_file,
        skip_rebind=True,
    )
    text_1 = board_file.read_text(encoding="utf-8")
    owner_part, follow_part = text_1.split("## Follow", 1)
    assert "- Session: one" in owner_part
    assert "- Role `cos`: `sess-2` (backend: `omnigent`, previous: `sess-1`" in owner_part
    assert "- Role `cos`: historical" in follow_part
    assert "`sess-2`" not in follow_part

    # Subsequent takeover updates only the line inside ## Owner contact
    role_directory.takeover(
        "cos",
        target_id="sess-3",
        backend="omnigent",
        path=roles_file,
        board_path=board_file,
        skip_rebind=True,
    )
    text_2 = board_file.read_text(encoding="utf-8")
    owner_part_2, follow_part_2 = text_2.split("## Follow", 1)
    assert owner_part_2.count("- Role `cos`:") == 1
    assert "`sess-3`" in owner_part_2
    assert "- Role `cos`: historical" in follow_part_2


# ── F3 & F8: Single-login discovery, fallback note, and real local HTTP server ──


def test_takeover_real_http_server_rebind_200_and_409_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import http.server
    import threading

    requests_seen: list[dict[str, Any]] = []
    next_response: dict[str, Any] = {
        "status": 200,
        "body": {
            "ok": True,
            "transferred_subscriptions": ["sub-1", "sub-2", "sub-3", "sub-4"],
            "superseded_by": "sess-2",
        },
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            requests_seen.append(
                {
                    "method": "POST",
                    "path": self.path,
                    "auth": self.headers.get("Authorization"),
                    "payload": json.loads(raw),
                }
            )
            status = next_response["status"]
            body_bytes = json.dumps(next_response["body"]).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body_bytes)))
            self.end_headers()
            self.wfile.write(body_bytes)

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        # Configure single-login auth_tokens.json to exercise single-login discovery (F3)
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
        monkeypatch.delenv("OMNIGENT_TOKEN", raising=False)
        monkeypatch.delenv("OMNIGENT_API_TOKEN", raising=False)
        monkeypatch.delenv("OMNIGENT_RUNNER_TOKEN", raising=False)
        auth_dir = tmp_path / ".omnigent"
        auth_dir.mkdir(parents=True, exist_ok=True)
        (auth_dir / "auth_tokens.json").write_text(
            json.dumps({base_url: {"access_token": "tok-real-http"}}),
            encoding="utf-8",
        )

        roles_file = tmp_path / "roles.json"
        board_file = tmp_path / "board.md"
        board_file.write_text("# Board\n\n## Owner contact\n\n- Host: local\n", encoding="utf-8")
        role_directory.set_role("cos", target_id="sess-1", backend="omnigent", path=roles_file)

        # 1) 200 success via production _default_rebind_request + single-login discovery
        res = role_directory.takeover(
            "cos",
            target_id="sess-2",
            backend="omnigent",
            path=roles_file,
            board_path=board_file,
            reason="live rotation",
        )
        assert res["rebind_status"] == "rebound"
        assert res["rebind_detail"]["transferred_subscriptions"] == [
            "sub-1",
            "sub-2",
            "sub-3",
            "sub-4",
        ]
        assert len(requests_seen) == 1
        req = requests_seen[0]
        assert req["method"] == "POST"
        assert req["path"] == "/v1/session-aliases/role:cos/rebind"
        assert req["auth"] == "Bearer tok-real-http"
        assert req["payload"] == {
            "new_session_id": "sess-2",
            "previous_session_id": "sess-1",
        }
        assert role_directory.get_role("cos", path=roles_file)["target_id"] == "sess-2"
        assert "`sess-2`" in board_file.read_text(encoding="utf-8")

        # 2) 409 conflict rolls back both roles.json and board.md and exits 1 in CLI
        roles_snapshot = roles_file.read_text(encoding="utf-8")
        board_snapshot = board_file.read_text(encoding="utf-8")
        next_response["status"] = 409
        next_response["body"] = {"error": "stale generation"}

        rc = role_directory.main(
            [
                "takeover",
                "cos",
                "--target",
                "sess-3",
                "--file",
                str(roles_file),
                "--board",
                str(board_file),
            ]
        )
        assert rc == 1
        assert "HTTP 409" in capsys.readouterr().err
        assert roles_file.read_text(encoding="utf-8") == roles_snapshot
        assert board_file.read_text(encoding="utf-8") == board_snapshot
        assert len(requests_seen) == 2
        assert requests_seen[1]["payload"]["new_session_id"] == "sess-3"

        # 3) Plain FastAPI 404 (absent route) falls back and notes native GET alias precedence
        next_response["status"] = 404
        next_response["body"] = {"detail": "Not Found"}
        rc_fallback = role_directory.main(
            [
                "takeover",
                "cos",
                "--target",
                "sess-4",
                "--file",
                str(roles_file),
                "--board",
                str(board_file),
            ]
        )
        assert rc_fallback == 0
        out_fallback = capsys.readouterr().out
        assert "rebind=fallback" in out_fallback
        assert "native GET role alias resolution" in out_fallback
    finally:
        server.shutdown()
        server.server_close()


# ── F4: Env var precedence ───────────────────────────────────────────────────


def test_env_var_precedence_prefers_role_directory_file_over_cos_roles_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p_role = tmp_path / "role_dir.json"
    p_cos = tmp_path / "cos_roles.json"
    monkeypatch.setenv("ROLE_DIRECTORY_FILE", str(p_role))
    monkeypatch.setenv("COS_ROLES_FILE", str(p_cos))
    assert role_directory.default_roles_path(tmp_path) == p_role.resolve()

    monkeypatch.delenv("ROLE_DIRECTORY_FILE")
    assert role_directory.default_roles_path(tmp_path) == p_cos.resolve()


# ── F7: Read validation, malformed YAML, and non-numeric schema_version ──────


@pytest.mark.parametrize(
    "filename,content",
    [
        ("roles.yml", "roles: [unclosed\n"),
        ("roles.json", json.dumps({"schema_version": "not-a-number", "roles": {}})),
        ("roles.json", json.dumps({"schema_version": True, "roles": {}})),
        ("roles.json", json.dumps({"schema_version": 1, "roles": {"cos": {"target_id": ""}}})),
        ("roles.json", json.dumps({"schema_version": 1, "roles": {"cos": {"target_id": 123}}})),
        (
            "roles.json",
            json.dumps({"schema_version": 1, "roles": {"cos": {"target_id": "s1", "backend": ""}}}),
        ),
        (
            "roles.json",
            json.dumps(
                {"schema_version": 1, "roles": {"cos": {"target_id": "s1", "previous_id": ""}}}
            ),
        ),
        (
            "roles.json",
            json.dumps(
                {"schema_version": 1, "roles": {"cos": {"target_id": "s1", "previous_id": 42}}}
            ),
        ),
    ],
)
def test_read_validation_and_malformed_inputs_return_exit_1(
    tmp_path: Path, filename: str, content: str, capsys: pytest.CaptureFixture[str]
) -> None:
    roles_file = tmp_path / filename
    roles_file.write_text(content, encoding="utf-8")

    with pytest.raises(role_directory.RoleDirectoryError):
        role_directory.load_directory(roles_file)

    rc = role_directory.main(["list", "--file", str(roles_file)])
    assert rc == 1
    assert "error:" in capsys.readouterr().err


# ── P3 F1: Readers never observe tentative/rejected target during paused rebind ─


def test_takeover_readers_never_see_rejected_target_during_paused_rebind(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import http.server
    import importlib.util
    import threading

    og_script = (
        Path(__file__).resolve().parents[2]
        / "omnigent"
        / "skills"
        / "omnigent-agents"
        / "scripts"
        / "omnigent_agent.py"
    )
    spec = importlib.util.spec_from_file_location("omnigent_agent_f1_check", og_script)
    assert spec and spec.loader
    og_mod = importlib.util.module_from_spec(spec)
    sys.modules["omnigent_agent_f1_check"] = og_mod
    spec.loader.exec_module(og_mod)

    rebind_entered = threading.Event()
    release_409 = threading.Event()

    class Paused409Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            rebind_entered.set()
            release_409.wait(timeout=5.0)
            body = json.dumps({"error": "conflict"}).encode("utf-8")
            self.send_response(409)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Paused409Handler)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    try:
        roles_file = tmp_path / "roles.json"
        board_file = tmp_path / "board.md"
        board_before = "# Board\n\n## Owner contact\n\n- Role `cos`: `sess-old`\n"
        board_file.write_text(board_before, encoding="utf-8")
        role_directory.set_role("cos", target_id="sess-old", backend="omnigent", path=roles_file)
        roles_before = roles_file.read_text(encoding="utf-8")

        errors: list[Exception] = []

        def run_takeover() -> None:
            try:
                role_directory.takeover(
                    "cos",
                    target_id="sess-rejected",
                    backend="omnigent",
                    path=roles_file,
                    board_path=board_file,
                    server=base_url,
                )
            except role_directory.RoleDirectoryError as exc:
                errors.append(exc)

        worker = threading.Thread(target=run_takeover)
        worker.start()
        assert rebind_entered.wait(timeout=5.0)

        # While the 409 response is paused, both readers still see the old owner.
        assert role_directory.resolve_role("role:cos", path=roles_file)["target_id"] == "sess-old"
        assert og_mod.resolve_role_target("role:cos", None, roles_file=roles_file) == "sess-old"
        assert (
            og_mod.main(
                ["resolve-role", "role:cos", "--standalone", "--roles-file", str(roles_file)]
            )
            == 0
        )
        assert capsys.readouterr().out.strip() == "sess-old"
        assert board_file.read_text(encoding="utf-8") == board_before

        release_409.set()
        worker.join(timeout=5.0)

        assert len(errors) == 1
        assert "HTTP 409" in str(errors[0])
        assert role_directory.resolve_role("role:cos", path=roles_file)["target_id"] == "sess-old"
        assert og_mod.resolve_role_target("role:cos", None, roles_file=roles_file) == "sess-old"
        assert roles_file.read_text(encoding="utf-8") == roles_before
        assert board_file.read_text(encoding="utf-8") == board_before
    finally:
        server.shutdown()
        server.server_close()


# ── P3 F2: Default board.md creation and explicit --no-board opt-out ─────────


def test_takeover_defaults_to_creating_board_and_supports_no_board(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    roles_file = tmp_path / "roles.json"
    default_board = tmp_path / "board.md"
    assert not default_board.exists()

    rc = role_directory.main(
        [
            "takeover",
            "cos",
            "--target",
            "sess-1",
            "--file",
            str(roles_file),
            "--skip-rebind",
            "--json",
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["board"]["updated"] is True
    assert Path(out["board"]["path"]) == default_board.resolve()
    assert default_board.is_file()
    assert "- Role `cos`: `sess-1`" in default_board.read_text(encoding="utf-8")

    # --no-board skips creating/updating board.md
    no_board_dir = tmp_path / "isolated"
    no_board_dir.mkdir()
    nb_roles = no_board_dir / "roles.json"
    rc_nb = role_directory.main(
        [
            "takeover",
            "cos",
            "--target",
            "sess-2",
            "--file",
            str(nb_roles),
            "--no-board",
            "--skip-rebind",
        ]
    )
    assert rc_nb == 0
    assert "board=none" in capsys.readouterr().out
    assert not (no_board_dir / "board.md").exists()

    # Combining --board and --no-board fails cleanly without mutating roles.json
    roles_snapshot = nb_roles.read_text(encoding="utf-8")
    rc_bad = role_directory.main(
        [
            "takeover",
            "cos",
            "--target",
            "sess-3",
            "--file",
            str(nb_roles),
            "--board",
            str(no_board_dir / "board.md"),
            "--no-board",
            "--skip-rebind",
        ]
    )
    assert rc_bad == 1
    assert "Cannot combine --board with --no-board" in capsys.readouterr().err
    assert nb_roles.read_text(encoding="utf-8") == roles_snapshot


# ── P3/P4 F3: Malformed --server URL rejected before locks or rebind ─────────


@pytest.mark.parametrize(
    "bad_server",
    [
        "missing-scheme.invalid",
        "ftp://127.0.0.1:8080",
        "http://:8080",
        "http://127.0.0.1:8080#dashboard",
        "http://127.0.0.1:8080?x=1",
        "http://127.0.0.1:8080?",
        "http://127.0.0.1:8080#",
        "http://127.0.0.1:8080/?",
        "http://127.0.0.1:8080/#",
        "http://127.0.0.1:abc",
        "http://[::1",
    ],
)
def test_takeover_malformed_server_url_exits_1_without_mutating_files(
    tmp_path: Path, bad_server: str, capsys: pytest.CaptureFixture[str]
) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_before = "# Board\n\n## Owner contact\n\n- Role `cos`: `sess-1`\n"
    board_file.write_text(board_before, encoding="utf-8")
    roles_before = (
        json.dumps(
            {
                "schema_version": 1,
                "roles": {
                    "cos": {
                        "backend": "omnigent",
                        "target_id": "sess-1",
                        "previous_id": None,
                        "updated_at": "2026-12-27T00:00:00Z",
                    }
                },
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    roles_file.write_text(roles_before, encoding="utf-8")

    # 1) Direct API call must reject before creating lock files or invoking rebind_fn
    rebind_called = False

    def should_not_call(*_args: Any) -> tuple[int, dict[str, Any]]:
        nonlocal rebind_called
        rebind_called = True
        return 200, {}

    with pytest.raises(role_directory.RoleDirectoryError):
        role_directory.takeover(
            "cos",
            target_id="sess-2",
            backend="omnigent",
            path=roles_file,
            board_path=board_file,
            server=bad_server,
            rebind_fn=should_not_call,
        )
    assert rebind_called is False
    assert [p for p in tmp_path.iterdir() if p.name.endswith(".lock")] == []

    # 2) CLI exits 1 cleanly without creating lock files or mutating either file
    rc = role_directory.main(
        [
            "takeover",
            "cos",
            "--target",
            "sess-2",
            "--file",
            str(roles_file),
            "--board",
            str(board_file),
            "--server",
            bad_server,
        ]
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "error:" in err
    assert bad_server in err
    assert [p for p in tmp_path.iterdir() if p.name.endswith(".lock")] == []
    assert roles_file.read_text(encoding="utf-8") == roles_before
    assert board_file.read_text(encoding="utf-8") == board_before


# ── P3/P4 F8 & F9: Atomic os.replace failure, pre-rebind staging, long names & YAML CLI ─


def test_atomic_write_os_replace_failure_preserves_existing_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_before = "# Board\n\n## Owner contact\n\n- Role `cos`: `sess-1`\n"
    board_file.write_text(board_before, encoding="utf-8")
    role_directory.set_role("cos", target_id="sess-1", backend="omnigent", path=roles_file)
    roles_before = roles_file.read_text(encoding="utf-8")

    def failing_replace(_src: Any, _dst: Any) -> None:
        raise OSError("simulated os.replace failure")

    monkeypatch.setattr(role_directory.os, "replace", failing_replace)

    with pytest.raises(OSError, match="simulated os.replace failure"):
        role_directory.set_role("cos", target_id="sess-2", backend="omnigent", path=roles_file)

    assert roles_file.read_text(encoding="utf-8") == roles_before
    # Temp files created by mkstemp must be cleaned up on failure
    stray_tmps = [
        p for p in tmp_path.iterdir() if p.name.startswith(".") and not p.name.endswith(".lock")
    ]
    assert stray_tmps == []

    with pytest.raises(OSError, match="simulated os.replace failure"):
        role_directory.takeover(
            "cos",
            target_id="sess-3",
            backend="omnigent",
            path=roles_file,
            board_path=board_file,
            skip_rebind=True,
        )

    assert roles_file.read_text(encoding="utf-8") == roles_before
    assert board_file.read_text(encoding="utf-8") == board_before
    stray_tmps_after = [
        p for p in tmp_path.iterdir() if p.name.startswith(".") and not p.name.endswith(".lock")
    ]
    assert stray_tmps_after == []


def test_takeover_long_basename_files_avoid_enametoolong(tmp_path: Path) -> None:
    # 250-byte filenames are near the 255-byte POSIX NAME_MAX limit.
    roles_file = tmp_path / ("r" * 245 + ".json")
    board_file = tmp_path / ("b" * 247 + ".md")
    board_file.write_text("# Board\n", encoding="utf-8")

    role_directory.set_role("cos", target_id="sess-1", backend="omnigent", path=roles_file)
    res = role_directory.takeover(
        "cos",
        target_id="sess-2",
        backend="omnigent",
        path=roles_file,
        board_path=board_file,
        skip_rebind=True,
    )
    assert res["target_id"] == "sess-2"
    assert res["previous_id"] == "sess-1"
    assert role_directory.resolve_role("role:cos", path=roles_file)["target_id"] == "sess-2"
    assert "`sess-2`" in board_file.read_text(encoding="utf-8")
    stray_tmps = [
        p for p in tmp_path.iterdir() if p.name.startswith(".") and not p.name.endswith(".lock")
    ]
    assert stray_tmps == []


@pytest.mark.parametrize("fail_target", ["roles", "board"])
def test_takeover_stages_before_rebind_and_reports_server_split_on_replace_failure(
    tmp_path: Path,
    fail_target: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_before = "# Board\n\n## Owner contact\n\n- Role `cos`: `sess-1`\n"
    board_file.write_text(board_before, encoding="utf-8")
    role_directory.set_role("cos", target_id="sess-1", backend="omnigent", path=roles_file)
    roles_before = roles_file.read_text(encoding="utf-8")

    staged_during_rebind: list[list[str]] = []

    def inspecting_409_rebind(
        _server: str, _role: str, _payload: dict[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        tmps = sorted(
            p.name for p in tmp_path.iterdir() if p.name.startswith((".roles.tmp.", ".board.tmp."))
        )
        staged_during_rebind.append(tmps)
        return 409, {"error": "conflict"}

    # 1) On HTTP 409, both temp files were staged pre-rebind and then unlinked cleanly.
    with pytest.raises(role_directory.RoleDirectoryError, match="HTTP 409"):
        role_directory.takeover(
            "cos",
            target_id="sess-409",
            backend="omnigent",
            path=roles_file,
            board_path=board_file,
            server="https://omnigent.example",
            rebind_fn=inspecting_409_rebind,
        )
    assert len(staged_during_rebind) == 1
    assert any(n.startswith(".roles.tmp.") for n in staged_during_rebind[0])
    assert any(n.startswith(".board.tmp.") for n in staged_during_rebind[0])
    assert [
        p for p in tmp_path.iterdir() if p.name.startswith(".") and not p.name.endswith(".lock")
    ] == []
    assert roles_file.read_text(encoding="utf-8") == roles_before
    assert board_file.read_text(encoding="utf-8") == board_before

    # 2) On HTTP 200 followed by os.replace failure, report server split + --skip-rebind repair.
    staged_during_rebind.clear()

    def inspecting_200_rebind(
        _server: str, _role: str, _payload: dict[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        tmps = sorted(
            p.name for p in tmp_path.iterdir() if p.name.startswith((".roles.tmp.", ".board.tmp."))
        )
        staged_during_rebind.append(tmps)
        return 200, {"ok": True}

    target_to_fail = roles_file.resolve() if fail_target == "roles" else board_file.resolve()
    real_replace = role_directory.os.replace

    def failing_replace(src: Any, dst: Any) -> None:
        if Path(dst).resolve() == target_to_fail:
            raise OSError("simulated post-rebind replace failure")
        real_replace(src, dst)

    monkeypatch.setattr(role_directory.os, "replace", failing_replace)
    monkeypatch.setattr(role_directory, "_default_rebind_request", inspecting_200_rebind)

    rc = role_directory.main(
        [
            "takeover",
            "cos",
            "--target",
            "sess-2",
            "--file",
            str(roles_file),
            "--board",
            str(board_file),
            "--server",
            "https://omnigent.example",
        ]
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "server already rebound role:cos to sess-2" in err
    assert f"local file {target_to_fail} failed to replace" in err
    assert "re-run takeover --skip-rebind to reconcile" in err
    # Both temp files were staged BEFORE rebind and cleaned up AFTER replace failure.
    assert len(staged_during_rebind) == 1
    assert any(n.startswith(".roles.tmp.") for n in staged_during_rebind[0])
    assert any(n.startswith(".board.tmp.") for n in staged_during_rebind[0])
    assert [
        p for p in tmp_path.iterdir() if p.name.startswith(".") and not p.name.endswith(".lock")
    ] == []


@pytest.mark.parametrize("fail_stage", ["roles", "board"])
def test_takeover_fsync_failure_skips_rebind_and_cleans_up_temp_files(
    tmp_path: Path,
    fail_stage: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_before = "# Board\n\n## Owner contact\n\n- Role `cos`: `sess-1`\n"
    board_file.write_text(board_before, encoding="utf-8")
    role_directory.set_role("cos", target_id="sess-1", backend="omnigent", path=roles_file)
    roles_before = roles_file.read_text(encoding="utf-8")

    real_fsync = role_directory.os.fsync
    fsync_calls = 0
    fail_on_call = 1 if fail_stage == "roles" else 2

    def failing_fsync(fd: int) -> None:
        nonlocal fsync_calls
        fsync_calls += 1
        if fsync_calls == fail_on_call:
            raise OSError(f"simulated {fail_stage} fsync failure")
        real_fsync(fd)

    rebind_called = False

    def should_not_rebind(*_args: Any) -> tuple[int, dict[str, Any]]:
        nonlocal rebind_called
        rebind_called = True
        return 200, {"ok": True}

    monkeypatch.setattr(role_directory.os, "fsync", failing_fsync)

    with pytest.raises(OSError, match=f"simulated {fail_stage} fsync failure"):
        role_directory.takeover(
            "cos",
            target_id="sess-2",
            backend="omnigent",
            path=roles_file,
            board_path=board_file,
            server="https://omnigent.example",
            rebind_fn=should_not_rebind,
        )

    assert fsync_calls == fail_on_call
    assert rebind_called is False
    assert roles_file.read_text(encoding="utf-8") == roles_before
    assert board_file.read_text(encoding="utf-8") == board_before
    assert [
        p for p in tmp_path.iterdir() if p.name.startswith(".") and not p.name.endswith(".lock")
    ] == []


@pytest.mark.parametrize(
    ("label", "corrupt_roles"),
    [
        (
            "corrupt_sibling_entry",
            {
                "cos": {"backend": "omnigent", "target_id": "sess-1", "previous_id": None},
                "pm": {"backend": "omnigent", "target_id": 42, "previous_id": None},
            },
        ),
        (
            "corrupt_sibling_key",
            {
                "cos": {"backend": "omnigent", "target_id": "sess-1", "previous_id": None},
                "a..b": {"backend": "omnigent", "target_id": "sess-bad", "previous_id": None},
            },
        ),
    ],
)
def test_prepare_role_update_rejects_corrupt_sibling_before_staging_or_rebind(
    tmp_path: Path,
    label: str,
    corrupt_roles: dict[str, Any],
) -> None:
    roles_file = tmp_path / f"{label}.json"
    board_file = tmp_path / f"{label}-board.md"
    roles_before = json.dumps({"schema_version": 1, "roles": corrupt_roles}, indent=2) + "\n"
    board_before = "# Board\n\n## Owner contact\n\n- Role `cos`: `sess-1`\n"
    roles_file.write_text(roles_before, encoding="utf-8")
    board_file.write_text(board_before, encoding="utf-8")

    with pytest.raises(role_directory.RoleDirectoryError):
        role_directory.set_role("cos", target_id="sess-2", backend="omnigent", path=roles_file)
    assert roles_file.read_text(encoding="utf-8") == roles_before

    rebind_called = False

    def should_not_rebind(*_args: Any) -> tuple[int, dict[str, Any]]:
        nonlocal rebind_called
        rebind_called = True
        return 200, {"ok": True}

    with pytest.raises(role_directory.RoleDirectoryError):
        role_directory.takeover(
            "cos",
            target_id="sess-2",
            backend="omnigent",
            path=roles_file,
            board_path=board_file,
            server="https://omnigent.example",
            rebind_fn=should_not_rebind,
        )

    assert rebind_called is False
    assert roles_file.read_text(encoding="utf-8") == roles_before
    assert board_file.read_text(encoding="utf-8") == board_before
    assert [
        p for p in tmp_path.iterdir() if p.name.startswith(".") and not p.name.endswith(".lock")
    ] == []


@pytest.mark.parametrize(
    "bad_entry",
    [
        {"backend": "omnigent", "target_id": 42, "previous_id": None},
        {"backend": "omnigent", "target_id": "bad\nline", "previous_id": "bad\rprev"},
    ],
)
def test_prepare_role_update_allows_repairing_selected_entry_when_sole_corrupt(
    tmp_path: Path,
    bad_entry: dict[str, Any],
) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    payload = {
        "schema_version": 1,
        "roles": {
            "cos": bad_entry,
            "pm": {"backend": "omnigent", "target_id": "pm-1", "previous_id": None},
        },
    }
    roles_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    board_file.write_text("# Board\n", encoding="utf-8")

    # Repair via set_role succeeds and leaves a valid directory for readers.
    updated = role_directory.set_role(
        "cos", target_id="sess-fixed", backend="omnigent", path=roles_file
    )
    assert updated["target_id"] == "sess-fixed"
    assert updated["previous_id"] is None
    assert role_directory.resolve_role("role:cos", path=roles_file)["target_id"] == "sess-fixed"

    # Re-corrupt only cos and verify takeover can also repair it cleanly.
    roles_file.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    res = role_directory.takeover(
        "cos",
        target_id="sess-takeover-fixed",
        backend="omnigent",
        path=roles_file,
        board_path=board_file,
        skip_rebind=True,
    )
    assert res["target_id"] == "sess-takeover-fixed"
    assert res["previous_id"] is None
    assert (
        role_directory.resolve_role("role:cos", path=roles_file)["target_id"]
        == "sess-takeover-fixed"
    )
    assert "`sess-takeover-fixed`" in board_file.read_text(encoding="utf-8")


def test_cli_yaml_only_input_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    roles_yml = tmp_path / "roles.yml"
    board_file = tmp_path / "board.md"
    board_file.write_text("# Board\n", encoding="utf-8")

    # F8: Seed with hand-written block YAML (not created via `set`) and resolve before any write.
    roles_yml.write_text(
        "schema_version: 1\n"
        "roles:\n"
        "  cos:\n"
        "    backend: herdr\n"
        "    target_id: yaml-seed-0\n"
        "    previous_id: null\n",
        encoding="utf-8",
    )
    assert role_directory.main(["resolve", "role:cos", "--file", str(roles_yml)]) == 0
    assert capsys.readouterr().out.strip() == "yaml-seed-0"

    assert (
        role_directory.main(
            [
                "set",
                "cos",
                "--target",
                "yaml-sess-1",
                "--backend",
                "herdr",
                "--file",
                str(roles_yml),
                "--json",
            ]
        )
        == 0
    )
    set_out = json.loads(capsys.readouterr().out)
    assert set_out["target_id"] == "yaml-sess-1"
    assert set_out["previous_id"] == "yaml-seed-0"

    assert role_directory.main(["get", "cos", "--file", str(roles_yml), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["target_id"] == "yaml-sess-1"

    assert role_directory.main(["list", "--file", str(roles_yml), "--json"]) == 0
    assert "cos" in json.loads(capsys.readouterr().out)["roles"]

    assert role_directory.main(["resolve", "role:cos", "--file", str(roles_yml)]) == 0
    assert capsys.readouterr().out.strip() == "yaml-sess-1"

    assert (
        role_directory.main(
            [
                "takeover",
                "cos",
                "--target",
                "yaml-sess-2",
                "--backend",
                "herdr",
                "--file",
                str(roles_yml),
                "--board",
                str(board_file),
                "--json",
            ]
        )
        == 0
    )
    take = json.loads(capsys.readouterr().out)
    assert take["target_id"] == "yaml-sess-2"
    assert take["previous_id"] == "yaml-sess-1"
    assert "`yaml-sess-2`" in board_file.read_text(encoding="utf-8")


# ── P7 F1: Distinguish structured 404 session-not-found from absent route ────


def test_takeover_http_404_structured_session_not_found_fails_and_plain_falls_back(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import http.server
    import threading

    next_response: dict[str, Any] = {
        "status": 404,
        "body": {
            "error": {
                "code": "not_found",
                "message": "Session not found",
            }
        },
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            body_bytes = json.dumps(next_response["body"]).encode("utf-8")
            self.send_response(next_response["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body_bytes)))
            self.end_headers()
            self.wfile.write(body_bytes)

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        roles_file = tmp_path / "roles.json"
        board_file = tmp_path / "board.md"
        board_before = "# Board\n\n## Owner contact\n\n- Role `cos`: `sess-old`\n"
        board_file.write_text(board_before, encoding="utf-8")
        role_directory.set_role("cos", target_id="sess-old", backend="omnigent", path=roles_file)
        roles_before = roles_file.read_text(encoding="utf-8")

        # 1) Structured 404 (session not found) must fail, preserve files, and clean staged temps.
        with pytest.raises(role_directory.RoleDirectoryError, match="HTTP 404"):
            role_directory.takeover(
                "cos",
                target_id="sess-nonexistent",
                backend="omnigent",
                path=roles_file,
                board_path=board_file,
                server=base_url,
            )
        assert roles_file.read_text(encoding="utf-8") == roles_before
        assert board_file.read_text(encoding="utf-8") == board_before
        assert [
            p for p in tmp_path.iterdir() if p.name.startswith(".") and not p.name.endswith(".lock")
        ] == []

        rc_fail = role_directory.main(
            [
                "takeover",
                "cos",
                "--target",
                "sess-nonexistent",
                "--server",
                base_url,
                "--file",
                str(roles_file),
                "--board",
                str(board_file),
            ]
        )
        assert rc_fail == 1
        assert "HTTP 404" in capsys.readouterr().err
        assert roles_file.read_text(encoding="utf-8") == roles_before
        assert board_file.read_text(encoding="utf-8") == board_before

        # 2) Plain FastAPI missing-route 404 falls back cleanly to file-only takeover.
        next_response["body"] = {"detail": "Not Found"}
        res = role_directory.takeover(
            "cos",
            target_id="sess-fallback-ok",
            backend="omnigent",
            path=roles_file,
            board_path=board_file,
            server=base_url,
        )
        assert res["rebind_status"] == "fallback"
        assert role_directory.get_role("cos", path=roles_file)["target_id"] == "sess-fallback-ok"
        assert "`sess-fallback-ok`" in board_file.read_text(encoding="utf-8")
    finally:
        server.shutdown()
        server.server_close()


# ── P7 F2: Non-native role slugs (pm.eu, PM) skip native rebind POST ─────────


@pytest.mark.parametrize("role_name", ["pm.eu", "PM"])
def test_takeover_non_native_role_slug_skips_native_rebind_and_preserves_key(
    tmp_path: Path, role_name: str
) -> None:
    roles_file = tmp_path / "roles.json"
    board_file = tmp_path / "board.md"
    board_file.write_text("# Board\n", encoding="utf-8")

    called = False

    def fail_if_called(*_args: Any) -> tuple[int, dict[str, Any]]:
        nonlocal called
        called = True
        return 400, {"error": {"code": "invalid_alias", "message": "Invalid alias"}}

    res = role_directory.takeover(
        role_name,
        target_id="sess-file-only",
        backend="omnigent",
        path=roles_file,
        board_path=board_file,
        server="https://omnigent.example",
        rebind_fn=fail_if_called,
    )
    assert called is False
    assert res["rebind_status"] == "fallback"
    assert res["role"] == role_name
    assert role_directory.get_role(role_name, path=roles_file)["target_id"] == "sess-file-only"
    assert f"- Role `{role_name}`: `sess-file-only`" in board_file.read_text(encoding="utf-8")
