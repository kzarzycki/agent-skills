"""#4038 acceptance: `cloud_verifier.py verify --harness agy` runs `agy -p` on the model the loop config resolves for
agy (its own entry, else its `fallback` entry on agy, never another harness's model), and `--harness gemini` is
refused as an invalid choice: there is no Gemini CLI harness, `gemini` names a model family only."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_cloud_verifier import checkout, cv  # noqa: F401 - `checkout` is a fixture

REPORT = "# Report\n\nHead: x\nVERDICT: 0 blocker\nSATISFIED: yes\nRisk: low\n"
CONFIG = (
    "agents:\n  verifier:\n    harness: codex\n    model: m-codex\n    effort: high\n"
    "    fallback:\n      - {harness: agy, model: m-agy, effort: low}\n      - {harness: claude, model: m-claude}\n"
)


@pytest.fixture
def vm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, list[list[str]]]:
    """A cloud VM holding an agy login, whose `agy` run is recorded instead of made."""
    home = tmp_path / "vm-home"
    (home / ".agents").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CLAUDE_CODE_REMOTE", "true")
    login = home / cv.AGY_FILES[0]  # a login file already in the VM
    login.parent.mkdir(parents=True)
    login.write_text("{}")
    monkeypatch.delenv(cv.SNAPSHOT_VAR, raising=False)
    monkeypatch.setattr(cv, "pr_risk", lambda pr: None)
    monkeypatch.setattr(cv, "ensure_agy", lambda: None)
    ran: list[list[str]] = []

    def relay(cmd, text, keep=None):
        ran.append(cmd)
        keep.write_text(REPORT)
        return 0

    monkeypatch.setattr(cv, "relay_exec", relay)
    return home, ran


def command(argv: list[str]) -> int:
    try:
        return cv.command(argv)
    except SystemExit as stop:
        return int(stop.code or 0)


def test_verify_harness_agy_runs_agy_p_on_the_model_its_own_fallback_entry_names(
    checkout,  # noqa: F811
    vm,
) -> None:
    home, ran = vm
    (home / ".agents" / "loop.yml").write_text(CONFIG)
    assert command(["verify", "--pr", "7", "--brief", str(checkout[2]), "--harness", "agy"]) == 0
    assert len(ran) == 1
    cmd = ran[0]
    assert cmd[:2] == ["agy", "-p"]
    assert cmd[cmd.index("--model") + 1] == "m-agy"
    assert cmd[cmd.index("--effort") + 1] == "low"
    # the Codex entry's model and effort never reach agy
    assert "m-codex" not in cmd and "high" not in cmd and "m-claude" not in cmd
    # the brief is signed as agy's, the harness that ran
    assert cmd[2].startswith("AGENT_SIGNATURE=agy/m-agy/low")


def test_a_flag_model_beats_the_config_on_agy(checkout, vm) -> None:  # noqa: F811
    home, ran = vm
    (home / ".agents" / "loop.yml").write_text(CONFIG)
    argv = ["verify", "--pr", "7", "--brief", str(checkout[2]), "--harness", "agy"]
    assert command([*argv, "--model", "m-flag"]) == 0
    assert ran[0][ran[0].index("--model") + 1] == "m-flag"


def test_harness_gemini_is_an_invalid_choice(checkout, vm, capsys) -> None:  # noqa: F811
    _, ran = vm
    code = command(["verify", "--pr", "7", "--brief", str(checkout[2]), "--harness", "gemini"])
    assert code == 2 and ran == []
    err = capsys.readouterr().err
    assert "invalid choice: 'gemini'" in err
    assert "'agy'" in err


def test_the_helpers_are_agy_named() -> None:
    assert callable(cv.agy_route) and callable(cv.ensure_agy)
    for old in ("gemini_route", "ensure_gemini", "GEMINI_VAR", "HARNESS"):
        assert not hasattr(cv, old), old
