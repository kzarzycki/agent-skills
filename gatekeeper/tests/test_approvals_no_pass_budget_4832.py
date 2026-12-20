"""The gatekeeper counts no passes and honours no `Cap:` line (#4832): an unsatisfied verdict fails `check merge` at any
pass number, and `record verdict` takes any number. The pass budget is the loop's (`workflow.max_passes`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import HEAD, LOOP, approvals, approved, pull, verdict_on

UNSATISFIED = f"PR #7: a verifier review on {HEAD} is not satisfied: fix and verify again"
LINES = ("Cap: #99", "- Cap: #99", "**Cap**: #99", "## Evidence\n\nlog line\n\nCap: #99")


def at(number: int, counts: str) -> dict[str, Any]:
    return verdict_on(HEAD, counts, satisfied="no", heading=f"Verifier (claude), pass {number}")


def verified(review: dict[str, Any], body: str) -> list[str]:
    pr = pull(reviews=(review,), files=("app.py",), body=body)
    return approvals.proofs("merge", pr, [approved(1, "area:web")], LOOP)


@pytest.mark.parametrize("number", [1, 3, 4, 5, 9, 40])
@pytest.mark.parametrize("counts", ["0 blocker, 1 major, 0 minor", "0 blocker, 0 major, 1 minor"])
@pytest.mark.parametrize("line", LINES)
def test_a_not_satisfied_verdict_fails_at_any_pass_and_no_cap_line_lands_it(
    number: int, counts: str, line: str
) -> None:
    assert UNSATISFIED in verified(at(number, counts), f"## Evidence\n\nlog line\n\n{line}\n")


def test_the_gatekeeper_has_no_pass_counting_and_no_cap_bypass() -> None:
    for name in ("cap", "over_cap", "contained_passes", "unlandable_passes", "CAP_DECISION"):
        assert not hasattr(approvals, name), name


def test_a_satisfied_verdict_lands_at_any_pass_number() -> None:
    clean = verdict_on(HEAD, heading="Verifier (claude), pass 12")
    assert verified(clean, "## Evidence\n\nlog line\n") == []


@pytest.mark.parametrize(
    "block",
    [
        "verifier:\n  max_passes: 4\n",
        "loop:\n  cap: 4\n",
        "branches:\n  dev:\n    verifier: {max_passes: 2}\n",
        "branches:\n  dev:\n    loop: {cap: 2}\n",
    ],
)
def test_the_policy_refuses_the_pass_budget_naming_the_loop_config(block: str) -> None:
    with pytest.raises(
        approvals.Refused, match=r"move it to \.agents/loop\.yml as `workflow\.max_passes`"
    ):
        approvals.policy_block(block)


def test_the_posted_verdict_keeps_a_not_run_line_for_the_gate_to_read(tmp_path: Path) -> None:
    report = tmp_path / "report.md"
    report.write_text(
        "Verifier: claude, pass 3\n\n## Criteria\n\n- A check.\n\n"
        "### F1 (minor) app.py:1: a nit\n\nbody\n\n"
        f"Not run: acceptance line 2, the sandbox refused it\n\nHead: {HEAD}\n"
        "VERDICT: 0 blocker, 0 major, 1 minor\nSATISFIED: no\nRisk: low — small\n"
    )
    assert "Not run: acceptance line 2, the sandbox refused it" in approvals.parse_report(report)[3]
