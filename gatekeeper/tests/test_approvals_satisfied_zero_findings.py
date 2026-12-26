"""approvals.py report and record verdict warn on `SATISFIED: no` with 0 blocker and 0 major (#5076): most often a run
this host can't make, listed as `Not run:` although the PR's gate covers it."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import HEAD, approvals

WARNING = "with 0 blocker, 0 major"
OWNER = "Not run: the device suite, owner action: unlock the phone"
MINOR = "### F1 (minor) app.py:3: a nit\n\nIt reads badly.\n"
MAJOR = "### F1 (major) app.py:3: a bug\n\nBreaks: Acceptance line 1\n"
BLOCKER = "### F1 (blocker) app.py:3: a bug\n\nBreaks: Acceptance line 1\n"


def write(tmp_path: Path, verdict: str, satisfied: str, finding: str = "", extra: str = "") -> Path:
    path = tmp_path / "report.md"
    path.write_text(
        "Verifier: claude, pass 1\n\n## Criteria\n\n- Line 1: its check.\n\n"
        f"## Correctness\n\n{finding}\n{extra}\nHead: {HEAD}\nVERDICT: {verdict}\n"
        f"SATISFIED: {satisfied}\nRisk: low — a test fixture\n"
    )
    return path


@pytest.mark.parametrize(
    ("verdict", "finding", "line", "code"),
    [
        ("0 blocker, 0 major, 0 minor", "", OWNER, 0),
        ("0 blocker, 0 major, 1 minor", MINOR, "Not run: the Android suite", 0),
        # nothing found and no owner action: refused as before, and warned about too
        ("0 blocker, 0 major, 0 minor", "", "Not run: the Android suite", 1),
    ],
)
def test_satisfied_zero_findings_warns_and_names_the_not_run_line(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    verdict: str,
    finding: str,
    line: str,
    code: int,
) -> None:
    path = write(tmp_path, verdict, "no", finding, line)
    assert approvals.main(["report", str(path)]) == code
    err = capsys.readouterr().err
    assert WARNING in err and f"`{line}`" in err and "`Out of scope: <step>, <why>`" in err


@pytest.mark.parametrize(
    ("verdict", "satisfied", "finding"),
    [
        ("0 blocker, 0 major, 0 minor", "yes", ""),
        # the counts decide: with nothing not run this `no` reads as `yes`
        ("0 blocker, 0 major, 1 minor", "no", MINOR),
        ("0 blocker, 1 major, 0 minor", "no", MAJOR),
        ("1 blocker, 0 major, 0 minor", "no", BLOCKER),
    ],
)
def test_satisfied_zero_findings_is_silent_on_a_satisfied_or_found_report(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    verdict: str,
    satisfied: str,
    finding: str,
) -> None:
    assert approvals.main(["report", str(write(tmp_path, verdict, satisfied, finding))]) == 0
    assert WARNING not in capsys.readouterr().err


def test_satisfied_zero_findings_keeps_the_not_run_block(tmp_path: Path) -> None:
    facts = approvals.report_facts(write(tmp_path, "0 blocker, 0 major, 0 minor", "no", "", OWNER))
    assert facts["satisfied"] is False
