"""The guard that keeps approvals tool-agnostic (#5774): every approval path (spec, plan, merge, a one-way merge and
break-glass) is recorded and then counted by the gate with the gatekeeper package alone, no Omnigent and no ask store
adapter anywhere, and with no card, question or message id. A path that starts to ask for one fails here.

The package is copied out of this repo, whose tree holds an adapter, and `ask.py` runs for real, so what the gate reads
of a card is what a contributor with no runner gets."""

from __future__ import annotations

import contextlib
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    REPOSITORY,
    TRACKER,
    add,
    judging,
    loop_md,
    note,
    pull,
    specced,
    status,
)

RISK = """risk:
  levels:
    - name: low
    - {name: high, label: "risk:high", when: {verifier: true}, merge: go}
    - {name: critical, label: "risk:critical", merge: approval}
"""
POLICY = add(
    loop_md("spec:\n  auto: false\nplan:\n  always: true\n" + RISK) + TRACKER,
    "breakglass",
    "max_commits: 20\n",
)
PATHS = ("spec", "plan", "merge", "one-way", "breakglass")
QUESTION = "Delete the archived rows for good?"


@pytest.fixture(scope="module")
def alone(tmp_path_factory: pytest.TempPathFactory) -> ModuleType:
    """gatekeeper.py of a copy of the package with no other package beside it."""
    pack = tmp_path_factory.mktemp("alone") / "gatekeeper"
    shutil.copytree(REPOSITORY / "gatekeeper", pack, ignore=shutil.ignore_patterns("tests"))
    script = pack / "skills/gatekeeper/scripts/gatekeeper.py"
    spec = importlib.util.spec_from_file_location("gatekeeper_alone_5774", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def forge(
    alone: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, dict[str, Any]]:
    """Issue #1 and PR #7, each comment and status kept as the module posts it, by a person who can write; a home and
    an environment in which no runner is named."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for name in list(os.environ):
        if name.startswith("OMNIGENT") or name in (*alone.AGENT_ENVS, "LOOP_SESSION_URL"):
            monkeypatch.delenv(name)
    issue = specced(1, "kind:bug")
    issue["comments"]["nodes"].append(note("## Plan\n\nthe plan"))
    items = {"1": issue, "7": pull(body="## Evidence\n\nran\n\n**Door:** two-way\n")}
    marks: dict[str, list[dict[str, Any]]] = {}

    def comment(number: int, body: str) -> str:
        items[str(number)]["comments"]["nodes"].append(note(body))
        return "https://example.test/c"

    def label(number: int, name: str, add: bool) -> None:
        labels = items[str(number)]["labels"]["nodes"]
        labels[:] = [one for one in labels if one["name"] != name] + [{"name": name}] * add

    def post_status(head: str, context: str, said: str, state: str = "success") -> None:
        marks.setdefault(head, []).insert(0, status(context, said, state=state))

    for name, fake in {
        "comment": comment,
        "label": label,
        "post_status": post_status,
        "statuses": lambda head: marks.get(head, []),
        "issue_node": lambda _n: items["1"],
        "pull_request": lambda _n: items["7"],
        "viewer": lambda: "octocat",
        "writer": lambda login: login in ("octocat", "loop"),
        "minimize": lambda _id: None,
        "repo_settings": lambda: {"private": False},
        "comments_holding": lambda _text: pytest.fail("no id is named, so none is looked up"),
        "hand_over": lambda _n: None,
        "project": lambda **_k: (TRACKER, alone.Policy(POLICY)),
        "readable_policy": lambda *_a: None,
        "policy_from": lambda _base: contextlib.nullcontext(),
        "approval_asks_closed": lambda _n, _point: False,
        "pack_behind": lambda _script: None,
        "merged_high": lambda _branch, _tags: [],
        "breakglass_verify": lambda *_a: alone.Proved([], []),
    }.items():
        monkeypatch.setattr(alone, name, fake)
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / ".gatekeeper.yml").write_text(POLICY)
    monkeypatch.chdir(work)
    return items


def recorded(alone: ModuleType, items: dict[str, Any], path: str, *more: str) -> tuple[int, str]:
    """`approve` on `path`, as its docs say it, with no id: its exit code and the record it posted."""
    point, number, argv = (path, "1", []) if path in ("spec", "plan") else (path, "7", [])
    if path == "one-way":
        point = "merge"
        items["7"]["body"] = items["7"]["body"].replace("two-way", "one-way")
    elif path == "merge":  # the ordinary go, which a low-risk change is never asked
        items["7"]["reviews"]["nodes"].append(judging("high — drops a check"))
    elif path == "breakglass":
        argv = ["--reason", "the suite is down"]
        items["7"]["comments"]["nodes"].append(note(f"Break-glass proof\nHead: {HEAD}\n"))
    argv += ["--head", HEAD] if number == "7" else []
    before = len(items[number]["comments"]["nodes"])
    code = alone.main(["approve", point, number, *argv, *more])
    return code, "".join(n["body"] for n in items[number]["comments"]["nodes"][before:])


def held(alone: ModuleType, items: dict[str, Any], path: str) -> list[str]:
    """What the gate still waits for on `path`, read by the function `check` and `land` read it with."""
    loop = alone.Policy(POLICY)
    if path in ("spec", "plan"):
        issue = items["1"]
        holder = issue if path == "spec" else alone.headed(issue, "## Plan")
        return alone.approvals("#1", issue, path, holder)
    if path == "breakglass":
        return alone.standing(items["7"], loop).why
    return alone.go_waits(items["7"], [], loop)


def test_no_adapter_answers_here(alone: ModuleType, forge: dict[str, Any]) -> None:
    """The guard's own ground: `ask.py` runs, and holds no card."""
    assert alone.ask_py("card", "question_1") == {"status": "unchecked"}
    assert alone.ask_py("session") == {"agent": False}


@pytest.mark.parametrize("session", [True, False], ids=["agent-session", "terminal"])
@pytest.mark.parametrize("path", PATHS)
def test_every_approval_path_takes_the_persons_answer_with_no_id(
    path: str,
    session: bool,
    alone: ModuleType,
    forge: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if session:
        monkeypatch.setenv("CLAUDECODE", "1")
    code, record = recorded(
        alone, forge, path, "--question", QUESTION, "--answer", "Yes, go ahead."
    )
    said = capsys.readouterr()
    assert code == 0, said.out + said.err
    assert held(alone, forge, path) == []
    assert f"Question: {QUESTION}\nAnswer: Yes, go ahead.\nAnswered-by: octocat\n" in record
    assert "card" not in (record + said.out).lower()


@pytest.mark.parametrize("path", PATHS)
def test_an_option_clicked_in_any_tool_approves_with_no_card_id(
    path: str, alone: ModuleType, forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clicked option is the person's answer as its label reads, whichever tool showed it."""
    monkeypatch.setenv("CODEX_CI", "1")
    code, record = recorded(
        alone, forge, path, "--question", QUESTION, "--answer", "Approve (recommended)"
    )
    assert code == 0 and held(alone, forge, path) == []
    assert "Given: answer, given in a session, unverified\n" in record


@pytest.mark.parametrize("path", PATHS)
def test_an_id_nothing_can_verify_counts_as_well(
    path: str, alone: ModuleType, forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(alone, "comments_holding", lambda _text: [])
    quoted = ["--question", QUESTION, "--answer", "Yes"]
    code, record = recorded(alone, forge, path, *quoted, "--question-id", "msg_01")
    assert code == 0 and held(alone, forge, path) == []
    assert "Given: message msg_01 (given in a session, unverified)\n" in record


@pytest.mark.parametrize("path", [path for path in PATHS if path != "one-way"])
def test_a_path_that_is_not_one_way_still_takes_an_approval_with_nothing_quoted(
    path: str, alone: ModuleType, forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDECODE", "1")
    code, record = recorded(alone, forge, path)
    assert code == 0 and held(alone, forge, path) == []
    assert "Given: agent, no answer quoted\n" in record


@pytest.mark.parametrize("path", PATHS)
def test_each_path_waits_until_it_is_approved(
    path: str, alone: ModuleType, forge: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reads above can fail: with the record taken off again, each path is held."""
    assert recorded(alone, forge, path, "--question", QUESTION, "--answer", "Yes")[0] == 0
    monkeypatch.setattr(alone, "statuses", lambda _head: [])
    for item in forge.values():
        item["comments"]["nodes"] = [
            n for n in item["comments"]["nodes"] if "Approved: " not in n["body"]
        ]
    if path == "breakglass":  # with neither record nor status there is no break-glass to judge
        assert not alone.standing(forge["7"], alone.Policy(POLICY)).held
    else:
        assert held(alone, forge, path)
