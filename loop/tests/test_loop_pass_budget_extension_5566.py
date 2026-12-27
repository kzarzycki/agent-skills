"""Recorded owner pass-budget extensions (#5566): `over_budget()` and `loop.py brief` honour each approver's
`Approved: pass` (`By: owner`) comment on the PR for strictly +1 additional pass (never unlimited), ignore non-owner
or malformed comments, and `SKILL.md` explicitly bans opening a replacement PR to reset the pass budget."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import BASE, HEAD, pull
from test_approvals import loop_md, note, verdict_on
from test_loop import gk, loop, offline  # noqa: F401 - the loop tests' autouse fixture

BUDGET = loop.MAX_PASSES_DEFAULT
BODY = "Closes #12.\nSpec deviations: none\n"


@pytest.fixture(autouse=True)
def default_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop, "workflow", dict)
    monkeypatch.setattr(gk, "writer", lambda _login: False)


def owner_note(body: str) -> dict[str, Any]:
    return note(body)


def pr_with(last: int, comments: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    reviews = tuple(
        verdict_on(HEAD, satisfied="no", heading=f"Verifier (codex), pass {n}")
        for n in range(1, last + 1)
    )
    return pull(body=BODY, reviews=reviews, comments=comments)


def run_brief(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    last: int,
    comments: tuple[dict[str, Any], ...] = (),
) -> int:
    monkeypatch.chdir(tmp_path)
    pr = pr_with(last, comments=comments)
    monkeypatch.setattr(gk, "pull_request", lambda _n: pr)
    monkeypatch.setattr(gk, "policy_from", lambda _ref: contextlib.nullcontext())
    monkeypatch.setattr(gk, "conflicted", lambda _pr, _ref, _head: [])
    monkeypatch.setattr(gk, "merge_base", lambda base, head: BASE)
    monkeypatch.setattr(gk, "project", lambda: (None, loop_md()))
    return loop.main(["brief", "7"])


def test_refuses_at_budget_with_no_recorded_go(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pr = pr_with(BUDGET + 1)
    refusal = loop.over_budget(pr, BUDGET + 2, None)
    assert refusal is not None
    assert f"pass {BUDGET + 2} is past `workflow.max_passes` ({BUDGET})" in refusal
    assert "replacement PR" in refusal
    assert run_brief(monkeypatch, tmp_path, BUDGET + 1) == 1
    assert f"pass {BUDGET + 2} is past `workflow.max_passes` ({BUDGET})" in capsys.readouterr().out


@pytest.mark.parametrize(
    "record",
    [
        "Approved: pass\nBy: owner\n",
        f"Approved: pass\nBy: owner\nPass: {BUDGET + 2}\n",
        (
            "Approved: pass\nRecorded by an agent session.\n\n"
            "<details><summary>Details</summary>\n\n"
            f"By: owner\nPass: {BUDGET + 2}\nGiven: card 1\n\n"
            "</details>\n"
        ),
    ],
)
def test_allows_exactly_one_extra_pass_for_one_recorded_owner_go(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, record: str
) -> None:
    go = (owner_note(record),)
    # Pass 5 (BUDGET + 2) is allowed with one recorded owner go.
    assert loop.over_budget(pr_with(BUDGET + 1, comments=go), BUDGET + 2, None) is None
    assert run_brief(monkeypatch, tmp_path, BUDGET + 1, comments=go) == 0

    # Pass 6 (BUDGET + 3) is refused without a second recorded owner go.
    refusal = loop.over_budget(pr_with(BUDGET + 2, comments=go), BUDGET + 3, None)
    assert refusal is not None
    assert "1 recorded owner extension" in refusal
    assert run_brief(monkeypatch, tmp_path, BUDGET + 2, comments=go) == 1


def test_allows_second_extra_pass_with_two_recorded_goes_and_refuses_third() -> None:
    two_goes = (
        owner_note(f"Approved: pass\nBy: owner\nPass: {BUDGET + 2}\n"),
        owner_note(f"Approved: pass\nBy: owner\nPass: {BUDGET + 3}\n"),
    )
    assert loop.over_budget(pr_with(BUDGET + 2, comments=two_goes), BUDGET + 3, None) is None
    refusal = loop.over_budget(pr_with(BUDGET + 3, comments=two_goes), BUDGET + 4, None)
    assert refusal is not None
    assert "2 recorded owner extensions" in refusal


def test_duplicate_pass_number_record_only_grants_one_extension() -> None:
    dup = (
        owner_note(f"Approved: pass\nBy: owner\nPass: {BUDGET + 2}\n"),
        owner_note(f"Approved: pass\nBy: owner\nPass: {BUDGET + 2}\n"),
    )
    assert loop.over_budget(pr_with(BUDGET + 1, comments=dup), BUDGET + 2, None) is None
    assert loop.over_budget(pr_with(BUDGET + 2, comments=dup), BUDGET + 3, None) is not None


def test_withdrawn_extension_revokes_extra_pass() -> None:
    comments = (
        owner_note(f"Approved: pass\nBy: owner\nPass: {BUDGET + 2}\n"),
        owner_note(f"Withdrawn: pass\nBy: owner\nPass: {BUDGET + 2}\n"),
    )
    assert loop.over_budget(pr_with(BUDGET + 1, comments=comments), BUDGET + 2, None) is not None

    unnumbered = (
        owner_note("Approved: pass\nBy: owner\n"),
        owner_note("Withdrawn: pass\nBy: owner\n"),
    )
    assert loop.over_budget(pr_with(BUDGET + 1, comments=unnumbered), BUDGET + 2, None) is not None


@pytest.mark.parametrize(
    "bad_comment",
    [
        # Non-approver human user
        note("Approved: pass\nBy: owner\n", author={"login": "stranger"}),
        # Bot account
        {
            "body": "Approved: pass\nBy: owner\n",
            "author": {"login": "bot[bot]", "__typename": "Bot"},
            "createdAt": "2026-01-01T00:00:00Z",
        },
        # Missing author
        note("Approved: pass\nBy: owner\n", author=None),
        # Missing By: owner
        owner_note("Approved: pass\n"),
        # Wrong By: value
        owner_note("Approved: pass\nBy: lead\n"),
        # Malformed Pass: values
        owner_note("Approved: pass\nBy: owner\nPass: unlimited\n"),
        owner_note("Approved: pass\nBy: owner\nPass: 0\n"),
        owner_note("Approved: pass\nBy: owner\nPass: -1\n"),
        owner_note("Approved: pass\nBy: owner\nPass: \n"),
        # Future Pass: beyond the pass being requested
        owner_note(f"Approved: pass\nBy: owner\nPass: {BUDGET + 3}\n"),
        # Refused Status:
        owner_note("Approved: pass\nBy: owner\nStatus: refused\n"),
        # Different approval point
        owner_note("Approved: merge\nBy: owner\n"),
        owner_note("Approved: spec\nBy: owner\n"),
        # Quoted / fenced prose rather than a record
        owner_note("> Approved: pass\n> By: owner\n"),
        owner_note("```\nApproved: pass\nBy: owner\n```\n"),
    ],
)
def test_ignores_non_owner_or_malformed_comments(bad_comment: dict[str, Any]) -> None:
    pr = pr_with(BUDGET + 1, comments=(bad_comment,))
    assert loop.over_budget(pr, BUDGET + 2, None) is not None


def test_skill_md_bans_replacement_prs_and_documents_pass_extension() -> None:
    skill = (Path(loop.__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
    section = " ".join(skill.split("## The pass budget", 1)[1].split("## ", 1)[0].split())
    assert "Approved: pass" in section
    assert "By: owner" in section
    assert "exactly one additional pass" in section
    assert "replacement PR" in section
    assert "not a valid way to reset the pass budget" in section.replace("**", "")
