"""approvals.py: after a merge, each issue the PR links with `Implements` moves to the board's `Sign-off` column (#5139).

The board answers through board.py's GraphQL calls, stubbed by the `signoff_board` fixture.
"""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import (  # noqa: F401
    add,
    approvals,
    approved,
    board,
    lands,
    pull,
    put_policy,
)

BODY = "Closes #4\nPart of #5\nImplements #3\n"
SKIPPED = "note: PR #7 merged, but #3 was not moved to the board's `Sign-off` column: "


@pytest.fixture
def signoff_board(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A linked board whose Status columns are `columns`, with every issue on it unless in `off`; `set` collects each
    (issue, column) moved, `added` each issue put on the board, and `refused` is the stderr every gh call fails with."""
    state: dict[str, Any] = {
        "columns": ["Verify", "Sign-off", "Closed"],
        "linked": True,
        "off": set(),
        "refused": None,
        "set": [],
        "added": [],
    }

    def graphql(query: str, **values: Any) -> Any:
        if state["refused"]:
            raise subprocess.CalledProcessError(1, "gh", stderr=state["refused"])
        if query == board.LOOKUP:
            number = values["issue"]
            on = (
                []
                if number in state["off"]
                else [{"project": {"id": "P"}, "fieldValueByName": None}]
            )
            options = [{"id": f"o-{name}", "name": name} for name in state["columns"]]
            boards = [{"id": "P", "field": {"id": "F", "options": options}}]
            return {
                "repository": {
                    "issueOrPullRequest": {"id": f"N{number}", "projectItems": {"nodes": on}},
                    "projectsV2": {"nodes": boards if state["linked"] else []},
                }
            }
        if query == board.ADD:
            number = int(values["issue"][1:])
            state["added"].append(number)
            return {"addProjectV2ItemById": {"item": {"id": f"I{number}"}}}
        assert query == board.SET, query
        state["set"].append((int(values["item"][1:]), values["option"].removeprefix("o-")))
        return {}

    monkeypatch.setattr(board, "_graphql", graphql)
    monkeypatch.setattr(approvals, "board", lambda: board)
    monkeypatch.setattr(approvals, "project", lambda **_: (None, None))
    return state


def merged_pr(body: str = BODY) -> dict[str, Any]:
    return {**pull(), "body": body}


def test_only_an_implements_issue_moves_to_sign_off(
    signoff_board: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    approvals.implemented_to_signoff(merged_pr())
    assert signoff_board["set"] == [(3, "Sign-off")]
    assert capsys.readouterr().out == ""


def test_the_boards_own_name_for_sign_off_is_used(
    signoff_board: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    signoff_board["columns"] = ["In review"]
    tracker = "tracker:\n  board:\n    Sign-off: In review\n"
    monkeypatch.setattr(approvals, "project", lambda **_: (tracker, None))
    approvals.implemented_to_signoff(merged_pr())
    assert signoff_board["set"] == [(3, "In review")]


@pytest.mark.parametrize(
    ("broken", "why"),
    [
        ({"linked": False}, "no project board is linked to this repo"),
        ({"off": {3}}, "it is not on the board"),
        ({"columns": ["Verify"]}, "no column 'Sign-off': the board has Verify"),
        ({"refused": "gh: missing project scope\n"}, "gh: missing project scope"),
    ],
    ids=["no-board", "off-board", "no-column", "gh-refuses"],
)
def test_a_board_that_cannot_take_the_move_is_a_note(
    signoff_board: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
    broken: dict[str, Any],
    why: str,
) -> None:
    signoff_board.update(broken)
    approvals.implemented_to_signoff(merged_pr())
    assert (signoff_board["set"], signoff_board["added"]) == ([], [])
    assert capsys.readouterr().out.splitlines() == [SKIPPED + why]


def test_the_note_names_the_boards_own_column(
    signoff_board: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    signoff_board["off"] = {3}
    tracker = "tracker:\n  board:\n    Sign-off: In review\n"
    monkeypatch.setattr(approvals, "project", lambda **_: (tracker, None))
    approvals.implemented_to_signoff(merged_pr())
    assert capsys.readouterr().out.splitlines() == [
        "note: PR #7 merged, but #3 was not moved to the board's `In review` column: it is not on the board"
    ]


def test_where_github_refuses_graphql_it_is_a_note(
    signoff_board: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(approvals.github, "_rest_only", True)
    approvals.implemented_to_signoff(merged_pr())
    assert signoff_board["set"] == []
    assert capsys.readouterr().out.splitlines() == [SKIPPED + "GitHub refuses GraphQL here"]


@pytest.fixture
def implemented(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate reads the issue a PR body names as an approved one."""
    monkeypatch.setattr(
        approvals,
        "issues_of",
        lambda numbers: [approved(number, "area:web", "kind:bug") for number in numbers],
    )


def test_land_moves_the_implements_issue_after_it_merges(
    lands: dict[str, Any], signoff_board: dict[str, Any], implemented: None
) -> None:
    lands["open"](7, {"7.txt": "7\n"}, body="Implements #3\n\n## Evidence\n\nproof\n")
    code, lines = lands["land"]("7")
    assert (code, lands["merged"]()) == (0, ["7"]), lines
    assert signoff_board["set"] == [(3, "Sign-off")]


def test_land_succeeds_where_the_board_has_no_sign_off(
    lands: dict[str, Any], signoff_board: dict[str, Any], implemented: None
) -> None:
    signoff_board["columns"] = ["Verify"]
    lands["open"](7, {"7.txt": "7\n"}, body="Implements #3\n\n## Evidence\n\nproof\n")
    code, lines = lands["land"]("7")
    assert (code, lands["merged"]()) == (0, ["7"]), lines
    assert SKIPPED + "no column 'Sign-off': the board has Verify" in lines


def test_auto_land_moves_the_implements_issue(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    moved: list[int] = []
    monkeypatch.setattr(
        approvals, "implemented_to_signoff", lambda landed: moved.append(landed["number"])
    )
    monkeypatch.setattr(approvals.port("forge"), "merge", lambda *_: None)
    loop = lands["work"] / ".gatekeeper.yml"
    put_policy(lands["work"], add(loop.read_text(), "land", "auto_land: true\n"))
    lands["open"](7, {"7.txt": "7\n"})
    assert approvals.main(["auto-land", "7"]) == 0
    assert moved == [7]


@pytest.mark.parametrize("queue", ["merge_group", "mergify"])
def test_a_queue_merges_landed_comment_moves_the_implements_issue(
    monkeypatch: pytest.MonkeyPatch, queue: str
) -> None:
    moved: list[int] = []
    monkeypatch.setattr(
        approvals, "implemented_to_signoff", lambda landed: moved.append(landed["number"])
    )
    monkeypatch.setattr(approvals, "comment", lambda *_: None)
    monkeypatch.setattr(approvals, "commit_checks", lambda _commit: {})
    monkeypatch.setattr(approvals, "commit_tree", lambda _commit: "t" * 40)
    monkeypatch.setattr(approvals, "merged_pull", lambda _number: {"merge_commit_sha": "c" * 40})
    if queue == "mergify":
        approvals.mergify_landed(merged_pr())
    else:
        approvals.landed_comment(merged_pr(), {"beforeCommit": {"oid": "c" * 40}})
    assert moved == [7]
