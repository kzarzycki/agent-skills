"""omnigent_agent.py handback: the `Handback:` and `READY FOR VERIFIER:` lines a lead ends a turn with, printed well-formed
so the supervisor's readers (HANDBACK, HANDED_BACK_END) take them, as wait-on and end-on print theirs."""

from __future__ import annotations

import pytest
from test_omnigent_agent import omnigent_agent as oa


def test_a_handback_line_reads_as_one() -> None:
    line = oa.handback_line("#12", ["READY", "FOR", "VERIFY", "abc1234"])
    assert line == "Handback: #12 READY FOR VERIFY abc1234"
    assert oa.HANDBACK.findall(line) == ["#12 READY FOR VERIFY abc1234"]
    assert oa.HANDED_BACK_END.match(line)
    # a quoted multi-line text stays one line, which the supervisor reads whole
    assert oa.handback_line("12", ["READY\nsecond  line"]) == "Handback: #12 READY second line"


def test_a_ready_line_names_the_pr_and_the_head_it_is_given() -> None:
    line = oa.handback_line("12", [], ready=True, head="ABC1234")
    assert line == "READY FOR VERIFIER: PR #12 head abc1234"
    assert oa.HANDED_BACK_END.match(line)


@pytest.mark.parametrize(
    ("pr", "what", "ready", "head"),
    [
        ("x", ["y"], False, ""),
        ("0", ["y"], False, ""),
        ("12", [], False, ""),
        ("12", [], True, "not-a-sha"),
        # a cloud lead's checkout is not the PR's head, so the head is never read from it
        ("12", [], True, ""),
        # one of the two lines would drop the other's part
        ("12", ["extra"], True, "abc1234"),
        ("12", ["READY"], False, "abc1234"),
    ],
)
def test_a_malformed_handback_is_refused(pr: str, what: list[str], ready: bool, head: str) -> None:
    with pytest.raises(oa.Fail):
        oa.handback_line(pr, what, ready, head)
