"""What a red reruns (#2177): no line reruns the failed tests alone on an unchanged tree, and a red queue entry's whole
rerun is named as a gap against R5 with the issues that close it. R5's two reruns and verb, the lead reading a red at
once and no retry hidden in a test (#1482) reaching their readers is tests/test_loop_rule_registry.py's (r5-rerun-once,
read-red-at-once, flaky-and-known-red)."""

from __future__ import annotations

from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "loop" / "skills" / "engineering-loop"
RULE = "A check runs only if it can fail because of the change"
GAP = ("kzarzycki/agent-skills/issues/1400", "kzarzycki/agent-skills/issues/1794")


def paragraph(text: str, marker: str) -> str:
    """The blank-line-separated paragraph holding `marker`."""
    (found,) = [block for block in text.split("\n\n") if marker in block]
    return found


def test_the_queue_paragraphs_name_the_whole_rerun_as_a_gap_against_r5():
    skill = (SKILL / "references" / "approvals-and-merge.md").read_text()
    github_queue = paragraph(skill, "a second red on the same head turns it back to draft")
    assert "R5 rules out" in github_queue and RULE in github_queue
    assert all(issue in github_queue for issue in GAP)
    assert "the same gap against R5" in paragraph(skill, "With `land.queue: mergify`")


def test_lead_reads_a_red_at_once_instead_of_waiting_on_the_rerun():
    lead = " ".join((SKILL / "lead.md").read_text().split())
    step = lead[lead.index("a red is enqueued once more") :][:600]
    assert "R5 rules out" in step and "only where its own CI calls `rerun-tests`" in step
    assert not any(issue in step for issue in GAP)
    assert "read the red's log at once" in step


def test_no_line_reruns_the_failed_tests_alone():
    references = (f"references/{p.name}" for p in (SKILL / "references").glob("*.md"))
    for name in ("SKILL.md", "lead.md", "worker.md", "verifier.md", *references):
        text = (SKILL / name).read_text()
        assert "failed tests only" not in text and "rerun only the failed tests" not in text, name
