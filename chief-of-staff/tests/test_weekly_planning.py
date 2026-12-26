"""Weekly audit & planning ritual is codified concisely in the chief-of-staff skill (#4151)."""

from __future__ import annotations

from pathlib import Path

SKILL = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "references" / "handover.md"
)


def _section(text: str, heading: str) -> str:
    return " ".join(text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0].split())


def test_weekly_audit_and_planning_ritual_is_documented() -> None:
    text = SKILL.read_text()
    assert "\n## Weekly audit and planning\n" in text
    sec = _section(text, "Weekly audit and planning")
    # Brief shape for spawning a direct planning thread
    assert "start --top-level --direct" in sec
    assert "board path" in sec
    # Step 1: evidence-first audit with (a), (b), (c) separation
    assert "What's there now" in sec
    assert "(a) truly finished and closed" in sec
    assert "(b) merged to the default branch waiting only on owner/hardware sign-off" in sec
    assert (
        "(c) started-but-unfinished or stalled PRs, orphaned claims, unclosed completed epics"
        in sec
    )
    # Step 2: focused decision cards + generic process escalation
    assert "sys_ask_user_question" in sec
    assert "recommended option first" in sec
    assert "generic cross-project process issue" in sec
    assert "instead of patching one repo locally" in sec
    # Step 3: ordered-wave plan, explicit owner approval before PM/coordinator dispatch
    assert "ordered execution waves" in sec
    assert "owner-only actions" in sec
    assert "cross-project coordinator handoffs" in sec
    assert "explicit owner approval" in sec
    assert "project PM" in sec
    # Keep concise (no instruction bloat)
    assert len(sec) < 2_000
