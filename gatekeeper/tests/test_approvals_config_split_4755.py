"""#4755, PR 1 of 2: .gatekeeper.yml's sections are named by concern (`checks.full`, `checks.changed`,
`checks.not_ready_exit`, `land.require_trail`, `land.remote`, `spec.required`, `bot_lanes`, `branches`, ...), and each
old spelling is still read as its new one, so CI's gate, which runs a PR's gatekeeper on its base's policy, passes on
a base not yet converted. The loop's idle limit reaches `check stalled` as a flag, never by reading .agents/loop.yml."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from approvals_harness import approvals, lands, verdict_on  # noqa: F401  (fixtures)
from test_approvals import add
from test_approvals_github_queue import queue  # noqa: F401  (fixture)
from test_approvals_mergify_handover import risky
from test_approvals_stalled import direct, idle_for  # noqa: F401  (fixture)

# one value for each moved setting, as the policy writes it
VALUES: dict[str, Any] = {
    "gate": "mise run check-fast",
    "affected": "mise run check-affected",
    "machine_exit": 78,
    "local_ci_env": ["GATE_TIER"],
    "short_seconds": 60,
    "pack_staleness": "refuse",
    "required": False,
    "forge_remote": "fork",
    "pre_land": "python3 scripts/check_fork.py",
    "head_proof": {"status": "gate-ui", "env": ["GATE_UI_TESTS"]},
    "spec_required": False,
    "rerun_pusher": "my-ci-app[bot]",
    "cap": 5,
}
KEYED = [(old, new) for old, new in approvals.LEGACY_SPELLINGS.items() if old[1]]


def policy(data: dict[str, Any]) -> approvals.Policy:
    return approvals.Policy(yaml.safe_dump(data, sort_keys=False))


@pytest.mark.parametrize(("old", "new"), KEYED, ids=[f"{o[0]}.{o[1]}" for o, _ in KEYED])
def test_each_old_spelling_reads_as_its_new_key(old: tuple[str, str], new: tuple[str, str]) -> None:
    value = VALUES[old[1]]
    before = approvals.settings(policy({old[0]: {old[1]: value}}))
    after = approvals.settings(policy({new[0]: {new[1]: value}}))
    assert before == after and after  # the same setting, read under the same name


def test_every_moved_setting_has_a_value_here() -> None:
    """A spelling added to LEGACY_SPELLINGS without a case here fails, so each one is read at least once."""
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


def test_bot_reads_as_bot_lanes_and_targets_as_branches() -> None:
    lane = {"dependabot[bot]": {"paths": ["uv.lock"]}}
    assert approvals.settings(policy({"bot": lane})) == approvals.settings(
        policy({"bot_lanes": lane})
    )
    entry = {"dev": {"loop": {"spec_required": False}}}
    new_entry = {"dev": {"spec": {"required": False}}}
    old = approvals.targeted(policy({"targets": entry}), "dev")
    new = approvals.targeted(policy({"branches": new_entry}), "dev")
    assert approvals.settings(old) == approvals.settings(new) == {"spec_required": False}


@pytest.mark.parametrize(
    ("data", "named"),
    [
        ({"checks": {"gate": "a", "full": "b"}}, "`checks.gate` and its new name `checks.full`"),
        (
            {"loop": {"spec_required": False}, "spec": {"required": True}},
            "`loop.spec_required` and its new name `spec.required`",
        ),
        ({"bot": {}, "bot_lanes": {}}, "`bot` and its new name `bot_lanes`"),
        ({"targets": {}, "branches": {}}, "`targets` and its new name `branches`"),
        (
            {"branches": {"dev": {"loop": {"cap": 2}, "verifier": {"max_passes": 3}}}},
            "`branches.dev` sets both `loop.cap` and its new name `verifier.max_passes`",
        ),
    ],
)
def test_an_old_and_a_new_spelling_of_one_setting_are_refused(
    data: dict[str, Any], named: str
) -> None:
    with pytest.raises(approvals.Refused, match="sets both") as refused:
        approvals.settings(policy(data))
    assert named in str(refused.value)


def test_the_workflow_keys_left_in_loop_are_still_read() -> None:
    read = approvals.settings(
        policy({"loop": {"stalled_after_hours": 9, "session_required": True}})
    )
    assert read == {"stalled_after_hours": 9, "session_required": True}


def test_this_repos_own_policy_uses_the_new_names_only() -> None:
    """The repo converts in this PR: its working-tree .gatekeeper.yml sets no old spelling."""
    text = (approvals.Path(__file__).parents[2] / ".gatekeeper.yml").read_text()
    parsed = approvals.block(text)
    old = [
        approvals.said_key(*spelling)
        for spelling in approvals.LEGACY_SPELLINGS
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
    over the policy's legacy key and the default, for its own run only."""
    risky(direct, 7)
    idle_for(monkeypatch, 13)
    loop = direct["work"] / ".gatekeeper.yml"
    loop.write_text(add(loop.read_text(), "loop", "stalled_after_hours: 2\n"))
    capsys.readouterr()
    assert approvals.main(["check", "stalled", "--stalled-after-hours", "24"]) == 0
    assert capsys.readouterr().out == ""
    assert approvals.main(["check", "stalled", "--stalled-after-hours", "12"]) == 1
    assert capsys.readouterr().out.startswith("PR #7 has a satisfied verdict")
    idle_for(monkeypatch, 3)
    assert approvals.main(["check", "stalled"]) == 1  # no flag: the policy's 2 hours again
