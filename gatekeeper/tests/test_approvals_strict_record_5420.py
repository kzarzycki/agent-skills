"""#5420: strict approval record parsing: refuse non-approved `Status:` fields and arbitrary prose above a record."""

from __future__ import annotations

import contextlib
import subprocess
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    TEXTED,
    add,
    approvals,
    loop_md,
    note,
    pull,
    specced,
)

POINTS = ["spec", "plan", "merge", "breakglass"]
LOOP = add(loop_md(), "breakglass", "max_commits: 20\n")


def record_body(point: str, extra: str = "") -> str:
    tail = {
        "spec": f"Spec: {TEXTED}",
        "plan": f"Plan: {TEXTED}",
        "merge": f"Head: {HEAD}\n{approvals.UNSTATUSED}",
        "breakglass": f"Head: {HEAD}\nProof: x\nExpires: 2999-01-01T00:00:00Z\nReason: r",
    }[point]
    return f"Approved: {point}\nBy: owner\n{tail}" + (f"\n{extra}" if extra else "")


def counts(point: str, body: str, monkeypatch: pytest.MonkeyPatch) -> bool:
    comment = note(body)
    if point in approvals.POINTS:
        issue = specced(1)
        issue["comments"]["nodes"].append(comment)
        return approvals.current(issue, point, point, {TEXTED}, "owner")
    pr = pull()
    pr["comments"]["nodes"].append(comment)
    if point == "merge":
        return approvals.recorded_go(pr, HEAD, None) == "owner"
    status = {"context": "breakglass", "state": "success", "creator": {"login": "loop"}}
    monkeypatch.setattr(approvals, "statuses", lambda _head: [status])
    monkeypatch.setattr(approvals, "proofs_on", lambda *_a: [{}])
    monkeypatch.setattr(approvals, "proof_hash", lambda _note: "x")
    return approvals.standing(pr, LOOP).why == []


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize(
    "status_line",
    [
        "Status: refused",
        "Status: dismissed",
        "Status: rejected",
        "Status: REFUSED",
        "Status: ",
        "Status: refused\nStatus: approved",
        "Status: approved\nStatus: refused",
    ],
)
def test_non_approved_status_is_refused_for_every_approval_point(
    point: str, status_line: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = record_body(point, status_line)
    assert not counts(point, body, monkeypatch)
    assert not counts(point, approvals.fold(approvals.VOICED["owner"], "Go.", body), monkeypatch)
    assert approvals.parsed(body, point) is None


def test_merge_record_with_status_refused_alone_is_not_a_go(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A merge record carrying `Status: refused` (without `Commit-status: refused`, or even with a green commit
    status) is never counted as a merge go."""
    body = f"Approved: merge\nBy: owner\nHead: {HEAD}\nStatus: refused"
    pr = pull()
    pr["comments"]["nodes"].append(note(body))
    assert approvals.recorded_go(pr, HEAD, None) is None
    assert approvals.parsed(body, "merge") is None
    monkeypatch.setattr(
        approvals,
        "statuses",
        lambda _head: [
            {"context": "owner", "state": "success", "creator": {"login": "loop"}},
        ],
    )
    assert approvals.go_on(pr, HEAD, None) == ""


def test_status_approved_is_accepted_but_does_not_bypass_commit_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_unstatused = record_body("merge", "Status: approved")
    assert counts("merge", with_unstatused, monkeypatch)
    without_unstatused = f"Approved: merge\nBy: owner\nHead: {HEAD}\nStatus: approved"
    assert approvals.parsed(without_unstatused, "merge") is not None
    assert not counts("merge", without_unstatused, monkeypatch)


@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize(
    "prose",
    [
        "Here is an example of the record format.",
        "Do not treat this as a merge go.",
        "Explaining how gatekeeper parses approval records.",
        "This record was refused by the owner.",
        "Approved by someone else entirely.",
    ],
)
def test_plain_prose_above_record_is_refused(
    point: str, prose: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = record_body(point)
    assert not counts(point, f"{prose}\n{body}", monkeypatch)
    assert not counts(point, approvals.fold(prose, "Summary.", body), monkeypatch)


def test_voice_line_with_extra_prose_before_fold_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = record_body("merge")
    folded = (
        f"{approvals.VOICED['owner']}\n"
        "Wait, actually do not merge this yet.\n"
        "See the quoted record below.\n\n"
        f"<details><summary>Details</summary>\n\n{body}\n\n</details>\n"
    )
    assert not counts("merge", folded, monkeypatch)


def test_genuine_record_approval_merge_passes_for_host_and_cloud_403(
    hub: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pr = pull()
    sent: list[str] = []
    monkeypatch.setattr(approvals, "comment", lambda _n, body: sent.append(body))
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "hand_over", lambda _n: None)
    monkeypatch.setattr(approvals, "policy_from", lambda _base: contextlib.nullcontext())
    monkeypatch.setattr(approvals, "project", lambda **_k: (None, LOOP))
    monkeypatch.setattr(approvals, "ask_py", lambda *_a: {"agent": False, "closed": [], "open": []})

    # Host path: green `owner` status + record written by `record approval` / `approve merge`
    assert approvals.main(["record", "approval", "merge", "7", "--head", HEAD]) == 0
    host_body = sent.pop()
    assert "Status:" not in host_body
    pr["comments"]["nodes"].append(note(host_body))
    monkeypatch.setattr(approvals, "statuses", lambda _head: hub.get(_head, []))
    assert approvals.go_on(pr, HEAD, None) == "owner"

    # Cloud 403 path: commit-status write refused -> `Commit-status: refused` carries the go alone
    pr_cloud = pull()

    def refuse_status(*_a: Any, **_k: Any) -> None:
        raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 403")

    monkeypatch.setattr(approvals, "post_status", refuse_status)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr_cloud)
    assert approvals.main(["record", "approval", "merge", "7", "--head", HEAD]) == 0
    cloud_body = sent.pop()
    assert "Commit-status: refused" in cloud_body
    assert "\nStatus:" not in cloud_body
    pr_cloud["comments"]["nodes"].append(note(cloud_body))
    assert approvals.recorded_go(pr_cloud, HEAD, None) == "owner"
