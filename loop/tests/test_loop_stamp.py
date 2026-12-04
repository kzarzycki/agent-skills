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
