"""lead.md records a lead's work items on its session where its workers inherit them (#3226)."""

from __future__ import annotations

from pathlib import Path

LEAD = (Path(__file__).parents[1] / "skills/engineering-loop/lead.md").read_text()


def step(heading: str) -> str:
    """The text of the numbered step whose bold title is *heading*, up to the next step."""
    start = LEAD.index(heading)
    following = [LEAD.find(f"\n{n}. **", start) for n in range(2, 12)]
    return LEAD[start : min([f for f in following if f > start], default=len(LEAD))]


def test_the_lead_labels_its_session_on_taking_the_issue_and_adds_its_pr_before_workers() -> None:
    assert '"inherit.work_items": "<owner/repo#N>"' in LEAD
    branch = step("**Branch and notes.**")
    assert "inherit.work_items" in branch and "before step 4" in branch


def test_a_cloud_lead_starts_its_worker_with_a_role_label() -> None:
    cloud = LEAD[LEAD.index("## Cloud lead") :]
    assert '`labels` to `{"omni.role": "worker"}`' in cloud
