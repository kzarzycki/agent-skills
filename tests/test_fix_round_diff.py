"""R4 (#2176): a fix round runs only what the round's diff reaches. That the worker selects against the last head its
run passed on, the lead judges a proof stale by its inputs and a later verifier pass reruns what the delta reaches is
tests/test_loop_rule_registry.py's (r4-fix-round-delta, stale-proof-by-inputs); this keeps the old wording out, and the acceptance
budget's reason is run time."""

from __future__ import annotations

import re
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "loop" / "skills" / "engineering-loop"


def text(name: str) -> str:
    return " ".join((SKILL / name).read_text().split())


def test_worker_selects_no_fix_round_against_the_base():
    assert "a fix round's too" not in text("worker.md")


def test_no_lead_line_judges_a_proof_stale_by_its_sha():
    body = text("lead.md")
    assert "whose log names another commit" not in body
    assert 'head -1 "$f" | grep -qx "$(git rev-parse HEAD)"' not in body


def test_no_later_verifier_pass_reruns_every_repro():
    for name in ("verifier.md", "SKILL.md"):
        body = text(name)
        assert "reruns all of its repros" not in body and "reruns its repros." not in body, name


def test_acceptance_budget_stays_with_run_time_as_its_reason():
    skill = text("references/check-rules.md")
    assert "Acceptance budget: <spec minutes>, <nightly minutes>" in skill
    assert "reruns them on every pass" not in skill
    assert re.search(r"adds to the spec's and the nightly's run time", skill)
