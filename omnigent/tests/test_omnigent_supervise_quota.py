"""#3939: the supervisor spends little of its account's REST bucket: a PR a wait names is read through ETags, so an unchanged
one costs a free 304; an empty bucket is read once until its reset; and PR reads slow down while the bucket is low.
A fake GitHub answers as the real one does, through the real gh()."""

import json
import subprocess
from typing import Any

import pytest
from test_omnigent_agent import omnigent_agent as oa

PULL = {"state": "open", "head": {"sha": "abc", "ref": "feat"}, "base": {"ref": "main"}}
ISSUE = {"state": "open"}
QUOTA = "X-RateLimit-Limit: 5000\nX-RateLimit-Remaining: {left}\n"


class Hub:
    """GitHub's resources by path: `spent` counts the 200s, `free` the 304s, each answer sending `left` calls left."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, left: int = 4000) -> None:
        self.spent = self.free = 0
        self.left = left
        self.bodies = {"repos/o/r/pulls/7": PULL, "repos/o/r/issues/9": ISSUE}
        monkeypatch.setattr(oa, "ETAGS", {})
        monkeypatch.setattr(oa.subprocess, "run", self.run)

    def run(self, cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        assert cmd[:3] == ["gh", "api", "-i"], cmd  # an ETag read, never a plain one
        tag = f'"v{cmd[-1]}"'
        head = QUOTA.format(left=self.left)
        if f"If-None-Match: {tag}" in cmd:
            self.free += 1
            raise subprocess.CalledProcessError(
                1, cmd, output=f"HTTP/2.0 304 Not Modified\n{head}\n", stderr="gh: HTTP 304"
            )
        self.spent += 1
        body = json.dumps(self.bodies[cmd[-1]])
        return subprocess.CompletedProcess(
            cmd, 0, stdout=f"HTTP/2.0 200 OK\nEtag: {tag}\n{head}\n{body}"
        )


def test_reads_of_an_unchanged_pr_cost_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = Hub(monkeypatch)
    infos = [oa.pr_info(7, "o/r") for _ in range(5)]
    assert infos == [{"state": "open", "branch": "feat", "sha": "abc", "base": "main"}] * 5
    assert (hub.spent, hub.free) == (1, 4)


def test_a_held_sessions_issue_reads_cost_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = Hub(monkeypatch)
    assert [oa.pr_hold("o/r", 9) for _ in range(3)] == ["o/r#9 is open"] * 3
    assert (hub.spent, hub.free) == (1, 2)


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
    Hub(monkeypatch, left)
    oa.pr_info(7, "o/r")  # a 200's headers
    assert oa.pr_poll_seconds() == oa.PR_POLL_SECONDS * every
    oa.pr_info(7, "o/r")  # a 304's headers
    assert oa.pr_poll_seconds() == oa.PR_POLL_SECONDS * every
