"""One head with several runs of a check: the one that started last decides (#4994)."""

import pytest
from approvals_harness import approvals

GITHUB = approvals.github


def run(id: int, conclusion: str) -> dict:
    started = f"2026-01-01T00:0{id}:00Z"
    return {
        "name": "check",
        "id": id,
        "status": "completed",
        "started_at": started,
        "conclusion": conclusion,
    }


@pytest.mark.parametrize("newest_first", [True, False])
@pytest.mark.parametrize("old, new", [("failure", "success"), ("success", "failure")])
def test_commit_checks_newest_start_wins_in_either_api_order(
    monkeypatch, newest_first, old, new
) -> None:
    runs = [run(1, old), run(2, new)]
    if newest_first:
        runs.reverse()
    monkeypatch.setattr(GITHUB, "rest_pages", lambda *_: runs)
    assert GITHUB.commit_checks("abc")["check"]["conclusion"] == new.upper()
    monkeypatch.setattr(
        GITHUB,
        "rest_if_changed",
        lambda path: (True, {"check_runs": runs} if "check-runs" in path else {}),
    )
    assert approvals.ci_state("abc", {"check"}) == (("check", new),)


@pytest.mark.parametrize(
    "start, id",
    [
        ("2026-01-02T00:00:00Z", 1),  # a later start beats a higher id
        ("2026-01-01T00:00:00Z", 3),  # a tie
        (None, 3),  # no start
    ],
)
@pytest.mark.parametrize("newest_first", [True, False])
def test_commit_checks_newest_in_every_reader(monkeypatch, newest_first, start, id) -> None:
    old = run(2, "success") | {"started_at": "2026-01-01T00:00:00Z"}
    new = run(id, "failure") | {"started_at": start}
    runs = [new, old] if newest_first else [old, new]
    monkeypatch.setattr(GITHUB, "rest_pages", lambda path, *_: runs if "check-runs" in path else [])
    assert GITHUB.commit_checks("abc")["check"]["conclusion"] == "FAILURE"
    nodes, _ = GITHUB.read_runs("abc")
    rollup = {"statusCheckRollup": {"contexts": {"nodes": nodes}}}
    pull = {"timelineItems": {"nodes": []}, "commits": {"nodes": [{"commit": rollup}]}}
    assert approvals.head_checks(pull, {"check"})[0] == [("check", "FAILURE")]


def test_commit_checks_newest_rollup_query_asks_for_the_run_id() -> None:
    assert "on CheckRun { databaseId " in GITHUB.PULL
