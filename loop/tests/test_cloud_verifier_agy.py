"""scripts/cloud_verifier.py verify --harness agy: the agy verifier (the Antigravity CLI) runs in the worker's cloud VM when the
environment opts in to agy proxy auth (the VM holds a placeholder login and the cloud proxy adds the real token, #4655)
or already holds a login file, says so in one line and exits 5 (use a host) when it has neither, and is left to the
worker's own host outside the cloud (#2694)."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

import pytest
from test_cloud_verifier import checkout, cv, git  # noqa: F401 - `checkout` is a fixture

OPT_IN = {"name": "env", "agy_proxy_auth": True}


def opt_in(work: Path, definition: dict = OPT_IN) -> None:
    """Commit the environment definition to the worker's checkout, as a project that opts in does."""
    (work / ".claude").mkdir(exist_ok=True)
    (work / cv.DEFINITION).write_text(json.dumps(definition))
    git(work, "add", cv.DEFINITION)
    git(work, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "opt in")


def verify_agy(brief, capsys, monkeypatch, env: dict[str, str], ran: list) -> tuple[int, str]:
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    def relay(cmd, text, keep=None):
        ran.append(cmd)
        keep.write_text("# Report\nSATISFIED: yes\n")
        return 0

    monkeypatch.setattr(cv, "relay_exec", relay)
    monkeypatch.setattr(cv, "ensure_agy", lambda root=None: None, raising=False)
    code = command(
        ["verify", "--model", "m-test", "--pr", "7", "--brief", str(brief), "--harness", "agy"]
    )
    return code, capsys.readouterr().err


def command(argv: list[str]) -> int:
    """`cv.command`'s exit code, an argparse refusal (SystemExit) included, so a missing choice fails an assertion."""
    try:
        return cv.command(argv)
    except SystemExit as stop:
        return int(stop.code or 0)


@pytest.mark.parametrize(
    ("env", "proxy", "code", "runs", "line"),
    [
        # cloud with proxy auth: the pass runs here, on the worker's checkout
        ({"CLAUDE_CODE_REMOTE": "true"}, True, 0, 1, False),
        # cloud with neither proxy auth nor a login: one line, exit 5, nothing ran
        ({"CLAUDE_CODE_REMOTE": "true"}, False, 5, 0, True),
        # a definition that says false opts in to nothing
        ({"CLAUDE_CODE_REMOTE": "true"}, "false", 5, 0, True),
        # a host worker: the host route's, with no line from here, whatever the definition says
        ({}, True, 5, 0, False),
    ],
    ids=[
        "cloud with proxy auth",
        "cloud without proxy auth or a login",
        "opted out",
        "host worker",
    ],
)
def test_agy_route_choice(
    checkout,  # noqa: F811
    capsys,
    monkeypatch,
    tmp_path,
    env,
    proxy,
    code,
    runs,
    line,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "no-home"))  # no ~/.gemini login on the machine
    if proxy:
        opt_in(checkout[0], OPT_IN if proxy is True else {"agy_proxy_auth": False})
    ran: list = []
    got, err = verify_agy(checkout[2], capsys, monkeypatch, env, ran)
    assert (got, len(ran)) == (code, runs)
    lines = [x for x in err.splitlines() if "agy login" in x]
    assert len(lines) == int(line)
    if line:
        assert "host verifier" in lines[0] and "agy_proxy_auth" in lines[0]
    if runs:
        assert ran[0][:2] == ["agy", "-p"] and "--dangerously-skip-permissions" in ran[0]
        assert len(checkout[3]) == 1  # the report was posted


@pytest.mark.parametrize(
    ("definition", "where"),
    [
        (OPT_IN, "same machine"),
        ({"agy_proxy_auth": "true"}, "host"),  # only a JSON true opts in
        ("not json", "host"),
        (None, "host"),
    ],
)
def test_agy_route_reads_the_opt_in_from_the_definition(tmp_path, definition, where) -> None:
    root = tmp_path / "repo"
    (root / ".claude").mkdir(parents=True)
    if definition is not None:
        text = definition if isinstance(definition, str) else json.dumps(definition)
        (root / cv.DEFINITION).write_text(text)
    env = {"CLAUDE_CODE_REMOTE": "true", "HOME": str(tmp_path / "no-home")}
    assert cv.agy_route(env, root)[0] == where


def test_agy_login_file_counts_as_a_login(checkout, capsys, monkeypatch, tmp_path) -> None:  # noqa: F811
    home = tmp_path / "home"
    (home / ".gemini/antigravity-cli").mkdir(parents=True)
    (home / ".gemini/antigravity-cli/antigravity-oauth-token").write_text("{}")
    monkeypatch.setenv("HOME", str(home))
    ran: list = []
    got, _ = verify_agy(checkout[2], capsys, monkeypatch, {"CLAUDE_CODE_REMOTE": "true"}, ran)
    assert got == 0 and len(ran) == 1  # a login already in the VM counts, as before


def test_agy_run_passes_model_effort_and_a_print_timeout(
    checkout,  # noqa: F811
    capsys,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "no-home"))
    ran: list = []
    argv = ["--model", "gemini-4-hydrogen-medium", "--effort", "high"]
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    opt_in(checkout[0])
    monkeypatch.setattr(cv, "ensure_agy", lambda root=None: None)
    monkeypatch.setattr(
        cv,
        "relay_exec",
        lambda cmd, text, keep=None: (ran.append(cmd), keep.write_text("SATISFIED: yes\n"), 0)[2],
    )
    assert (
        command(
            [
                "verify",
                "--model",
                "m-test",
                "--pr",
                "7",
                "--brief",
                str(checkout[2]),
                "--harness",
                "agy",
                *argv,
            ]
        )
        == 0
    )
    cmd = ran[0]
    assert cmd[cmd.index("--model") + 1] == "gemini-4-hydrogen-medium"
    assert cmd[cmd.index("--effort") + 1] == "high"
    assert cmd[cmd.index("--print-timeout") + 1] == cv.AGY_PRINT_TIMEOUT


def run_agy(checkout, monkeypatch, tmp_path) -> tuple[list, str]:  # noqa: F811
    """The argv and stdin text of the one `agy` run an agy `verify` makes (#3052)."""
    monkeypatch.setenv("HOME", str(tmp_path / "no-home"))
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    opt_in(checkout[0])
    monkeypatch.setattr(cv, "ensure_agy", lambda root=None: None)
    seen: list = []

    def relay(cmd, text, keep=None):
        seen.append((cmd, text))
        keep.write_text("SATISFIED: yes\n")
        return 0

    monkeypatch.setattr(cv, "relay_exec", relay)
    assert (
        command(
            [
                "verify",
                "--model",
                "m-test",
                "--pr",
                "7",
                "--brief",
                str(checkout[2]),
                "--harness",
                "agy",
            ]
        )
        == 0
    )
    return seen[0]


def test_agy_gets_the_brief_text_as_its_prompt_argument(checkout, monkeypatch, tmp_path) -> None:  # noqa: F811
    cmd, stdin_text = run_agy(checkout, monkeypatch, tmp_path)
    assert cmd[:2] == ["agy", "-p"]
    # `agy -p` ignores stdin, so the argument is the whole brief
    assert cmd[2] == stdin_text
    assert "Follow the brief on stdin" not in cmd[2]
    assert cmd[2].startswith("AGENT_SIGNATURE=")


def test_agy_argv_keeps_its_flags_after_the_prompt(checkout, monkeypatch, tmp_path) -> None:  # noqa: F811
    cmd, _ = run_agy(checkout, monkeypatch, tmp_path)
    assert cmd[3:] == [
        "--dangerously-skip-permissions",
        "--print-timeout",
        cv.AGY_PRINT_TIMEOUT,
        "--output-format",
        "json",
        "--model",
        "m-test",
    ]


TOKEN, SCOPE = cv.AGY_FILES


@pytest.fixture
def home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(cv, "REDACT", cv.Redactor())
    monkeypatch.setattr(cv.shutil, "which", lambda name: "/bin/agy")
    return home


def repo(tmp_path: Path, definition: dict | None) -> Path:
    root = tmp_path / "repo"
    (root / ".claude").mkdir(parents=True)
    if definition is not None:
        (root / cv.DEFINITION).write_text(json.dumps(definition))
    return root


def test_proxy_auth_writes_a_placeholder_login_with_no_refresh_token_and_a_far_expiry(
    home, tmp_path
) -> None:
    # a real login left in the VM is replaced: with proxy auth the VM holds no Google token
    (home / TOKEN).parent.mkdir(parents=True)
    (home / TOKEN).write_text(
        '{"token": {"access_token": "ya29.real", "refresh_token": "1//real"}}'
    )
    cv.ensure_agy(repo(tmp_path, OPT_IN))
    path = home / TOKEN
    login = json.loads(path.read_text())
    assert login == cv.AGY_PLACEHOLDER
    # the shape a live probe with agy 1.6.0 got a model reply with
    assert set(login) == {"auth_method", "id_token_email", "token"}
    token = login["token"]
    assert set(token) == {"access_token", "token_type", "expiry"}
    # a placeholder refresh token makes agy refresh first and fail
    assert "refresh_token" not in path.read_text()
    assert not token["access_token"].startswith("ya29.")
    # far enough out that agy never refreshes it: decades, not the hour a real token lives
    assert datetime.fromisoformat(token["expiry"]).timestamp() > time.time() + 50 * 365 * 86400
    assert (home / SCOPE).read_text() == "00000000000000000"  # no newline
    for name in (TOKEN, SCOPE):
        assert (home / name).stat().st_mode & 0o777 == 0o600
        assert not (home / name).is_relative_to(Path.cwd())
    # agy's own directories are 0700, and so is one made here; `.gemini` was already there, made by the test
    for d in (".gemini/antigravity-cli", ".config", ".config/antigravity"):
        assert (home / d).stat().st_mode & 0o777 == 0o700
    assert cv.REDACT.secrets == set()  # the placeholder is no secret: a report may name it


def test_proxy_auth_reads_no_agy_variable(home, tmp_path, monkeypatch) -> None:
    """A variable an environment still holds from the old route is neither read nor written to disk."""

    class Watch(dict):
        def get(self, key, default=None):
            assert not key.startswith("AGY_"), key
            return super().get(key, default)

        def __getitem__(self, key):
            assert not key.startswith("AGY_"), key
            return super().__getitem__(key)

    env = Watch(HOME=str(home), PATH="/usr/bin", AGY_OAUTH_JSON="e30=")
    monkeypatch.setattr(cv.os, "environ", env)
    cv.ensure_agy(repo(tmp_path, OPT_IN))
    assert "e30=" not in (home / TOKEN).read_text()


def test_without_proxy_auth_or_a_login_the_vm_is_refused_naming_the_opt_in(home, tmp_path) -> None:
    with pytest.raises(cv.Refused, match="agy_proxy_auth"):
        cv.ensure_agy(repo(tmp_path, {"name": "env"}))
    assert not (home / TOKEN).exists()


def test_a_login_already_in_the_vm_is_kept_and_redacted_without_proxy_auth(
    home, tmp_path, monkeypatch
) -> None:
    (home / TOKEN).parent.mkdir(parents=True)
    (home / TOKEN).write_text('{"access_token": "ya29.secret-access-token"}')
    cv.ensure_agy(repo(tmp_path, None))
    assert json.loads((home / TOKEN).read_text()) == {"access_token": "ya29.secret-access-token"}
    sent: list[str] = []

    def run(*cmd, **kw):
        sent.append(kw["input"])
        return type("R", (), {"stdout": "u\n1"})()

    monkeypatch.setattr(cv, "run", run)
    cv.post(7, "report ya29.secret-access-token end")
    assert sent == ["report [secret] end"]


def test_agy_reads_its_login_file_and_never_the_keyring(monkeypatch) -> None:
    seen: list[dict] = []

    class Stop(Exception):
        pass

    def popen(cmd, **kw):
        seen.append(kw["env"])
        raise Stop

    monkeypatch.setattr(cv.subprocess, "Popen", popen)
    with pytest.raises(Stop):
        cv.relay_exec(["agy", "-p", "x"], "brief")
    assert seen[0]["AGY_CLI_FORCE_FILE_TOKEN_STORAGE"] == "1"


@pytest.mark.parametrize(
    ("content", "secret"),
    [
        ('{"session": {"key": "secret-under-another-key"}}', "secret-under-another-key"),
        ('"bare-json-string-secret"', "bare-json-string-secret"),
        ("plain-text-secret-file", "plain-text-secret-file"),
    ],
)
def test_a_secret_under_any_key_or_shape_is_redacted(content, secret) -> None:
    redact = cv.Redactor()
    redact.agy(content)
    assert redact(f"leak {secret} end") == "leak [secret] end"
    assert redact("see https://github.com/x/y end") == "see https://github.com/x/y end"


def test_a_report_with_links_and_dates_survives_post_with_both_logins_loaded(
    monkeypatch, tmp_path
) -> None:
    agy = json.dumps(
        {
            "access_token": "ya29.secret-access-token",
            "refresh_token": "1//secret-refresh-token",
            "scope": "https://www.googleapis.com/auth/cloud-platform https://www.googleapis.com/auth/userinfo.email",
            "token_type": "Bearer",
            "expiry_date": 1788000000000,
        }
    )
    codex = {
        "tokens": {"access_token": "codex-secret-access", "refresh_token": "codex-secret-refresh"},
        "last_refresh": "2026-11-26T15:00:00.000000Z",
    }
    redact = cv.Redactor()
    redact.agy(agy)
    redact.login(codex)
    monkeypatch.setattr(cv, "REDACT", redact)
    sent: list[str] = []

    def run(*cmd, **kw):
        sent.append(kw["input"])
        return type("R", (), {"stdout": "u\n1"})()

    monkeypatch.setattr(cv, "run", run)
    report = (
        "see https://github.com/x and https://www.googleapis.com/auth/cloud-platform, "
        "refreshed 2026-11-26T15:00:00.000000Z, Bearer, 1788000000000\n"
    )
    cv.post(7, report)
    cv.post(7, report + "leak ya29.secret-access-token codex-secret-refresh")
    assert sent == [report, report + "leak [secret] [secret]"]


def test_the_post_time_edit_does_not_undo_the_redaction(monkeypatch) -> None:
    redact = cv.Redactor()
    redact.agy('{"access_token": "ya29.secret-access-token"}')
    monkeypatch.setattr(cv, "REDACT", redact)
    sent: list[tuple] = []

    def run(*cmd, **kw):
        sent.append((cmd, kw["input"]))
        return type("R", (), {"stdout": "https://example.com/c/1\n12345"})()

    monkeypatch.setattr(cv, "run", run)
    cv.publish(
        7,
        "report ya29.secret-access-token end",
        {"start": 1, "setup": 2, "review": 3, "post": None},
    )
    assert len(sent) == 2 and "PATCH" in sent[1][0]
    assert all("ya29.secret-access-token" not in text for _, text in sent)


def test_cloud_worker_md_describes_the_proxy_route_and_not_the_old_variable() -> None:
    text = (Path(cv.__file__).resolve().parents[1] / "references/cloud-worker.md").read_text()
    assert "agy_proxy_auth" in text and "agy_cloud_token.py" in text
    assert "AGY_OAUTH" + "_JSON" not in text  # the spec's Before merge check
