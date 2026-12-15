"""scripts/loop.py brief takes `--pass N` and `--same-family`, so a lead running a later pass edits no brief by hand
(#2407). The gatekeeper's ports are a stand-in, with no verdict review on the PR, as when the reviews can't count the
pass."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_loop import loop
from test_loop_brief_2870 import clone, stand_in  # noqa: F401  (clone is a fixture)

BODY = "Closes #2407\nSpec deviations: none\n"


def stand(monkeypatch: pytest.MonkeyPatch, repo: tuple[Path, str, str]) -> None:
    _, base, head = repo
    stand_in(monkeypatch, base, head, BODY)
    monkeypatch.setattr(loop.gatekeeper, "one_repo", lambda: None, raising=False)
    monkeypatch.setattr(
        loop.gatekeeper, "previous_findings", lambda pull, number: [], raising=False
    )


def brief(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    repo: tuple[Path, str, str],
    *argv: str,
) -> str:
    """The brief `loop.py brief 7 <argv>` prints, through the command line as a lead runs it."""
    stand(monkeypatch, repo)
    assert loop.main(["brief", "7", *argv]) == 0
    return capsys.readouterr().out


@pytest.mark.parametrize("number", [2, 3])
def test_pass_n_names_pass_n_minus_ones_report(
    clone: tuple[Path, str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    number: int,
) -> None:
    out = brief(monkeypatch, capsys, clone, "--pass", str(number), "--same-family")
    assert f"as the verifier, pass {number}, following" in out
    assert f"- Report: tmp/loop/pr7-v{number}.md" in out
    assert f"- Previous report: tmp/loop/pr7-v{number - 1}.md:" in out
    assert "- verifier: same family" in out


def test_no_flags_keeps_pass_one_with_no_previous_report_and_no_same_family_line(
    clone: tuple[Path, str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = brief(monkeypatch, capsys, clone)
    assert "as the verifier, pass 1, following" in out
    assert "Previous report:" not in out
    assert "same family" not in out


def test_a_pass_below_one_is_refused(
    clone: tuple[Path, str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stand(monkeypatch, clone)
    assert loop.main(["brief", "7", "--pass", "0"]) == 1
    assert "a pass is numbered from 1" in capsys.readouterr().out
