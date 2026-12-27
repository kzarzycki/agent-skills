"""The generic coordinator rules ship in the skill, so no setup copies them by hand (#4995)."""

from __future__ import annotations

from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff"


@pytest.mark.parametrize(
    ("file", "section", "phrases"),
    [
        (
            "references/starting-leads.md",
            "Starting a lead",
            ("goal under the ask", "first principles", "special case"),
        ),
        (
            "references/starting-leads.md",
            "Starting a lead",
            ("carries its thread to landed", "cross-project decision"),
        ),
        ("roles/pm.md", "What you do", ("landing order", "host load", "backlog", "leave it alone")),
        ("SKILL.md", "Each owner message", ("design thinking", "2–3 rounds", "`--direct` lead")),
        (
            "references/starting-leads.md",
            "Starting a lead",
            ("narrowest layer", "native platform feature"),
        ),
        ("SKILL.md", "Authority", ("merged, not appended", "flat or shorter in net lines")),
        ("references/starting-leads.md", "Starting a lead", ("costs per call", "extra round trip")),
        (
            "references/starting-leads.md",
            "Starting a lead",
            ("bug, drop or inefficiency", "cannot recur", "detected"),
        ),
        ("roles/pm.md", "What you do", ("bug, drop or inefficiency", "can't recur", "detected")),
        (
            "SKILL.md",
            "Compaction hygiene",
            (
                "board.md",
                "5–10",
                "never tell `/compact` to keep the previous summary verbatim",
                "capped `handoff`",
                "Long-lived coordinators",
                "`shake` -> capped `handoff`",
                "Single-task deep-debugging / design leads",
                "`shake` -> native `summarize`",
                "phase/task boundaries",
            ),
        ),
        ("roles/pm.md", "What you do", ("Compaction hygiene", "SKILL.md, Compaction hygiene")),
    ],
)
def test_rule_is_in_its_section(file: str, section: str, phrases: tuple[str, ...]) -> None:
    text = (SKILL / file).read_text(encoding="utf-8")
    body = " ".join(text.split(f"\n## {section}\n", 1)[1].split("\n## ", 1)[0].split())
    assert [p for p in phrases if p not in body] == []
