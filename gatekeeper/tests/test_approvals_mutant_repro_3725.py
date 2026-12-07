"""#3725: a delta pass's major whose finding carries a `Repro:` command is reproduced, and a `Mutant:` value is its
name without a trailing parenthetical, so a verifier report written as its format asks posts; one that proves nothing
about a new mutant is still refused."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import approvals
from test_approvals_delta_mutants import PRIOR, delta, survivor

FIXTURES = Path(__file__).parent / "fixtures" / "verdicts"
NO_MUTANTS = "Verifier: codex, pass 1\n\n## Correctness\n\n### F1 (major) a.py:1: x\n\nit fails\n"


def report_status(tmp_path: Path, text: str, prior: str = NO_MUTANTS) -> int:
    report, before = tmp_path / "report.md", tmp_path / "prior.md"
    report.write_text(text)
    before.write_text(prior)
    return approvals.main(["report", str(report), "--prior", str(before)])


def test_a_major_with_a_new_mutant_and_a_repro_command_posts(tmp_path: Path) -> None:
    # the verifier's own pass-2 report for #3717 (F3), unedited
    text = (FIXTURES / "pass2-new-mutant-with-repro.md").read_text()
    assert report_status(tmp_path, text) == 0


def test_a_minor_with_a_new_mutant_posts_unedited(tmp_path: Path) -> None:
    # the verifier's own pass-2 report for #3720 (F3), unedited
    assert report_status(tmp_path, (FIXTURES / "pass2-minor-new-mutant.md").read_text()) == 0


def test_a_major_with_a_new_mutant_and_no_repro_is_still_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = delta(survivor("rename the helper"), "0 blocker, 1 major, 0 minor")
    assert report_status(tmp_path, text, PRIOR) == 1
    out = capsys.readouterr().out
    assert "a new survivor is a minor" in out
    assert "Caught by: repro" in out and "Repro:" in out  # the refusal says what to add


@pytest.mark.parametrize(
    "repro",
    [
        "none",
        "n/a",
        "-",
        "",
        "reproduction was not run on the field",
        "Not run: no failing test exists for it",
        "I did not run uv run pytest tests/test_x.py",
        "see the report above",
        "pytest was not run",
        "pytest tests/test_x.py was skipped",
        "uv was unavailable so tests/test_x.py could not run; not run",
        "make test",
        "`none`",
    ],
)
def test_a_repro_line_that_is_not_a_command_does_not_count(tmp_path: Path, repro: str) -> None:
    finding = survivor("rename the helper") + f"Repro: {repro}\n"
    assert report_status(tmp_path, delta(finding, "0 blocker, 1 major, 0 minor"), PRIOR) == 1


@pytest.mark.parametrize(
    "repro",
    [
        "LOOP_HOST_RUN=placed PYTHONPATH=omnigent/tests uv run pytest -q -n 0 tmp/loop/repro.py -k cloud",
        "uv run pytest -q tests/test_x.py::test_y",
        "`pytest tests/test_x.py -k y`",
        "tmp/loop/verify-3733-repro.py",
        "python3 -I probe.py",
        "env FOO=1 pytest tests",
        "timeout 60 cargo test -p parser",
        'uv run pytest -q tests -k "not slow"',
        "hyperfine --runs 3 'sleep 1'",
    ],
)
def test_a_repro_line_that_opens_as_a_command_counts(tmp_path: Path, repro: str) -> None:
    finding = survivor("rename the helper") + f"Repro: {repro}\n"
    assert report_status(tmp_path, delta(finding, "0 blocker, 1 major, 0 minor"), PRIOR) == 0


def test_a_mutant_with_a_trailing_parenthetical_matches_the_listed_one(tmp_path: Path) -> None:
    named = survivor("drop the guard (the new test must also cover the cloud path)")
    assert report_status(tmp_path, delta(named, "0 blocker, 1 major, 0 minor"), PRIOR) == 0


def test_a_mutant_name_keeps_its_own_parentheses() -> None:
    assert approvals._mutant("`f(x)` -> `f(y)`") == "`f(x)` -> `f(y)`"
    assert approvals._mutant("drop the guard (why)") == "drop the guard"
