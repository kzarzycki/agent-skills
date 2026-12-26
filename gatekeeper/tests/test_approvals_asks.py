"""#5286: an open ask holds its item at the gate, and a recorded approval closes the asks it answers."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest
from approvals_harness import (
    approvals,
    issue,
    lands,  # noqa: F401
    specced,
)


class Store:
    """An adapter's asks behind `ask_py`: `asks` holds id -> (kind, ref, point)."""

    def __init__(self) -> None:
        self.asks: dict[str, tuple[str, str]] = {}
        self.calls: list[tuple[str, ...]] = []

    def ask_py(self, *args: str) -> Any:
        self.calls.append(args)
        if args[0] == "list":
            return [
                {"id": key, "kind": kind, "blocked_ref": ref, "question": "a private word"}
                for key, (kind, ref) in self.asks.items()
            ]
        if args[0] == "session":  # no runner's session
            return {"agent": False}
        ref = "#" + args[args.index("--ref") + 1]
        mine = {key: kind for key, (kind, at) in self.asks.items() if at.endswith(ref)}
        done = [key for key, kind in mine.items() if kind == "approval"]
        for key in done:
            del self.asks[key]
        return {"closed": [{"id": key} for key in done], "open": [k for k in mine if k not in done]}


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    fake = Store()
    monkeypatch.setattr(approvals, "ask_py", fake.ask_py)
    return fake


def test_an_open_ask_on_the_pr_holds_its_merge_until_it_closes(
    store: Store, lands: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    lands["open"](7, {"7.txt": "7\n"})
    repo = lands["pulls"][7]["baseRepository"]["nameWithOwner"]
    store.asks = {"q1": ("decision", f"{repo.upper()}#7"), "q2": ("decision", "other/repo#7")}
    assert approvals.main(["check", "merge", "7"]) == 1
    out = capsys.readouterr().out
    assert "#7 waits for the owner (open decision ask q1)" in out.splitlines()
    assert "q2" not in out and "private" not in out
    store.asks = {}
    approvals.ASKS.clear()
    code, lines = lands["land"]("7", "--only")
    assert code == 0, lines


def test_the_store_is_read_once_for_a_round(store: Store) -> None:
    assert approvals.asked([1], "o/r") == approvals.asked([2], "o/r") == []
    assert store.calls == [("list", "--adapter")]


def test_a_store_out_of_reach_holds_nothing_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.undo()
    monkeypatch.setattr(approvals, "ASKS", {})
    said = subprocess.CompletedProcess([], 1, "", "ask.py: the store is out of reach")
    monkeypatch.setattr(approvals.subprocess, "run", lambda *_a, **_k: said)
    assert approvals.asked([1], "o/r") == []
    assert "open asks not read (`ask.py list --adapter`): ask.py: the store is out of reach" in (
        capsys.readouterr().err
    )


@pytest.mark.parametrize("other", [False, True])
def test_an_approval_closes_its_ask_and_the_label_stays_for_another(
    store: Store, monkeypatch: pytest.MonkeyPatch, other: bool
) -> None:
    labels: list[tuple[int, str, bool]] = []
    monkeypatch.setattr(approvals, "issue_node", lambda _n: specced(1, "kind:bug", "needs-owner"))
    monkeypatch.setattr(approvals, "comment", lambda *_a: None)
    monkeypatch.setattr(approvals, "label", lambda *a, add: labels.append((*a, add)))
    monkeypatch.setattr(approvals, "spec_gate", lambda *_a: [])
    monkeypatch.setattr(approvals, "project", lambda: (None, None))
    store.asks = {"a": ("approval", "o/r#1")} | ({"q": ("decision", "o/r#1")} if other else {})
    assert approvals.approve("spec", 1) == 0
    assert "a" not in store.asks
    assert ((1, "needs-owner", False) in labels) is not other
    assert (1, "approved:spec", True) in labels


AUTO, OFF = "spec:\n  auto: true\n", "spec:\n  auto: [bug]\n"


@pytest.mark.parametrize(
    ("policy", "labels", "ready"),
    [
        (None, ("approved:spec",), True),
        (None, ("kind:bug",), False),
        (OFF, ("approved:spec",), True),
        (OFF, ("kind:enhancement",), False),
        (OFF, ("kind:bug",), True),
        (AUTO, ("kind:enhancement",), True),
        (AUTO, ("kind:enhancement", "needs-owner"), False),
        (AUTO, ("kind:enhancement", "loop:hold"), False),
    ],
)
def test_the_board_asks_the_gate_whether_a_spec_is_approved(
    monkeypatch: pytest.MonkeyPatch, policy: str | None, labels: tuple[str, ...], ready: bool
) -> None:
    node = {**issue(1, *labels), "author": {"login": "someone"}}
    monkeypatch.setattr(approvals, "issue_node", lambda _n: node)
    monkeypatch.setattr(approvals, "writer", lambda _login: True)
    monkeypatch.setattr(approvals, "project", lambda: approvals.split_policy(policy))
    why = approvals.spec_unapproved(1)
    assert (why is None) is ready, why
    assert ready or "approve spec 1" in why
