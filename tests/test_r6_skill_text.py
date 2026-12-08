"""No line says the merge queue's batch check runs every test its PRs affect (#2178), or that a run that can't tell
runs or records nothing (#2217, #2361). R6's floor, refusal and fallback reaching the lead is
tests/test_loop_rule_registry.py's (r6-queue-cross-change, never-select-nothing, final-head-records)."""

from __future__ import annotations

from pathlib import Path

LOOP = Path(__file__).resolve().parents[1] / "loop" / "skills" / "engineering-loop"
OLD = "only the tests the batch's PRs affect"


REFERENCES = tuple(f"references/{p.name}" for p in (LOOP / "references").glob("*.md"))


def text(name: str) -> str:
    return " ".join((LOOP / name).read_text().split())


def test_no_line_still_says_the_batch_runs_every_test_its_prs_affect() -> None:
    for name in ("SKILL.md", "lead.md", *REFERENCES):
        assert OLD not in text(name), name


def test_no_skill_line_says_a_run_that_cant_tell_runs_or_records_nothing() -> None:
    """After #2217 a run that can't tell never runs nothing, and a `--record` run records against the merge base
    (#2361): the skill text must not drift back to the old rule."""
    for name in ("SKILL.md", "worker.md", *REFERENCES):
        assert "or can't tell records nothing" not in text(name), name
