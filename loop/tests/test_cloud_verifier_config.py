"""scripts/cloud_verifier.py and the loop config (#4037): a pass in a cloud VM takes its model from the loop config
(`loop_config.py`), passes none where none resolves (#5258), and fails closed (exit 2) when the config does not
validate. `gh` and `codex` are the checkout fixture's
stand-ins, as in test_cloud_verifier.py."""

from __future__ import annotations

import inspect
import json
import os
from pathlib import Path

import pytest
from test_cloud_verifier import checkout, cv  # noqa: F401 - `checkout` is a fixture

RATING = cv.pr_risk  # before the fixture below stubs it
REPORT = "# Report\n\nHead: x\nVERDICT: 0 blocker\nSATISFIED: yes\nRisk: low\n"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of the VM's own, with no loop.yml until a test writes one."""
    home = tmp_path / "vm-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(cv, "can_write", lambda login: login == "writer")
    monkeypatch.setattr(cv, "pass_logins", lambda pr: {"author", "runner"})
    monkeypatch.setattr(cv, "pr_risk", lambda pr: None)
    return home


def setup(home: Path, text: str) -> None:
    (home / ".agents").mkdir(exist_ok=True)
    (home / ".agents" / "loop.yml").write_text(text)


def verify(brief: Path, *flags: str) -> int:
    return cv.command(["verify", "--pr", "7", "--brief", str(brief), *flags])


def test_a_pass_with_no_home_loop_yml_passes_no_model_and_says_so(checkout, capsys) -> None:  # noqa: F811
    _, _, brief, posted, seen = checkout
    seen["report"] = REPORT
    assert verify(brief) == 0
    assert "-m" not in seen["cmd"] and len(posted) == 1
    assert "model: the harness default" in capsys.readouterr().err


def test_the_report_names_the_model_codex_says_ran(checkout, monkeypatch) -> None:  # noqa: F811
    _, _, brief, posted, seen = checkout
    seen["report"] = "Verifier: codex/?/?, pass 1\n\n" + REPORT
    seen["do"] = lambda: cv.RAN.__setitem__(0, "gpt-6.1-sol")
    assert verify(brief) == 0
    assert "Verifier: codex/sol-6.1/?, pass 1" in posted[0]


@pytest.mark.parametrize(
    ("body", "named"),
    [
        ("Verifier: cc/?/?, pass 2\nbody", "Verifier: cc/opus-9.1/?, pass 2\nbody"),
        ("# Report", "# Report\n\nModel: claude-opus-9-1 (the harness default)\n"),
    ],
)
def test_the_model_that_ran_is_named_in_the_report(body: str, named: str) -> None:
    assert cv.named_model(body, "claude-opus-9-1", None, "claude") == named


def test_a_claude_json_result_names_the_model_that_wrote_the_answer() -> None:
    raw = json.dumps(
        {"modelUsage": {"m-side": {"outputTokens": 3}, "m-main": {"outputTokens": 90}}}
    )
    assert cv.json_model(raw) == "m-main"
    assert cv.json_model('{"model": "m"}') == "m" and cv.json_model("plain text") == ""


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


def test_a_flag_supplies_the_model_when_the_config_names_none(checkout) -> None:  # noqa: F811
    _, _, brief, _, seen = checkout
    seen["report"] = REPORT
    assert verify(brief, "--model", "m-flag") == 0
    assert seen["cmd"][seen["cmd"].index("-m") + 1] == "m-flag"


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


def test_store_removes_the_retired_loop_yml_copy_from_the_environment(monkeypatch) -> None:
    retired = cv.environments_client().RETIRED_VARIABLE
    calls: list[tuple] = []
    current = {"name": "env", "config": {"environment": {"OTHER": "kept", retired: "old"}}}
    monkeypatch.setattr(
        cv, "post_json", lambda url, body, headers: calls.append((url, body)) or current
    )
    monkeypatch.setattr(
        cv,
        "environments_client",
        lambda: type(
            "C", (), {"base": staticmethod(lambda: "https://x"), "RETIRED_VARIABLE": retired}
        ),
    )
    auth = {"tokens": {"access_token": "a.eyJleHAiOjk5OTk5OTk5OTl9.s"}}
    monkeypatch.setattr(cv, "reader_copy", lambda auth: auth)
    monkeypatch.setattr(cv, "days_left", lambda auth: 9.0)
    cv.store("env_1", auth, {})
    assert set(calls[-1][1]["config"]["environment"]) == {"OTHER", cv.VAR}


def test_the_config_is_read_through_loop_config_with_no_silent_fallback() -> None:
    source = inspect.getsource(cv.configured)
    assert "except (Exception, SystemExit)" not in source and "omnigent_agent" not in source
    assert "agents.yml" not in inspect.getsource(cv)


def test_a_prs_risk_is_the_one_rating_every_start_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """The rating is orchestrating-agents' choice.py's to ask for, with no second reader of it here (#5011)."""
    choice = cv.agents_module("choice")
    asked = []

    def rated(role: str, _brief: str, workspace: str, local: bool, pr: int | None) -> dict:
        asked.append((role, workspace, local, pr))
        return {"risk": "high"}

    monkeypatch.setattr(choice, "job_attributes", rated)
    monkeypatch.setattr(cv, "agents_module", {"choice": choice}.__getitem__)
    assert RATING(7) == "high"
    assert asked == [("verifier", os.getcwd(), True, 7)]
