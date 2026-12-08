"""#3868: in a repo with queue duty the PR-stall watch raises only a PR the loop owns: opened by the account running
the loop, or owned by a lead or worker of this setup. A teammate's PR is skipped, with one digest line. Logins are
fake: ``loop-bot`` runs the loop, ``teammate`` is anyone else."""

from pathlib import Path

import pytest
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import (
    GitHub,
    acts,
    comment,
    fleet,
    iso,
    omnigent_agent,
    relays,
    run,
)
from test_omnigent_supervise_3195 import LOOP_LOGIN, RepoGitHub, _pr, loop_account


def row(number: int, author: str, draft: bool = False) -> dict:
    return {**_pr(number, f"PR {number}"), "user": {"login": author}, "draft": draft}


def swept(monkeypatch: pytest.MonkeyPatch) -> list:
    """The ``only`` each PR-stall sweep was given, the real sweep kept otherwise."""
    real, given = omnigent_agent.pr_stalls, []

    def pr_stalls(repo, threshold, memo, now=None, carded=None, only=None):
        given.append(only)
        return real(repo, threshold, memo, now=now, carded=carded, only=only)

    monkeypatch.setattr(omnigent_agent, "pr_stalls", pr_stalls)
    return given


def test_pr_stall_in_a_duty_repo_raises_only_the_loops_prs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three stalled PRs: the loop's account opened #12, a teammate opened #13 for a lead of this setup, a teammate
    opened #14 alone. The first two raise a stall; #14 is not read."""
    registry, og = fleet(tmp_path)
    og.snaps["a"] = {"labels": {"omni.pr": "o/r#13", "omni.role": "lead"}}
    gh = RepoGitHub(monkeypatch)
    gh.pulls = [row(12, LOOP_LOGIN), row(13, "teammate"), row(14, "teammate")]
    read: list[int] = []
    monkeypatch.setattr(omnigent_agent, "loop_cards", lambda *a, **k: {})
    monkeypatch.setattr(
        omnigent_agent, "pr_facts", lambda repo, pr, *a, **k: read.append(pr["number"]) or {}
    )
    monkeypatch.setattr(
        omnigent_agent,
        "pr_stall",
        lambda facts, *a, **k: (0.0, "no move for 3h: a verdict without a go"),
    )
    run(og, registry, monkeypatch, 2)
    events = registry.with_suffix(".events.jsonl").read_text()
    assert "pr-stall:o/r#12" in events and "pr-stall:o/r#13" in events
    assert "pr-stall:o/r#14" not in events and 14 not in read and {12, 13} <= set(read)


def test_pr_stall_digest_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.pulls = [row(21, "teammate"), row(22, "dependabot[bot]"), row(23, "teammate", draft=True)]
    run(
        og,
        registry,
        monkeypatch,
        3,
        between=lambda p: p == 2 and gh.pulls.__setitem__(slice(None), []),
    )
    lines = [line for line in capsys.readouterr().err.splitlines() if "PR(s) skipped" in line]
    assert lines and len(lines) == 1, lines
    assert "o/r: 2 open PR(s) skipped, not the loop's: #21, #22" in lines[0]


@pytest.mark.parametrize("missing", ["module", "account"])
def test_pr_stall_without_the_loops_account_raises_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: str,
) -> None:
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    if missing == "module":
        monkeypatch.setattr(omnigent_agent, "_load_gatekeeper", lambda: None)
    else:
        loop_account(monkeypatch, None)
    gh.pulls = [row(31, LOOP_LOGIN)]
    given = swept(monkeypatch)
    monkeypatch.setattr(omnigent_agent, "pr_facts", lambda *a, **k: pytest.fail("a PR was read"))
    run(og, registry, monkeypatch, 2)
    # the sweep still runs, refusing every PR, so the queue watch keeps each PR's head (#3868)
    assert given and not any(only(gh.pulls[0]) for only in given)
    err = capsys.readouterr().err
    assert "o/r: no PR raised" in err and "PR(s) skipped" not in err
    assert ("gatekeeper package" if missing == "module" else "names none") in err
    assert "pr-stall:" not in registry.with_suffix(".events.jsonl").read_text()


def missing_account(monkeypatch: pytest.MonkeyPatch, missing: str | None) -> None:
    loop_account(monkeypatch, None if missing == "account" else LOOP_LOGIN)
    if missing == "module":
        monkeypatch.setattr(omnigent_agent, "_load_gatekeeper", lambda: None)


@pytest.mark.parametrize("missing", [None, "account", "module"])
@pytest.mark.parametrize("case", ["replaced head", "resolved conflict", "pushed after"])
def test_a_teammates_stale_dequeue_is_not_raised(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: str | None,
    case: str,
) -> None:
    """A teammate's PR is skipped for stalls, but its head, push time and mergeable state still reach the queue
    watch, with or without the loop's account: a dequeue that no longer holds is not raised."""
    registry, og = fleet(tmp_path)
    gh = GitHub(monkeypatch)
    missing_account(monkeypatch, missing)
    head = "b" * 40 if case == "replaced head" else "a" * 40
    gh.pulls = [{"number": 12, "draft": False, "head": {"sha": head}, "updated_at": iso(0)}]
    gh.pull[12] = {"mergeable": True, "mergeable_state": "clean"}
    if case != "pushed after":
        code = "CONFLICT_WITH_BASE_BRANCH" if case == "resolved conflict" else "CHECKS_FAILED"
        gh.comments.append(
            comment(
                100,
                12,
                jobs=(7,),
                code=code,
                head="aaaaaaa" if case == "replaced head" else "",
                queued_ago=3600,
            )
        )

    def between(poll: int) -> None:
        if poll == 1 and case == "pushed after":
            gh.pulls[0]["head"] = {"sha": "b" * 40}
            gh.comments.append(comment(100, 12, jobs=(7,)))

    monkeypatch.setattr(
        omnigent_agent, "pr_facts", lambda *a, **k: pytest.fail("a teammate's PR was read")
    )
    run(og, registry, monkeypatch, 4, between)
    out = capsys.readouterr().out
    assert not acts(og, "o/r#12") and not relays(og, 12)
    assert (
        "left the merge queue: CHECKS_FAILED" not in out
        and "left the merge queue: CONFLICT" not in out
    )


@pytest.mark.parametrize("missing", [None, "account", "module"])
def test_a_teammates_held_pr_stays_held(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    missing: str | None,
) -> None:
    registry, og = fleet(tmp_path)
    gh = GitHub(monkeypatch)
    missing_account(monkeypatch, missing)
    gh.pulls = [{**row(12, "teammate"), "labels": [{"name": omnigent_agent.HOLD_LABEL}]}]
    gh.comments.append(comment(100, 12, code="CHECKS_FAILED", jobs=(7,)))
    run(og, registry, monkeypatch, 4)
    assert "o/r#12 left the merge queue" not in capsys.readouterr().out


@pytest.mark.parametrize("failure", ["limit", "fail"])
def test_a_teammates_conflict_read_failing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: str,
) -> None:
    """A teammate's conflict dequeue reads the PR's mergeable state then. A rate limit leaves it for the next poll,
    which reads again; any other failure counts as not clean, so the dequeue is raised."""
    registry, og = fleet(tmp_path)
    gh = GitHub(monkeypatch)
    loop_account(monkeypatch, LOOP_LOGIN)
    gh.pulls = [row(12, "teammate")]
    gh.pull[12] = {"mergeable": True, "mergeable_state": "clean"}
    gh.comments.append(comment(100, 12, code="CONFLICT_WITH_BASE_BRANCH"))
    real, reads = omnigent_agent.rest_if_changed, []

    def read(path: str, *a, **k):
        if path == "repos/o/r/pulls/12":
            reads.append(path)
            if len(reads) == 1:
                raise (
                    omnigent_agent.RateLimited("limit", 0)
                    if failure == "limit"
                    else omnigent_agent.Fail("down")
                )
        return real(path, *a, **k)

    monkeypatch.setattr(omnigent_agent, "rest_if_changed", read)
    monkeypatch.setattr(omnigent_agent.RateLimited, "jittered", lambda self: 0)
    run(og, registry, monkeypatch, 4)
    assert ("o/r#12 left the merge queue: CONFLICT" in capsys.readouterr().out) == (
        failure == "fail"
    )
    assert len(reads) == (2 if failure == "limit" else 1)
