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
def test_commit_checks_newest(monkeypatch, newest_first, old, new) -> None:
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


def test_commit_checks_newest_without_a_start_is_the_higher_id() -> None:
    runs = [{"name": "check", "id": 2}, {"name": "check", "id": 1}]
    assert GITHUB.newest_runs(runs)["check"]["id"] == 2
