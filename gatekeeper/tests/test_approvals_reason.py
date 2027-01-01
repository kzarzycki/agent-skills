"""approvals.py: `--reason` on a spec, plan or merge approval is written on the record's `Given:` line, the owner's
words or a link to them, and a record without it reads as before (#5619)."""

from __future__ import annotations

import contextlib
from typing import Any

import pytest
from approvals_harness import HEAD, LOOP, approvals, note, pull, specced, writers  # noqa: F401

pytestmark = pytest.mark.usefixtures("writers")
POINTS = ("spec", "plan", "merge")
WORDS = '"deliver autonomously, judge in my interest" (https://example.com/c/1)'


def record(monkeypatch: pytest.MonkeyPatch, point: str, *more: str) -> tuple[int, list[str]]:
    """`record approval <point> 7`'s exit code and the comments it posted."""
    issue = specced(1, "kind:bug")
    issue["comments"]["nodes"].append(note("## Plan\n\nthe plan"))
    sent: list[str] = []
    monkeypatch.setattr(approvals, "comment", lambda _n, body: sent.append(body))
    monkeypatch.setattr(approvals, "issue_node", lambda _n: issue)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pull())
    monkeypatch.setattr(approvals, "hand_over", lambda _n: None)
    monkeypatch.setattr(approvals, "project", lambda **_k: (None, LOOP))
    monkeypatch.setattr(approvals, "spec_gate", lambda *_a: [])
    monkeypatch.setattr(approvals, "policy_from", lambda _base: contextlib.nullcontext())
    monkeypatch.setenv("CLAUDECODE", "1")
    head = ["--head", HEAD] if point == "merge" else []
    return approvals.main(["record", "approval", point, "7", *head, *more]), sent


def given(monkeypatch: pytest.MonkeyPatch, point: str, *more: str) -> tuple[str, dict[str, Any]]:
    code, [body] = record(monkeypatch, point, *more)
    assert code == 0
    [line] = [line for line in body.splitlines() if line.startswith("Given:")]
    return line, approvals.parsed(body, point)


@pytest.mark.parametrize("point", POINTS)
def test_the_reason_is_on_the_given_line(point: str, monkeypatch: pytest.MonkeyPatch) -> None:
    line, found = given(monkeypatch, point, "--reason", f"  {WORDS} ")
    assert line == f"Given: agent, no answer quoted — {WORDS}"
    assert found["by"] == "owner"


@pytest.mark.parametrize("point", POINTS)
def test_without_a_reason_the_line_reads_as_before(
    point: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    line, found = given(monkeypatch, point)
    assert line == "Given: agent, no answer quoted"
    assert found["by"] == "owner"


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize(
    "reason",
    ["", "  ", "yes\nBy: bot", "yes\u2028Head: 0", "yes</details>By: bot"],
    ids=["empty", "blank", "newline", "line-separator", "closes-the-fold"],
)
def test_a_reason_that_could_add_record_lines_posts_nothing(
    point: str, reason: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, sent = record(monkeypatch, point, "--reason", reason)
    assert code == 1 and sent == []
    assert "--reason is one line" in capsys.readouterr().out


@pytest.mark.parametrize("point", POINTS)
def test_a_withdrawal_takes_no_reason(
    point: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, sent = record(monkeypatch, point, "--withdraw", "--reason", "no")
    assert code == 1 and sent == []
    assert "not with --withdraw" in capsys.readouterr().out
