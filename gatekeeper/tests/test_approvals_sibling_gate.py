"""A verdict with an unrun sibling on a major needs the budget line's reason (R7); #3033 of #3029."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import HEAD, approvals

CRITERIA = "- A retry never double-charges: Before merge line 1, its check."


def report(sibling: str, extra: str = "") -> str:
    return (
        "Verifier: claude, pass 1\n\n## Criteria\n\n"
        f"{CRITERIA}\n\n## Correctness\n\n### F1 (major) app.py:3: a gap\n\nIt fails.\nBreaks: Acceptance line 1\n{sibling}\n\n"
        f"{extra}Head: {HEAD}\nVERDICT: 0 blocker, 1 major, 0 minor\nSATISFIED: no\nRisk: low — a fixture\n"
    )


@pytest.mark.parametrize(
    ("sibling", "extra", "refused"),
    [
        ("Sibling: the empty input: not run", "", True),
        ("Siblings: the empty input: not run", "", True),
        ("Siblings: not run", "", True),
        ("Sibling: x: not run.", "", True),
        ("Sibling: x: not run (no time)", "", True),
        ("Sibling: x: not run — why", "", True),
        ("Sibling: x: **not run**", "", True),
        ("Sibling: x: not run: waiting on CI", "", True),
        ("Siblings: not run: waiting on CI", "", True),
        ("Siblings: not run-time errors handled", "", False),
        ("Sibling: x: not running", "", False),
        ("Sibling: x: not run_time", "", False),
        ("Sibling: the empty input: not run", "Budget: stopped at 60 tool calls\n", False),
        ("Sibling: the empty input: fine", "", False),
        ("Sibling: Not run: none line: fine", "", False),
        ("Sibling: the empty input: failing (exit 1)", "", False),
    ],
)
def test_a_major_with_a_sibling_not_run_fails_the_parser_unless_the_budget_line_says_why(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    sibling: str,
    extra: str,
    refused: bool,
) -> None:
    path = tmp_path / "report.md"
    path.write_text(report(sibling, extra))
    assert approvals.main(["report", str(path)]) == int(refused)
    assert ("sibling `not run`" in capsys.readouterr().out) == refused


def test_a_minor_with_a_sibling_not_run_is_read_as_before(tmp_path: Path) -> None:
    path = tmp_path / "report.md"
    path.write_text(
        report("Sibling: the empty input: not run")
        .replace("(major)", "(minor)")
        .replace("0 blocker, 1 major, 0 minor", "0 blocker, 0 major, 1 minor")
    )
    assert approvals.main(["report", str(path)]) == 0


def test_verifier_md_carries_the_edge_input_checklist_line_and_the_sibling_rule() -> None:
    role = (
        Path(__file__).resolve().parents[2] / "loop/skills/engineering-loop/verifier.md"
    ).read_text()
    # the edge-input line reaching the verifier is tests/test_loop_rule_registry.py's edge-inputs; the Sibling line is
    # the format the report parser reads
    assert "Sibling: <case>: failing (evidence)|fine|not run" in role
