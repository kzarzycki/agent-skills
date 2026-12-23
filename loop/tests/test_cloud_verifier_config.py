"""scripts/cloud_verifier.py and the loop config (#4037): a pass in a cloud VM takes its model from the loop config
(`loop_config.py`, the setup's file `seed` put in the VM), fails closed (exit 2) when none resolves or the config does
not validate, and never falls back to the CLI's own default model. `gh` and `codex` are the checkout fixture's
stand-ins, as in test_cloud_verifier.py."""

from __future__ import annotations

import base64
import inspect
from pathlib import Path

import pytest
from test_cloud_verifier import checkout, cv  # noqa: F401 - `checkout` is a fixture

REPORT = "# Report\n\nHead: x\nVERDICT: 0 blocker\nSATISFIED: yes\nRisk: low\n"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of the VM's own, with no loop.yml until a test writes one, and nothing seeded."""
    home = tmp_path / "vm-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv(cv.SNAPSHOT_VAR, raising=False)
    monkeypatch.setattr(cv, "can_write", lambda login: login == "writer")
    monkeypatch.setattr(cv, "pass_logins", lambda pr: {"author", "runner"})
    monkeypatch.setattr(cv, "pr_risk", lambda pr: None)
    return home


def setup(home: Path, text: str) -> None:
    (home / ".agents").mkdir(exist_ok=True)
    (home / ".agents" / "loop.yml").write_text(text)


def verify(brief: Path, *flags: str) -> int:
    return cv.command(["verify", "--pr", "7", "--brief", str(brief), *flags])


def test_a_pass_with_no_model_resolved_fails_closed_before_codex_runs(checkout, capsys) -> None:  # noqa: F811
    _, _, brief, posted, seen = checkout
    assert verify(brief) == 2
    assert "cmd" not in seen and posted == []  # no CLI run on its own default, no comment
    err = capsys.readouterr().err
    assert (
        "no model resolves for codex" in err and "agents.verifier.model" in err and "--model" in err
    )


@pytest.mark.parametrize(
    "text",
    ["agents:\n  verifier: {harness: gemini}\n", "agents:\n  model: [unclosed\n", "spec: {a: b}\n"],
)
def test_a_malformed_config_fails_closed_naming_the_problem(
    checkout,  # noqa: F811
    home,
    capsys,
    text: str,
) -> None:
    _, _, brief, _, seen = checkout
    setup(home, text)
    assert verify(brief) == 2
    # a flag alone still reads the config, for the effort
    assert verify(brief, "--model", "m-flag") == 2
    # and flags that name everything still have the config read: a malformed one is never passed over
    assert verify(brief, "--model", "m-flag", "--effort", "low") == 2
    assert verify(brief, "--model", "m-flag", "--harness", "claude") == 2
    assert "cmd" not in seen
    assert "loop config:" in capsys.readouterr().err


def test_the_snapshot_seed_stored_is_written_to_the_vms_loop_yml_and_supplies_the_model(
    checkout,  # noqa: F811
    home,
    monkeypatch,
) -> None:
    _, _, brief, _, seen = checkout
    seen["report"] = REPORT
    snapshot = (
        "# loop_config.py export of a setup\nagents:\n  verifier: {model: m-snap, effort: low}\n"
    )
    monkeypatch.setenv(cv.SNAPSHOT_VAR, base64.b64encode(snapshot.encode()).decode())
    assert verify(brief) == 0
    assert (home / ".agents" / "loop.yml").read_text() == snapshot
    assert seen["cmd"][-5:] == ["-m", "m-snap", "-c", "model_reasoning_effort=low", "-"]


def test_a_flag_supplies_the_model_when_the_config_names_none(checkout) -> None:  # noqa: F811
    _, _, brief, _, seen = checkout
    seen["report"] = REPORT
    assert verify(brief, "--model", "m-flag") == 0
    assert seen["cmd"][seen["cmd"].index("-m") + 1] == "m-flag"


def test_a_machines_own_loop_yml_is_never_overwritten_by_the_snapshot(
    checkout,  # noqa: F811
    home,
    monkeypatch,
) -> None:
    _, _, brief, _, seen = checkout
    seen["report"] = REPORT
    setup(home, "agents:\n  verifier: {model: m-own}\n")
    monkeypatch.setenv(
        cv.SNAPSHOT_VAR,
        base64.b64encode(b"# loop_config.py export\nagents: {model: m-snap}\n").decode(),
    )
    assert verify(brief) == 0
    assert seen["cmd"][seen["cmd"].index("-m") + 1] == "m-own"
    assert "m-own" in (home / ".agents" / "loop.yml").read_text()


def test_the_pass_takes_the_fallback_entry_on_its_own_harness_and_by_risk_by_the_prs_rating(
    checkout,  # noqa: F811
    home,
    monkeypatch,
) -> None:
    _, _, brief, _, seen = checkout
    seen["report"] = REPORT
    setup(
        home,
        "agents:\n  verifier:\n    harness: claude\n    model: m-claude\n    effort: high\n"
        "    by_risk: {low: {model: m-claude-low}}\n    fallback: [{harness: codex, model: m-codex, effort: high}]\n",
    )
    assert verify(brief) == 0  # a codex pass: the fallback entry on codex, with its own effort
    assert seen["cmd"][-5:] == ["-m", "m-codex", "-c", "model_reasoning_effort=high", "-"]
    args = cv.argparse.Namespace(command="verify", harness="claude", model=None, effort=None, pr=7)
    monkeypatch.setattr(cv, "pr_risk", lambda pr: "low")
    cv.configured(args)
    assert (args.model, args.effort) == (
        "m-claude-low",
        None,
    )  # the claude CLI takes no effort flag


def test_seed_puts_the_setups_secret_free_export_in_the_environment(
    home, monkeypatch, tmp_path
) -> None:
    token = "ghp_" + "z" * 36
    setup(home, f"agents:\n  verifier: {{model: m-v, session: {token}}}\n")
    (home / ".agents" / "loop.local.yml").write_text(
        "agents:\n  model: m-this-machine\nhost: {name: this-host}\n"
    )
    monkeypatch.chdir(tmp_path)
    text = cv.snapshot_text()
    assert text.startswith(cv.loop_config().SNAPSHOT_HEAD) and "m-v" in text
    for absent in (token, "this-host", "m-this-machine"):
        assert absent not in text
    calls: list[tuple] = []
    current = {"name": "env", "config": {"environment": {"OTHER": "kept"}}}
    monkeypatch.setattr(
        cv, "post_json", lambda url, body, headers: calls.append((url, body)) or current
    )
    monkeypatch.setattr(
        cv,
        "environments_client",
        lambda: type("C", (), {"base": staticmethod(lambda: "https://x")}),
    )
    auth = {"tokens": {"access_token": "a.eyJleHAiOjk5OTk5OTk5OTl9.s"}}
    monkeypatch.setattr(cv, "reader_copy", lambda auth: auth)
    monkeypatch.setattr(cv, "days_left", lambda auth: 9.0)
    cv.store("env_1", auth, {}, base64.b64encode(text.encode()).decode())
    sent = calls[-1][1]["config"]["environment"]
    assert sent["OTHER"] == "kept" and base64.b64decode(sent[cv.SNAPSHOT_VAR]).decode() == text
    assert cv.SNAPSHOT_VAR == cv.loop_config().SNAPSHOT_VAR  # the one name both ends use


def test_seed_refuses_a_malformed_setup_before_storing_anything(
    home, monkeypatch, tmp_path
) -> None:
    setup(home, "agents:\n  model: [m]\n")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(cv.Refused, match="agents.model: must be a non-empty string"):
        cv.snapshot_text()


def test_the_config_is_read_through_loop_config_with_no_silent_fallback() -> None:
    source = inspect.getsource(cv.configured)
    assert "except (Exception, SystemExit)" not in source and "omnigent_agent" not in source
    assert "agents.yml" not in inspect.getsource(cv)
