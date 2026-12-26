"""approvals.py: a setting this pack doesn't know, outside `risk`, `land` and `checks`, warns and the run goes on
(#2475), where a near match to a known key, or a wrong type, is refused, and so is an unknown top-level section or a
key of those three sections (#5246, test_approvals_policy_floor_5246.py has the commands)."""

from __future__ import annotations

import pytest
from approvals_harness import approvals, loop_md
from test_approvals import risk_rows


@pytest.fixture(autouse=True)
def fresh() -> None:
    """No line said yet this run: each is said once per run."""
    approvals.DEPRECATED.clear()


FAR = risk_rows(high="merge: go, approve_by_vote: true")


def parsed(settings: str) -> dict[str, object]:
    return approvals.settings(loop_md(settings))


def test_an_unknown_key_far_from_every_known_one_warns_once_and_is_left_out(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert parsed("plan:\n  always: true\n  burst_budget: 9\n") == parsed("plan:\n  always: true\n")
    assert capsys.readouterr().err == (
        f".gatekeeper.yml sets `plan.burst_budget`, which this gatekeeper ({approvals.pack_version()}) doesn't know:"
        " this repo's policy needs a newer pack; update the pack\n"
    )
    parsed("plan:\n  always: true\n  burst_budget: 9\n")
    assert capsys.readouterr().err == ""  # said once per run


def test_an_unknown_key_of_a_gate_section_is_refused_with_the_same_line() -> None:
    with pytest.raises(approvals.Refused) as refused:
        parsed("land:\n  batch_size: 3\n  burst_budget: 9\n")
    assert str(refused.value) == (
        f".gatekeeper.yml sets `land.burst_budget`, which this gatekeeper ({approvals.pack_version()}) doesn't know:"
        " this repo's policy needs a newer pack; update the pack"
    )


def test_a_key_one_edit_from_a_known_key_is_refused_naming_it() -> None:
    with pytest.raises(approvals.Refused) as refused:
        parsed(risk_rows(high="rerunn: true"))
    assert "`risk.levels.rerunn`" in str(refused.value) and "`rerun`" in str(refused.value)


def test_an_unknown_section_is_refused_and_a_misspelt_one_names_the_nearest() -> None:
    with pytest.raises(approvals.Refused, match=r"sets `feature_flags`, which this gatekeeper \("):
        parsed("land:\n  batch_size: 3\nfeature_flags:\n  a: 1\n")
    with pytest.raises(approvals.Refused, match="did you mean `risk`"):
        parsed("risks:\n  levels: []\n")


def test_a_wrong_type_on_a_known_key_is_still_refused() -> None:
    with pytest.raises(approvals.Refused, match="must be a whole number"):
        parsed("land:\n  batch_size: three\n  burst_budget: 9\n")


def test_an_unknown_key_under_levels_is_refused() -> None:
    """Under `levels` too (the case reported): dropped, the change would be rated without the rule it names."""
    with pytest.raises(approvals.Refused, match=r"`risk\.levels\.approve_by_vote`"):
        approvals.levels(loop_md(FAR))
