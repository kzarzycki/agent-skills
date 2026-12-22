"""omnigent_agent.py's client calls: paged listings, the PR label, a send's delivery mode, a rate limit's wait. What the
retired supervisor's tests held of these (#4290)."""

import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_omnigent_agent import omnigent_agent


def test_the_hold_label_name_is_the_one_the_queue_rule_drops() -> None:
    assert omnigent_agent.HOLD_LABEL == "loop:hold"


def test_an_empty_bucket_is_read_once_until_its_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1_000_000.0]
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: now[0])
    reads = []

    def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        reads.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="0 1000600")  # empty until 600 s on

    monkeypatch.setattr(omnigent_agent.subprocess, "run", run)
    refused = "API rate limit exceeded (HTTP 403)"
    assert omnigent_agent.rate_wait(refused) == 601.0
    now[0] += 100
    assert omnigent_agent.rate_wait(refused) == 501.0
    assert len(reads) == 1  # the second refusal is answered from the first read
    assert omnigent_agent.rate_wait("GraphQL: API rate limit exceeded (HTTP 403)") == 501.0
    assert len(reads) == 2  # the GraphQL bucket is its own: read once
    assert omnigent_agent.rate_wait("GraphQL: API rate limit exceeded (HTTP 403)") == 501.0
    assert len(reads) == 2
    now[0] += 600  # past the reset: a refusal now is read again
    omnigent_agent.rate_wait(refused)
    assert len(reads) == 3


def test_the_listing_is_read_in_every_page() -> None:
    """The listing a lookup counts from pages on ``after`` while ``has_more``, so a followed session on page 2 counts."""
    pages = {
        "": {
            "data": [{"id": "x", "pending_elicitations_count": 0}],
            "has_more": True,
            "last_id": "x",
        },
        "x": {"data": [{"id": "cos", "pending_elicitations_count": 1}], "has_more": False},
    }
    og = omnigent_agent.Omnigent.__new__(omnigent_agent.Omnigent)
    og.call = lambda method, path, body=None, **kw: pages[path.partition("&after=")[2]]  # type: ignore[method-assign]
    assert [r["id"] for r in og.listing()] == ["x", "cos"]


def test_own_pr_adds_to_the_label_list_and_every_reader_takes_it() -> None:
    """`own-pr` appends once; the readers of the label (the PR list, the reap hold, the twin check) take the list."""
    labelled = {"omni.pr": "o/r#12"}

    class Og:
        def info(self, sid):
            return {"labels": dict(labelled)}

        def label(self, sid, labels):
            labelled.update(labels)

    assert omnigent_agent.own_pr(Og(), "a", ["o/r#13", "o/r#14"]) == "a: owns o/r#13, o/r#14"
    assert labelled["omni.pr"] == "o/r#12,o/r#13,o/r#14"  # two refs, one write: none lost
    assert omnigent_agent.own_pr(Og(), "a", ["o/r#13"]) == "a: already owns o/r#13"
    assert labelled["omni.pr"] == "o/r#12,o/r#13,o/r#14"
    assert omnigent_agent.pr_labels(labelled["omni.pr"]) == [("o/r", 12), ("o/r", 13), ("o/r", 14)]
    with pytest.raises(omnigent_agent.Fail):
        omnigent_agent.own_pr(Og(), "a", ["13"])


def test_omnigent_send_delivery_queue_on_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#4327: Omnigent.send forwards optional delivery='queue_on_idle' and omits it when unset."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text("host:\n  host_id: test-host\n")
    monkeypatch.setattr(omnigent_agent, "CONFIG", cfg)
    posted: list[tuple[str, str, dict]] = []
    og = omnigent_agent.Omnigent("https://example.invalid")
    monkeypatch.setattr(
        og,
        "call",
        lambda method, path, body=None, **kw: posted.append((method, path, body)) or {},
    )

    og.send("sid-1", "default msg")
    assert "delivery" not in posted[-1][2]["data"]

    og.send("sid-1", "queued msg", delivery="queue_on_idle")
    assert posted[-1][2]["data"]["delivery"] == "queue_on_idle"

    og.delivery = "queue_on_idle"
    og.send("sid-1", "inherited msg")
    assert posted[-1][2]["data"]["delivery"] == "queue_on_idle"

    with pytest.raises(omnigent_agent.Fail, match="unknown delivery mode"):
        og.send("sid-1", "bad", delivery="invalid_mode")
