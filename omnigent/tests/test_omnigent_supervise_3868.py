"""#3868: in a repo with queue duty the PR-stall watch raises only a PR the loop owns: opened by the account running
the loop, or owned by a lead or worker of this setup. A teammate's PR is skipped, with one digest line. Logins are
fake: ``loop-bot`` runs the loop, ``teammate`` is anyone else."""

from pathlib import Path

import pytest
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import fleet, omnigent_agent, run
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
    run(og, registry, monkeypatch, 2)
    assert given == []
    err = capsys.readouterr().err
    assert "o/r: open PRs not read" in err
    assert ("gatekeeper package" if missing == "module" else "names none") in err
