"""loop.py stamp: a host verifier's `Verifier:`, `Head:`, `VERDICT:` and `SATISFIED:` lines come from its findings and
the checkout, not from prose it formats by hand, and the report then reads as `verdict` reads it."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from test_loop import loop

HEAD = subprocess.run(
    ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
).stdout.strip()

BODY = """# Verifier report: PR #7, pass 1

## Criteria

- A draft never merges on its skipped checks: Before merge line 1, its check.

## Correctness

### C1 (major) app.py:12: a draft merges on its skipped checks

- Failing input: a draft.
Breaks: Acceptance line 1

### C2 (minor) app.py:40: a slow path

Evidence: the run.

```
VERDICT: 9 blocker, 9 major, 9 minor
```

{closing}Risk: low — a test fixture
Scope: full
"""


def stamped(tmp_path: Path, closing: str = "", **kw: object) -> tuple[int, list[str]]:
    report = tmp_path / "report.md"
    report.write_text(BODY.format(closing=closing))
    code = loop.stamp(report, 1, **{"signature": "codex/terra-6.1/med", **kw})  # type: ignore[arg-type]
    return code, report.read_text().splitlines()


def test_the_lines_come_from_the_findings_and_the_checkout(tmp_path: Path) -> None:
    code, lines = stamped(tmp_path)
    assert code == 0
    assert lines[0] == "Verifier: codex/terra-6.1/med, pass 1"
    tail = lines[lines.index(f"Head: {HEAD}") :]
    assert tail == [
        f"Head: {HEAD}",
        "VERDICT: 0 blocker, 1 major, 1 minor",
        "SATISFIED: no",
        "Risk: low — a test fixture",
        "Scope: full",  # still after Head:, where verdict reads it
    ]
    assert "VERDICT: 9 blocker, 9 major, 9 minor" in lines  # a fenced example stays as written


def test_lines_the_verifier_wrote_are_replaced_and_only_minors_satisfy(tmp_path: Path) -> None:
    written = (
        "Verifier: me, pass 3\nHead: "
        + "0" * 40
        + "\nVERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\n"
    )
    report = tmp_path / "report.md"
    report.write_text(
        BODY.format(closing=written)
        .replace("(major)", "(minor)")
        .replace("Breaks: Acceptance line 1\n", "")
    )
    assert (
        loop.stamp(report, 2, "cc/opus-5.5/high", same_family=True, qualifier="(merge of main)")
        == 0
    )
    lines = report.read_text().splitlines()
    assert lines[0] == "Verifier: cc/opus-5.5/high, same-family, pass 2 (merge of main)"
    assert [x for x in lines if x.startswith(("Verifier:", "Head:", "SATISFIED:"))] == [
        lines[0],
        f"Head: {HEAD}",
        "SATISFIED: yes",
    ]
    assert "VERDICT: 0 blocker, 0 major, 2 minor" in lines


def test_a_not_run_line_holds_the_verdict(tmp_path: Path) -> None:
    report = tmp_path / "report.md"
    text = BODY.format(closing="Not run: the e2e proof, owner action: unlock the device\n")
    report.write_text(text.replace("(major)", "(minor)").replace("Breaks: Acceptance line 1\n", ""))
    assert loop.stamp(report, 1, "x/y/z") == 0
    assert "SATISFIED: no" in report.read_text().splitlines()


def test_a_report_verdict_would_refuse_is_refused_after_the_stamp(tmp_path: Path) -> None:
    report = tmp_path / "report.md"
    report.write_text(BODY.format(closing="").replace("Risk: low — a test fixture\n", ""))
    assert loop.main(["stamp", str(report), "--pass", "1", "--signature", "x/y/z"]) == 1
    assert report.read_text().startswith(
        "Verifier: x/y/z, pass 1\n"
    )  # written, so the verifier fixes the rest


def test_a_driver_that_names_no_signature_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "omnigent_agent.py").write_text("import sys; sys.exit('no session')\n")
    monkeypatch.setattr(loop, "installed", lambda skill: tmp_path)
    with pytest.raises(loop.gatekeeper.Refused, match="AGENT_SIGNATURE"):
        stamped(tmp_path, signature="")


def test_without_a_signature_it_asks_the_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "omnigent_agent.py").write_text("print('cc/sonnet-5.5/high')\n")
    monkeypatch.setattr(loop, "installed", lambda skill: tmp_path)
    code, lines = stamped(tmp_path, signature="")
    assert (code, lines[0]) == (0, "Verifier: cc/sonnet-5.5/high, pass 1")


def test_a_blocker_alone_holds_the_verdict(tmp_path: Path) -> None:
    report = tmp_path / "report.md"
    report.write_text(BODY.format(closing="").replace("(major)", "(blocker)"))
    assert loop.stamp(report, 1, "x/y/z") == 0
    lines = report.read_text().splitlines()
    assert "VERDICT: 1 blocker, 0 major, 1 minor" in lines
    assert "SATISFIED: no" in lines


def test_a_scope_or_rerun_written_above_risk_still_follows_head(tmp_path: Path) -> None:
    report = tmp_path / "report.md"
    closing = f"Scope: full\nRerun: {HEAD}\n\n"
    report.write_text(
        BODY.format(closing=closing).removesuffix("Scope: full\n")
    )  # the one above Risk: only
    assert loop.stamp(report, 1, "x/y/z") == 0
    lines = report.read_text().splitlines()
    assert (
        lines[lines.index(f"Head: {HEAD}") - 1] == ""
    )  # the block opens after the blank, not inside the fence's line
    facts = loop.gatekeeper.report_facts(report)
    assert (facts["scope"], facts["rerun"], facts["head"]) == ("full", HEAD, HEAD)


@pytest.mark.parametrize(
    "between",
    [
        "After merge: none\n",
        "Accepted on evidence: Manual: the page loads — proof.log\n",
        "not run: none\n",
        "After merge:\n- the nightly runs green\n\n",
    ],
)
def test_a_line_verifier_md_allows_between_scope_and_risk_keeps_scope_after_head(
    between: str, tmp_path: Path
) -> None:
    report = tmp_path / "report.md"
    report.write_text(BODY.format(closing=f"Scope: full\n{between}").removesuffix("Scope: full\n"))
    assert loop.stamp(report, 1, "x/y/z") == 0
    lines = report.read_text().splitlines()
    assert lines[lines.index(f"Head: {HEAD}") + 3] == "Scope: full"
    assert loop.gatekeeper.report_facts(report)["scope"] == "full"


def test_a_behaviour_change_line_written_above_risk_follows_head_and_is_posted(
    tmp_path: Path,
) -> None:
    """#5306: `verdict` reads the line only after `Head:`."""
    report = tmp_path / "report.md"
    said = "Behaviour change: no (test_login)"
    report.write_text(BODY.format(closing=f"{said}\n"))
    assert loop.stamp(report, 1, "x/y/z") == 0
    assert said in loop.gatekeeper.parse_report(report)[3]


def test_a_finding_list_above_the_block_stays_above_head(tmp_path: Path) -> None:
    report = tmp_path / "report.md"
    closing = "- the last line of a finding's list\n\nScope: full\n"
    report.write_text(BODY.format(closing=closing).removesuffix("Scope: full\n"))
    assert loop.stamp(report, 1, "x/y/z") == 0
    lines = report.read_text().splitlines()
    at = lines.index(f"Head: {HEAD}")
    assert lines[at - 2 : at] == ["- the last line of a finding's list", ""]
    assert lines[at + 3] == "Scope: full"


def test_a_restamp_changes_nothing(tmp_path: Path) -> None:
    code, first = stamped(tmp_path)
    assert loop.stamp(tmp_path / "report.md", 1, "codex/terra-6.1/med") == code == 0
    assert (tmp_path / "report.md").read_text().splitlines() == first


@pytest.mark.parametrize("case", ["missing", "pass 0", "pass -1", "no checkout"])
def test_a_bad_input_is_refused_and_writes_nothing(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = tmp_path / "report.md"
    if case != "missing":
        report.write_text(BODY.format(closing=""))
    if case == "no checkout":
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    number = {"pass 0": "0", "pass -1": "-1"}.get(case, "1")
    before = report.read_text() if report.exists() else None
    assert loop.main(["stamp", str(report), "--pass", number, "--signature", "x/y/z"]) == 1
    assert (report.read_text() if report.exists() else None) == before
    assert capsys.readouterr().out.startswith(("stamp: ", str(report)))


def test_a_host_without_the_driver_is_told_to_pass_the_signature(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(skill: str) -> Path:
        raise SystemExit(f"loop.py needs the `{skill}` skill: install the package that ships it")

    monkeypatch.setattr(loop, "installed", missing)
    with pytest.raises(loop.gatekeeper.Refused, match="--signature .*AGENT_SIGNATURE"):
        stamped(tmp_path, signature="")


@pytest.mark.parametrize("bad", ["?/?/?", "agy/?/med", "cc/opus-5.5/?", "?/x/high, same-family"])
def test_a_signature_with_a_question_mark_part_is_refused_3784(tmp_path: Path, bad: str) -> None:
    report = tmp_path / "report.md"
    report.write_text(BODY.format(closing=""))
    before = report.read_text()
    with pytest.raises(loop.gatekeeper.Refused, match=r"--signature.*AGENT_SIGNATURE="):
        loop.stamp(report, 1, signature=bad)
    assert report.read_text() == before
