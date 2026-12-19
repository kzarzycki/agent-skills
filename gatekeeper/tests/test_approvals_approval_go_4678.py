"""approvals.py: a `merge: approval` level takes an approver's go on the head (#4678). `approve merge <pr> --head <sha>`
records it, into any branch; `check merge` and `land` wait without it, and neither a go on an older head nor the
`approved:merge` label passes. No question card is read or recorded."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (
    GITHUB_RULE,
    HEAD,
    add,
    approvals,
    lands,  # noqa: F401
    note,
    put_policy,
    status,
)
from test_approvals import LOW, OWNER_RECORD, gate, landing  # noqa: F401

CRITICAL = add(GITHUB_RULE, "risk", "critical_paths:\n  - src/orders/**\n")
NEWER = "c" * 40


def held(head: str = HEAD) -> str:
    return (
        f"PR #7 waits for an approver's go on its head (`approve merge 7 --head {head}`; `approved:merge` is no go),"
        " since it touches `src/orders/place.py`, which `risk.critical_paths` names (`src/orders/**`), so only an"
        " approver approves its merge"
    )


@pytest.fixture
def critical(landing: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The landing checkout with `risk.critical_paths`, a PR touching a listed path whose verifier says low; each comment
    and label lands on the PR, as GitHub reads it back."""
    put_policy(Path(), CRITICAL)
    landing["pull"]["files"]["nodes"] = [{"path": "src/orders/place.py"}]
    landing["pull"]["reviews"]["nodes"] = [LOW]
    landing["posted"] = []

    def comment(number: int, body: str) -> None:
        landing["posted"].append((number, approvals.machine(body)))
        landing["pull"]["comments"]["nodes"].append(note(body))

    def label(number: int, name: str, add: bool) -> None:
        nodes = landing["pull"]["labels"]["nodes"]
        nodes[:] = [n for n in nodes if n["name"] != name] + [{"name": name}] * add

    monkeypatch.setattr(approvals, "comment", comment)
    monkeypatch.setattr(approvals, "label", label)
    return landing


def test_an_approvers_go_on_the_head_passes_check_merge_and_it_waits_without_one(
    critical: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [held()])
    assert gate(capsys, "approve", "merge", "7", "--head", HEAD) == (
        0,
        [f"PR #7: the approver's go is on {HEAD}"],
    )
    # the record carries the go alone: no question, no card
    assert critical["posted"][-1] == (7, OWNER_RECORD)
    assert [(s["context"], s["state"]) for s in hub[HEAD]] == [("owner", "success")]
    assert gate(capsys, "check", "merge", "7") == (0, [f"PR #7: the go on {HEAD} is an approver's"])


def test_a_go_on_an_older_head_does_not_pass(
    critical: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert gate(capsys, "approve", "merge", "7", "--head", HEAD)[0] == 0
    critical["pull"]["headRefOid"] = NEWER
    critical["pull"]["reviews"]["nodes"] = [{**LOW, "commit": {"oid": NEWER}}]
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [held(NEWER)])


def test_the_merge_label_alone_does_not_pass(
    critical: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    critical["pull"]["labels"]["nodes"].append({"name": "approved:merge"})
    assert gate(capsys, "check", "merge", "7") == (approvals.WAITING, [held()])


def test_into_a_feature_branch_the_go_on_the_head_passes_and_the_label_alone_does_not(
    critical: dict[str, Any], hub: dict[str, list[dict[str, Any]]]
) -> None:
    pull = {**critical["pull"], "baseRefName": "stream"}
    pull["labels"] = {"nodes": [{"name": "approved:merge"}]}
    assert approvals.owner_waits(pull, [], CRITICAL) == [held()]
    pull["comments"]["nodes"].append(note(OWNER_RECORD))
    hub[HEAD] = [status("owner", f"The approver's go on {HEAD[:12]}")]
    assert approvals.owner_waits(pull, [], CRITICAL) == []


def test_land_waits_without_the_go_and_lands_on_an_approvers_go_on_the_head(
    lands: dict[str, Any], hub: dict[str, list[dict[str, Any]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "label", lambda *args, **kwargs: None)
    (lands["work"] / ".gatekeeper.yml").write_text(CRITICAL)
    head = lands["open"](7, {"src/orders/place.py": "orders\n"})
    pr = lands["pulls"][7]
    pr["files"] = {"nodes": [{"path": "src/orders/place.py"}]}
    pr["reviews"]["nodes"] = [{**LOW, "commit": {"oid": head}}]
    code, lines = lands["land"]("7")
    assert code == approvals.WAITING, lines
    assert held(head) in lines
    assert lands["merged"]() == []
    pr["comments"]["nodes"].append(note(OWNER_RECORD.replace(HEAD, head)))
    hub[head] = [status("owner", f"The approver's go on {head[:12]}")]
    code, lines = lands["land"]("7")
    assert code == 0, lines
    assert f"PR #7: the go on {head} is an approver's" in lines
    assert lands["merged"]() == ["7"]
