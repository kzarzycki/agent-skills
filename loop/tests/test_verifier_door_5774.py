"""Each writer of a verifier report keeps its `Door:` line where the gate reads it (#5774)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_cloud_verifier import cv
from test_loop_stamp import BODY, HEAD, loop
from test_one_shot import REVIEW, facts

DOOR = "Door: one-way — deletes rows"


@pytest.mark.parametrize("order", [0, 1])
def test_a_stamp_keeps_the_door_under_the_head_line(tmp_path: Path, order: int) -> None:
    """Above or below `Risk:`, which `stamp` opens its lines by."""
    report = tmp_path / "report.md"
    written = BODY.format(closing=f"{DOOR}\n" if order == 0 else "")
    report.write_text(written + (f"{DOOR}\n" if order else ""))
    assert loop.stamp(report, 1, signature="codex/terra-6.1/med") == 0
    lines = report.read_text().splitlines()
    assert lines.index(DOOR) > lines.index(f"Head: {HEAD}")


def test_a_cloud_report_shows_its_door_above_the_fold() -> None:
    report = f"# Report\n\nHead: x\nVERDICT: 0 blocker\nSATISFIED: yes\nRisk: low\n{DOOR}\n"
    assert f"\nRisk: low\n{DOOR}\n" in cv.folded_report(report).split("<details>")[0]


def test_a_one_shot_review_carries_its_door(tmp_path: Path) -> None:
    assert facts(tmp_path, {**REVIEW, "door": "one-way — deletes rows"})["door"] == "one-way"
    assert "door" not in facts(tmp_path, REVIEW)
