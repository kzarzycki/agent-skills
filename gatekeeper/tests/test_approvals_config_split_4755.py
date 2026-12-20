"""#4755: .gatekeeper.yml's sections are named by concern (`checks.full`, `checks.changed`, `checks.not_ready_exit`,
`land.require_trail`, `land.remote`, `spec.required`, `bot_lanes`, `branches`, ...), and each old key is refused with
one line naming its replacement, a `branches:` entry's too; the loop's workflow keys are refused naming their place in
.agents/loop.yml, and the loop's idle limit reaches `check stalled` as a flag, never by reading .agents/loop.yml."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from approvals_harness import approvals, lands, verdict_on  # noqa: F401  (fixtures)
from test_approvals_github_queue import queue  # noqa: F401  (fixture)
from test_approvals_mergify_handover import risky
from test_approvals_stalled import direct, idle_for  # noqa: F401  (fixture)

# one value for each moved setting, as the policy writes it
VALUES: dict[str, Any] = {
    "gate": "mise run check-fast",
    "affected": "mise run check-affected",
    "machine_exit": 78,
    "local_ci_env": ["GATE_TIER"],
    "pack_staleness": "refuse",
    "required": False,
    "forge_remote": "fork",
    "pre_land": "python3 scripts/check_fork.py",
    "head_proof": {"status": "gate-ui", "env": ["GATE_UI_TESTS"]},
    "spec_required": False,
    "rerun_pusher": "my-ci-app[bot]",
    "cap": 5,
}
KEYED = [(old, new) for old, new in approvals.RENAMED.items() if old[1]]


def policy(data: dict[str, Any]) -> approvals.Policy:
    return approvals.Policy(yaml.safe_dump(data, sort_keys=False))


@pytest.mark.parametrize(("old", "new"), KEYED, ids=[f"{o[0]}.{o[1]}" for o, _ in KEYED])
def test_each_old_key_is_refused_naming_its_new_key(
    old: tuple[str, str], new: tuple[str, str]
) -> None:
    with pytest.raises(approvals.Refused) as refused:
        approvals.settings(policy({old[0]: {old[1]: VALUES[old[1]]}}))
    assert str(refused.value) == (
        f".gatekeeper.yml's `{old[0]}.{old[1]}` is renamed (#4755): write it as `{new[0]}.{new[1]}`"
    )


def test_every_renamed_setting_has_a_value_here() -> None:
    """A key added to RENAMED without a case here fails, so each one is refused at least once."""
    assert {old[1] for old, _ in KEYED} == set(VALUES)


def test_the_new_names_are_read_where_the_gatekeeper_reads_them() -> None:
    read = approvals.settings(
        policy(
            {
                "checks": {"full": "make check", "changed": "make changed", "not_ready_exit": 78},
                "land": {"require_trail": False, "remote": "fork"},
                "spec": {"required": False},
                "verifier": {"max_passes": 4},
            }
        )
    )
    assert read == {
        "gate": "make check",
        "affected_tests": "make changed",
        "machine_exit": 78,
        "required": False,
        "forge_remote": "fork",
        "spec_required": False,
        "cap": 4,
    }
    assert approvals.cap(policy({"verifier": {"max_passes": 4}})) == 4
    assert approvals.opted_out(policy({"land": {"require_trail": False}}))
    assert approvals.spec_exempt(policy({"spec": {"required": False}}))


@pytest.mark.parametrize(("old", "new"), [("bot", "bot_lanes"), ("targets", "branches")])
def test_a_renamed_section_is_refused_naming_its_new_name(old: str, new: str) -> None:
    with pytest.raises(approvals.Refused) as refused:
        approvals.settings(policy({old: {}}))
    assert (
        str(refused.value) == f".gatekeeper.yml's `{old}` is renamed (#4755): write it as `{new}`"
    )


def test_the_new_section_names_are_read() -> None:
    lane = {"dependabot[bot]": {"paths": ["uv.lock"]}}
    assert approvals.settings(policy({"bot_lanes": lane}))["bot"] == [
        {"login": "dependabot[bot]", "paths": ["uv.lock"]}
    ]
    applied = approvals.targeted(
        policy({"branches": {"dev": {"spec": {"required": False}}}}), "dev"
    )
    assert approvals.settings(applied) == {"spec_required": False}


@pytest.mark.parametrize("key", approvals.TO_WORKFLOW)
def test_a_workflow_key_is_refused_naming_its_place_in_the_loop_config(key: str) -> None:
    with pytest.raises(approvals.Refused) as refused:
        approvals.settings(policy({"loop": {key: True if key == "session_required" else 4}}))
    assert str(refused.value) == (
        f".gatekeeper.yml's `loop.{key}` is the loop's, not a merge rule (#4755): move it to .agents/loop.yml as"
        f" `workflow.{key}`"
    )


@pytest.mark.parametrize(
    ("entry", "named"),
    [
        ({"loop": {"spec_required": False}}, "`branches.dev`'s `loop.spec_required` is renamed"),
        ({"checks": {"gate": "x"}}, "`branches.dev`'s `checks.gate` is renamed"),
        (
            {"loop": {"stalled_after_hours": 2}},
            "`branches.dev`'s `loop.stalled_after_hours` is the loop's",
        ),
    ],
)
def test_an_old_key_in_a_branch_entry_is_refused_naming_the_entry(
    entry: dict[str, Any], named: str
) -> None:
    with pytest.raises(approvals.Refused, match="#4755") as refused:
        approvals.settings(policy({"branches": {"dev": entry}}))
    assert named in str(refused.value)


def test_check_setups_strict_read_refuses_an_old_key_too() -> None:
    with pytest.raises(approvals.Refused, match="`bot` is renamed"):
        approvals.settings(policy({"bot": {}}), strict=True)


def test_this_repos_own_policy_uses_the_new_names_only() -> None:
    """The repo converts in this PR: its working-tree .gatekeeper.yml sets no old spelling."""
    text = (approvals.Path(__file__).parents[2] / ".gatekeeper.yml").read_text()
    parsed = approvals.block(text)
    old = [
        approvals.said_key(*spelling)
        for spelling in approvals.RENAMED
        if spelling[0] in parsed and (not spelling[1] or spelling[1] in (parsed[spelling[0]] or {}))
    ]
    assert old == []
    assert approvals.settings(approvals.Policy(text))["gate"] == "mise run check-fast"


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (["check", "merge", "1", "--stalled-after-hours", "3"], "goes with check stalled"),
        (["check", "stalled", "--stalled-after-hours", "-1"], "must be 0 or more"),
    ],
)
def test_the_stalled_flag_goes_with_check_stalled_alone(
    argv: list[str], said: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    assert approvals.main(argv) == 1
    out = capsys.readouterr()
    assert said in out.out + out.err


def test_the_loops_idle_limit_reaches_check_stalled_as_a_flag(
    direct: dict[str, Any], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The supervisor passes .agents/loop.yml's `workflow.stalled_after_hours` as `--stalled-after-hours`: it wins
    over the default, for its own run only."""
    risky(direct, 7)
    idle_for(monkeypatch, 13)
    capsys.readouterr()
    assert approvals.main(["check", "stalled", "--stalled-after-hours", "24"]) == 0
    assert capsys.readouterr().out == ""
    assert approvals.main(["check", "stalled", "--stalled-after-hours", "12"]) == 1
    assert capsys.readouterr().out.startswith("PR #7 has a satisfied verdict")
    idle_for(monkeypatch, approvals.STALLED_HOURS - 1)
    assert approvals.main(["check", "stalled"]) == 0  # no flag: the default again
    idle_for(monkeypatch, approvals.STALLED_HOURS + 1)
    assert approvals.main(["check", "stalled"]) == 1
