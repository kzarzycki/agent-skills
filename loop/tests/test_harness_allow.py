"""#5009 acceptance: cloud_verifier.py refuses a harness `harnesses:` leaves out before it launches anything."""

# ruff: noqa: F811  (a fixture imported by name is redefined as a test parameter)

from __future__ import annotations

from pathlib import Path

import pytest
from test_cloud_verifier import checkout, cv  # noqa: F401 - `checkout` is a fixture

READS_HARNESSES = True  # no list but the ones a test writes (conftest.py)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "vm-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for var in (cv.SNAPSHOT_VAR, "CLAUDECODE", "CODEX_THREAD_ID", "ANTIGRAVITY_AGENT"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(cv, "can_write", lambda login: login == "writer")
    monkeypatch.setattr(cv, "pass_logins", lambda pr: {"author", "runner"})
    monkeypatch.setattr(cv, "pr_risk", lambda pr: None)
    return home


def listed(home: Path, text: str) -> None:
    (home / ".agents").mkdir(exist_ok=True)
    (home / ".agents" / "loop.local.yml").write_text(text)


def verify(brief: Path, harness: str) -> int:
    return cv.command(
        ["verify", "--pr", "7", "--brief", str(brief), "--harness", harness, "--model", "m"]
    )


@pytest.fixture
def launched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each harness CLI the pass went to install or log in, which comes before it runs one."""
    seen: list[str] = []
    monkeypatch.setattr(cv, "ensure_codex", lambda: seen.append("codex"))
    monkeypatch.setattr(cv, "ensure_agy", lambda *a: seen.append("agy"))
    monkeypatch.setattr(cv, "agy_route", lambda *a: seen.append("agy") or ("same machine", ""))
    monkeypatch.setattr(cv, "relay_exec", lambda cmd, *a, **k: seen.append(cmd[0]) or 0)
    monkeypatch.setattr(cv, "Rpc", lambda *a: seen.append("thread"))
    monkeypatch.setattr(cv, "host_token", lambda: seen.append("thread") or "t")
    return seen


@pytest.mark.parametrize("harness", ["codex", "claude", "agy"])
def test_a_harness_outside_the_list_is_refused_before_anything_launches(
    checkout,
    home,
    launched,
    capsys,
    harness: str,
) -> None:
    _, _, brief, posted, _ = checkout
    others = [h for h in ("codex", "claude", "agy") if h != harness]
    listed(home, f"harnesses: [{', '.join(others)}]\n")
    assert verify(brief, harness) == 2
    err = capsys.readouterr().err
    assert f"harness {harness} is not allowed" in err and "loop.local.yml" in err
    assert launched == [] and posted == []


def test_with_no_list_a_cloud_claude_session_is_refused_codex(
    checkout,
    launched,
    monkeypatch,
    capsys,
) -> None:
    _, _, brief, _, _ = checkout
    monkeypatch.setenv("CLAUDECODE", "1")
    assert verify(brief, "codex") == 2
    assert "only the invoking harness (claude) is" in capsys.readouterr().err
    assert launched == []


@pytest.mark.parametrize(
    "argv",
    [
        ["thread", "--pr", "7", "--brief", "BRIEF", "--env", "e"],
        ["thread-exec", "--thread", "t", "--env", "e", "--", "true"],
    ],
)
def test_a_codex_thread_is_refused_where_codex_is_not_listed(
    checkout,
    home,
    launched,
    capsys,
    argv: list[str],
) -> None:
    _, _, brief, _, _ = checkout
    listed(home, "harnesses: [claude]\n")
    assert cv.command([str(brief) if a == "BRIEF" else a for a in argv]) == 2
    assert "harness codex is not allowed" in capsys.readouterr().err
    assert launched == []


def test_the_list_seed_put_in_the_vm_is_applied_there(
    checkout,
    launched,
    monkeypatch,
    capsys,
) -> None:
    _, _, brief, _, _ = checkout
    monkeypatch.setenv("CLAUDECODE", "1")
    snapshot = "# loop_config.py export of a setup\nharnesses: [agy]\n"
    monkeypatch.setenv(cv.SNAPSHOT_VAR, cv.base64.b64encode(snapshot.encode()).decode())
    assert verify(brief, "claude") == 2
    assert "lists agy" in capsys.readouterr().err
    assert launched == []


def test_a_listed_harness_runs(
    checkout,
    home,
    launched,
) -> None:
    _, _, brief, _, seen = checkout
    seen["report"] = "# Report\n\nSATISFIED: yes\n"
    listed(home, "harnesses: [codex]\n")
    verify(brief, "codex")
    assert "codex" in launched and "cmd" in seen


def test_only_the_vms_pass_writes_the_exported_setup(
    checkout,
    home,
    monkeypatch,
) -> None:
    _, _, brief, _, _ = checkout
    monkeypatch.setenv("CODEX_THREAD_ID", "t")
    monkeypatch.setattr(cv, "thread_verify", lambda *a: 0)  # `thread` is the host's route
    snapshot = "# loop_config.py export of a setup\nharnesses: [codex]\n"
    monkeypatch.setenv(cv.SNAPSHOT_VAR, cv.base64.b64encode(snapshot.encode()).decode())
    argv = ["thread", "--pr", "7", "--brief", str(brief), "--env", "e", "--model", "m"]
    assert cv.command([*argv, "--effort", "low"]) == 0
    assert not (home / ".agents" / "loop.yml").exists()
