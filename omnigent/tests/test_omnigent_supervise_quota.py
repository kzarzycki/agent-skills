"""#3939: the supervisor spends little of its account's GitHub quota: every PR its leads' waits name in a repository is
read in one GraphQL call a poll, an empty bucket is read once until its reset, and PR reads slow down while the
GraphQL bucket is low. A fake GitHub answers as the real one does, through the real gh()."""

import itertools
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_omnigent_agent import Leads, ending, follows, skewed, supervised, told
from test_omnigent_agent import omnigent_agent as oa

QUOTA = "X-Ratelimit-Limit: 5000\nX-Ratelimit-Remaining: {left}\nX-Ratelimit-Resource: graphql\n"


class Hub:
    """GitHub's GraphQL endpoint over the open PRs in ``heads`` (number -> head branch): ``calls`` holds the PR numbers
    of each call; a number that is no PR fails the call, as GitHub's NOT_FOUND does, with the others' data printed."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, heads: dict[int, str], left: int = 4000
    ) -> None:
        self.heads, self.left, self.calls = heads, left, []
        self.real = oa.subprocess.run
        monkeypatch.setattr(oa.subprocess, "run", self.run)

    def run(self, cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        if cmd[0] != "gh":
            return self.real(cmd, **kw)  # git reads of the test's own checkout
        assert cmd[:4] == ["gh", "api", "-i", "graphql"], cmd
        asked = [int(n) for n in re.findall(r"pullRequest\(number:(\d+)\)", cmd[5])]
        self.calls.append(set(asked))
        nodes = {
            f"n{n}": {
                "state": "OPEN",
                "headRefName": self.heads[n],
                "headRefOid": f"s{n}",
                "baseRefName": "main",
            }
            if n in self.heads
            else None
            for n in asked
        }
        missing = [n for n in asked if n not in self.heads]
        body = {"data": {"repository": nodes}}
        if missing:
            body["errors"] = [
                {
                    "type": "NOT_FOUND",
                    "message": f"Could not resolve to a PullRequest with the number of {n}.",
                }
                for n in missing
            ]
        head = f"HTTP/2.0 200 OK\n{QUOTA.format(left=self.left)}\n".replace("\n", "\r\n")
        out = head + json.dumps(body)  # gh -i prints CRLF headers, a blank line, then the body
        if missing:
            raise subprocess.CalledProcessError(
                1, cmd, output=out, stderr=body["errors"][0]["message"]
            )
        return subprocess.CompletedProcess(cmd, 0, stdout=out)


def test_one_call_reads_every_pr_and_a_number_that_is_no_pr_leaves_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hub = Hub(monkeypatch, {7: "feat", 8: "fix"})
    assert oa.pr_infos({7, 8, 9}, "o/r") == {
        7: {"state": "open", "branch": "feat", "sha": "s7", "base": "main"},
        8: {"state": "open", "branch": "fix", "sha": "s8", "base": "main"},
    }
    assert hub.calls == [{7, 8, 9}]


def test_a_sweep_reads_all_of_a_repositorys_waited_prs_in_one_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hub = Hub(monkeypatch, {12: "feat", 13: "feat2", 14: "feat3"})
    monkeypatch.setattr(oa, "pr_settled", lambda pr, repo="": (0, f"PR #{pr} is draft", "s1"))
    monkeypatch.setattr(oa, "required_pending", lambda info, repo="": False)
    offset = skewed(monkeypatch)
    calls_at: list[int] = []

    def between(poll: int) -> None:
        calls_at.append(len(hub.calls))
        offset[0] += oa.PR_POLL_SECONDS + 1  # each poll finds every PR's read stale

    # three leads, each waiting on its own PR: one wait set would stop at its first live member
    og = Leads(
        **{
            sid: [told("brief", 4000), ending(f"STILL WORKING: waiting on #{pr}", 1500)]
            for sid, pr in (("a", 12), ("b", 13), ("c", 14))
        }
    )
    og.snaps = {sid: {"status": "running"} for sid in "abc"}
    supervised(
        og,
        follows(tmp_path, "a", "b", "c"),
        monkeypatch,
        4,
        between,
        notify="cos",
        console=True,
        fyi="post",
    )
    calls_at.append(len(hub.calls))
    per_poll = [b - a for a, b in itertools.pairwise(calls_at)]
    # the first poll learns the waits one by one; every poll after it reads all three in one call
    assert per_poll and all(n == 1 for n in per_poll), (per_poll, hub.calls)
    assert hub.calls[-1] == {12, 13, 14}


def test_an_empty_bucket_is_read_once_until_its_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1_000_000.0]
    monkeypatch.setattr(oa.time, "time", lambda: now[0])
    reads = []

    def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        reads.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=f"0 {int(now[0]) + 600}")

    monkeypatch.setattr(oa.subprocess, "run", run)
    refused = "API rate limit exceeded (HTTP 403)"
    assert oa.rate_wait(refused) == 601.0
    now[0] += 100
    assert oa.rate_wait(refused) == 501.0
    assert len(reads) == 1  # the second refusal is answered from the first read
    now[0] += 600  # past the reset: a refusal now is read again
    oa.rate_wait(refused)
    assert len(reads) == 2


@pytest.mark.parametrize(
    ("left", "every"), [(4000, 1), (500, 1), (499, oa.LOW_QUOTA_POLL), (0, oa.LOW_QUOTA_POLL)]
)
def test_pr_reads_slow_down_while_the_bucket_is_low(
    monkeypatch: pytest.MonkeyPatch, left: int, every: int
) -> None:
    assert oa.pr_poll_seconds() == oa.PR_POLL_SECONDS  # no answer yet: not low
    Hub(monkeypatch, {7: "feat"}, left)
    oa.pr_infos({7}, "o/r")
    assert oa.pr_poll_seconds() == oa.PR_POLL_SECONDS * every
    Hub(monkeypatch, {}, left)
    assert oa.pr_infos({7}, "o/r") == {}  # a failed call (no PR 7): its headers count too
    assert oa.pr_poll_seconds() == oa.PR_POLL_SECONDS * every
