"""approvals.py: a risk level's `reviewed_by` (#4754) says what reviews its merge. `verifier`: a verifier pass on the
head; `person`: a GitHub review APPROVED on the head commit by a writer who is not the PR's author; `either`: one of
the two (the default); `none`: no review proof. A person's approval on the head is also that level's merge go."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    approvals,
    lands,  # noqa: F401
    put_policy,
)
from test_approvals import VERDICT, gate, landing, loop_md, risk_rows  # noqa: F401

NEWER = "c" * 40
COLLEAGUE, STRANGER, AUTHOR = "colleague", "stranger", "worker"


def policy(low: str) -> str:
    """A .gatekeeper.yml whose lowest level, the one a PR touching `app.py` rates, carries `low`."""
    return loop_md(risk_rows(low=low, high_when="paths: [.github/**]"))


def approval(login: str = COLLEAGUE, commit: str = HEAD) -> dict[str, Any]:
    """A GitHub "Approve" review as GraphQL returns it, with no verifier heading."""
    return {"author": {"login": login}, "state": "APPROVED", "commit": {"oid": commit}, "body": ""}


def waiting(head: str = HEAD) -> str:
    return (
        f"PR #7 waits for a writer other than its author to approve its head {head} on GitHub"
        " (`reviewed_by: person`)"
    )


@pytest.fixture
def reviewed(landing: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The landing PR (author `worker`, a satisfied verifier pass on its head) where `colleague` and the author can
    write to the repo and `stranger` can't."""
    monkeypatch.setattr(approvals, "writer", lambda login: login in (COLLEAGUE, AUTHOR))
    return landing["pull"]


def test_person_waits_for_a_writers_approval_on_the_head_passes_on_it_and_a_push_voids_it(
    reviewed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy("reviewed_by: person"))
    reviewed["reviews"]["nodes"] = []
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [waiting()])
    reviewed["reviews"]["nodes"] = [approval()]
    assert gate(capsys, "check", "merge", "7") == (0, ["PR #7: every proof holds"])
    # a push after the approval: the approval is on the old commit, so the merge waits again
    reviewed["headRefOid"] = NEWER
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [waiting(NEWER)])


def test_person_ignores_a_verifier_pass(
    reviewed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy("reviewed_by: person"))
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [waiting()])


@pytest.mark.parametrize(
    "review",
    [
        approval(AUTHOR),
        approval(STRANGER),
        approval(commit="d" * 40),
        {**approval(), "state": "COMMENTED"},
    ],
    ids=["the-authors-own", "a-non-writers", "on-an-older-commit", "a-comment"],
)
def test_an_approval_that_does_not_count_leaves_the_merge_waiting(
    reviewed: dict[str, Any], review: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy("reviewed_by: person"))
    reviewed["reviews"]["nodes"] = [review]
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [waiting()])
    assert approvals.person_approval(reviewed) is None


def test_a_bots_approval_does_not_count(
    reviewed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "writer", lambda _login: True)
    reviewed["reviews"]["nodes"] = [approval("helper[bot]")]
    assert approvals.person_approval(reviewed) is None


@pytest.mark.parametrize(
    "written", ["reviewed_by: either", ""], ids=["either", "either-by-default"]
)
def test_either_passes_on_a_verifier_pass_alone_and_on_a_persons_approval_alone(
    reviewed: dict[str, Any], written: str, capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy(written))
    assert gate(capsys, "check", "merge", "7") == (0, ["PR #7: every proof holds"])
    reviewed["reviews"]["nodes"] = [approval()]
    assert gate(capsys, "check", "merge", "7") == (0, ["PR #7: every proof holds"])


def test_either_with_neither_is_refused(
    reviewed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy("reviewed_by: either"))
    reviewed["reviews"]["nodes"] = [approval(STRANGER)]
    assert gate(capsys, "check", "merge", "7") == (
        1,
        ["PR #7: no verifier review posted (approvals.py verdict)"],
    )


def test_verifier_does_not_take_a_persons_approval(
    reviewed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy("reviewed_by: verifier"))
    reviewed["reviews"]["nodes"] = [approval()]
    assert gate(capsys, "check", "merge", "7") == (
        1,
        ["PR #7: no verifier review posted (approvals.py verdict)"],
    )


def test_none_passes_with_neither_review(
    reviewed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy("reviewed_by: none"))
    reviewed["reviews"]["nodes"] = []
    assert gate(capsys, "check", "merge", "7") == (0, ["PR #7: every proof holds"])


@pytest.mark.parametrize("rule", ["person", "either"])
def test_a_persons_approval_on_the_head_is_the_levels_merge_go(
    reviewed: dict[str, Any], rule: str, capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy(f"merge: go, reviewed_by: {rule}"))
    reviewed["reviews"]["nodes"] = [approval()]
    assert approvals.go_waits(reviewed, [], policy(f"merge: go, reviewed_by: {rule}")) == []
    assert gate(capsys, "check", "merge", "7") == (0, ["PR #7: every proof holds"])


def test_without_the_approval_the_go_still_waits(
    reviewed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    written = policy("merge: go, reviewed_by: either")
    put_policy(Path(), written)
    code, lines = gate(capsys, "check", "merge", "7")
    assert code == approvals.WAITING
    assert [line for line in lines if "waits for an approver's go on its head" in line], lines


def test_a_verifier_level_takes_no_go_from_a_persons_approval(reviewed: dict[str, Any]) -> None:
    written = policy("merge: go, reviewed_by: verifier")
    put_policy(Path(), written)
    reviewed["reviews"]["nodes"] = [VERDICT, approval()]
    [line] = approvals.go_waits(reviewed, [], written)
    assert "waits for an approver's go on its head" in line


def test_a_value_off_the_list_is_refused(
    reviewed: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    put_policy(Path(), policy("reviewed_by: anyone"))
    code, _ = gate(capsys, "check", "merge", "7")
    assert code == 1
    assert "reviewed_by" in capsys.readouterr().err + "".join(_)


def test_person_land_waits_without_the_approval_and_lands_on_it(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "label", lambda *args, **kwargs: None)
    monkeypatch.setattr(approvals, "writer", lambda login: login == COLLEAGUE)
    (lands["work"] / ".gatekeeper.yml").write_text(policy("reviewed_by: person"))
    head = lands["open"](7, {"app.py": "app\n"})
    pr = lands["pulls"][7]
    pr["reviews"]["nodes"] = []
    code, lines = lands["land"]("7")
    assert code == approvals.WAITING, lines
    assert waiting(head) in lines
    assert lands["merged"]() == []
    pr["reviews"]["nodes"] = [approval(commit=head)]
    code, lines = lands["land"]("7")
    assert code == 0, lines
    assert lands["merged"]() == ["7"]


def test_person_on_a_raised_level_holds_only_the_changes_it_rates(reviewed: dict[str, Any]) -> None:
    """The level the change rates decides: `person` on `high`, raised by a `.github/**` path, and `either` below it."""
    written = loop_md(
        risk_rows(high="merge: gates, reviewed_by: person", high_when="paths: [.github/**]")
    )
    put_policy(Path(), written)
    reviewed["files"]["nodes"] = [{"path": ".github/ci.yml"}]
    assert approvals.review_gap(reviewed, [], written) == [waiting()]
    reviewed["files"]["nodes"] = [{"path": "app.py"}]
    assert approvals.review_gap(reviewed, [], written) == []


def test_person_asks_no_approval_of_an_exact_revert_or_a_bot_exempt_pr(
    reviewed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    written = policy("reviewed_by: person")
    put_policy(Path(), written)
    reviewed["reviews"]["nodes"] = []
    assert approvals.review_gap(reviewed, [], written) == [waiting()]
    assert (
        approvals.review_gap({**reviewed, "reverted": "an exact revert of #1"}, [], written) == []
    )
    monkeypatch.setattr(approvals, "exempt", lambda _pull, _loop: True)
    assert approvals.review_gap(reviewed, [], written) == []


def test_a_bot_typed_author_without_the_bot_suffix_does_not_count(
    reviewed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """GraphQL names an app's review author `renovate`, typed `Bot`, with no `[bot]` in the login."""
    monkeypatch.setattr(approvals, "writer", lambda _login: True)
    reviewed["reviews"]["nodes"] = [
        {**approval("renovate"), "author": {"login": "renovate", "__typename": "Bot"}}
    ]
    assert approvals.person_approval(reviewed) is None


def test_an_approval_its_reviewer_later_took_back_does_not_count(reviewed: dict[str, Any]) -> None:
    """A later CHANGES_REQUESTED by the same reviewer takes the approval back; a later comment doesn't."""
    taken_back = {**approval(), "state": "CHANGES_REQUESTED"}
    reviewed["reviews"]["nodes"] = [approval(), taken_back]
    assert approvals.person_approval(reviewed) is None
    reviewed["reviews"]["nodes"] = [approval(), {**approval(), "state": "COMMENTED"}]
    assert approvals.person_approval(reviewed) == COLLEAGUE
    reviewed["reviews"]["nodes"] = [taken_back, approval()]
    assert approvals.person_approval(reviewed) == COLLEAGUE


def test_the_pr_query_reads_each_review_authors_type() -> None:
    assert "author { __typename login } state body submittedAt" in approvals.github.PULL
