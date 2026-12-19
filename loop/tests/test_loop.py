"""scripts/loop.py: the loop's own operations, `brief` and `release`, read through the gatekeeper's ports."""

from __future__ import annotations

import contextlib
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest

REPOSITORY = Path(__file__).resolve().parents[2]


def load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


loop = load(
    "loop",
    Path(__file__).resolve().parents[1] / "skills" / "engineering-loop" / "scripts" / "loop.py",
)
gk = loop.gatekeeper
# the gatekeeper's tests build the PR, issue and review nodes as GitHub returns them
sys.path.insert(0, str(REPOSITORY / "gatekeeper" / "tests"))  # the harness the nodes module imports
nodes = load("gatekeeper_test_nodes", REPOSITORY / "gatekeeper" / "tests" / "test_approvals.py")
HEAD, BASE, LOOP, PUSHED, LABELED = nodes.HEAD, nodes.BASE, nodes.LOOP, nodes.PUSHED, nodes.LABELED
pull, verdict_on, gatekeeper_md = nodes.pull, nodes.verdict_on, nodes.gatekeeper_md
note, issue, held, assigned_event = nodes.note, nodes.issue, nodes.held, nodes.assigned_event


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """No forge preflight, the account running this is `loop` (the gatekeeper's tests write as it), and the
    directory a test runs in is the checkout's root."""
    monkeypatch.setattr(gk, "one_repo", lambda: None)
    monkeypatch.setattr(gk, "viewer", lambda: "loop")
    monkeypatch.setattr(gk, "toplevel", Path.cwd)
    for name in (
        loop.SESSION_LINK_ENVS
    ):  # a test that wants a session sets its own; the runner's must not leak in
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def assigned(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Every assignee loop.py adds or removes, instead of making the call."""
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(gk, "assign", lambda number, login, add: calls.append((number, login, add)))
    return calls


def test_the_gatekeeper_is_found_in_its_sibling_package() -> None:
    assert (
        Path(gk.__file__)
        == REPOSITORY / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "gatekeeper.py"
    )


def test_a_missing_skill_is_named(tmp_path: Path) -> None:
    """Copied with its `_installed.py`, loop.py says which skill to install instead of a traceback."""
    # deep enough that the resolver's search of a plugin cache two levels up stays inside this test's folder
    folder = tmp_path / "cache" / "pkg" / "skills" / "engineering-loop" / "scripts"
    folder.mkdir(parents=True)
    script = folder / "loop.py"
    script.write_text(loop.Path(loop.__file__).read_text())
    (folder / "_installed.py").write_text(
        (loop.Path(loop.__file__).parent / "_installed.py").read_text()
    )
    import subprocess

    run = subprocess.run(
        [sys.executable, str(script), "release", "1"], capture_output=True, text=True, check=False
    )
    assert run.returncode == 1
    assert (
        run.stderr.strip()
        == "loop.py needs the `gatekeeper` skill: install the package that ships it"
    )


def test_parking_removes_only_the_assignee_the_loop_added(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    later = "2026-10-01T12:00:00Z"
    by_loop = note("Assigned: @ann\nBy: loop\nPR: #7\n", createdAt=PUSHED)
    found = {
        1: held(issue(1, comments=(by_loop,)), "ann", events=(assigned_event("ann", PUSHED),)),
        2: held(issue(2), "ann", events=(assigned_event("ann", PUSHED),)),  # the owner's own claim
        3: held(
            issue(3, comments=(by_loop,)),
            "ann",
            events=(assigned_event("ann", PUSHED), assigned_event("ann", later)),
        ),  # unassigned, then claimed again by the owner
        4: held(
            issue(4, comments=(by_loop,)), "ann", events=(assigned_event("ann", LABELED),)
        ),  # the loop's assignment, a moment after its record
    }
    monkeypatch.setattr(gk, "issue_node", found.__getitem__)
    for number in found:
        assert loop.main(["release", str(number)]) == 0
    assert assigned == [(1, "ann", False), (4, "ann", False)]
    assert capsys.readouterr().out.splitlines() == [
        "#1: removed @ann, whom the loop assigned",
        "#2: kept @ann, whose claim it is",
        "#3: kept @ann, whose claim it is",
        "#4: removed @ann, whom the loop assigned",
    ]


def test_parking_releases_the_early_claim_so_another_session_can_build(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`release` writes the `Released:` record, so another session's `claim --pr` (held_claims) no longer refuses (#2591)."""
    server, mine, theirs = "https://example.test", "lead", "other"
    monkeypatch.setenv("OMNIGENT_SESSION_LINK", f"{server}/c/{mine}")
    claim = note(gk.fold("Assigned: @ann", details=f"By: claim\nSession: {server}/c/{mine}"))
    posted: list[str] = []
    monkeypatch.setattr(gk, "comment", lambda _n, body: posted.append(body))
    monkeypatch.setattr(gk, "issue_node", lambda n: issue(n, comments=(claim,)))
    assert (
        loop.held_claims([issue(1, comments=(claim,))], None) == []
    )  # the holder itself is not refused
    monkeypatch.setenv("OMNIGENT_SESSION_LINK", f"{server}/c/{theirs}")
    assert (
        len(loop.held_claims([issue(1, comments=(claim,))], None)) == 1
    )  # before parking: refused
    monkeypatch.setenv("OMNIGENT_SESSION_LINK", f"{server}/c/{mine}")
    assert loop.main(["release", "1"]) == 0
    assert [b.split("\n")[0] for b in posted] == ["Released: @loop"]
    monkeypatch.setenv("OMNIGENT_SESSION_LINK", f"{server}/c/{theirs}")
    after = issue(1, comments=(claim, note(posted[0])))
    assert loop.held_claims([after], None) == []  # after parking: passes
    assert "#1: released" in capsys.readouterr().out


def test_the_loop_states_the_gatekeepers_default_cap() -> None:
    """The gatekeeper's SKILL.md holds the default; any number the loop's SKILL.md names is the same, so the two never
    disagree (the cap's rule reaching the lead is tests/test_loop_rule_registry.py's cap-line)."""
    skill = " ".join((Path(loop.__file__).resolve().parents[1] / "SKILL.md").read_text().split())
    assert set(re.findall(r"(\d+) passes by default", skill)) == {str(gk.cap(None))}


def test_brief_reads_the_cap_from_the_gatekeeper_policy_not_loop_md(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """When gatekeeper.md sets `loop.cap`, `brief` passes that Policy to `over_cap` even after replacing `loop` with loop.md."""
    monkeypatch.chdir(tmp_path)
    reviews = tuple(verdict_on("c" * 40, heading=f"Verifier (codex), pass {n}") for n in (1, 2))
    pr = pull(body="Closes #12.\nSpec deviations: none\n", reviews=reviews)
    policy = gk.Policy(gatekeeper_md("loop:\n  cap: 1\n"))
    monkeypatch.setattr(gk, "pull_request", lambda _n: pr)
    monkeypatch.setattr(gk, "policy_from", lambda _ref: contextlib.nullcontext())
    monkeypatch.setattr(gk, "project", lambda: (None, policy))
    monkeypatch.setattr(gk, "conflicted", lambda _pr, _ref, _head: [])
    monkeypatch.setattr(gk, "merge_base", lambda _base, _head: BASE)
    assert loop.main(["brief", "7"]) == 1
    assert "pass 3 is past the cap (1)" in capsys.readouterr().out


def test_repeat_counts_matches_origin_case_insensitively() -> None:
    """`repeat_counts()` matches `Origin: prior F<n> not fixed` case-insensitively, as `gatekeeper.ORIGIN` does."""
    pr = pull(body="Closes #12.\nSpec deviations: none\n")
    pr["reviewThreads"] = {
        "totalCount": 1,
        "nodes": [
            {
                "isResolved": False,
                "comments": {
                    "nodes": [
                        {"body": "**Verifier (codex), pass 1 · F1** (major): a gap\n\nit fails"},
                        {
                            "body": "**Verifier (codex), pass 2 · F1** (major): reworded\n\n"
                            "still broken\nOrigin: Prior F1 not fixed\n"
                        },
                        {
                            "body": "**Verifier (codex), pass 2 · F2** (major): also reworded\n\n"
                            "still broken\norigin: prior f1 not fixed\n"
                        },
                    ]
                },
            }
        ],
    }
    assert loop.repeat_counts(pr, 2) == {"F1": 2, "F2": 2}


def test_repeat_counts_origin_id_must_end_at_a_word_boundary() -> None:
    """`Origin: prior F1 not fixedish` is not `prior F1 not fixed`: the trailing \\b keeps it from linking."""
    pr = pull(body="Closes #12.\nSpec deviations: none\n")
    pr["reviewThreads"] = {
        "totalCount": 1,
        "nodes": [
            {
                "isResolved": False,
                "comments": {
                    "nodes": [
                        {"body": "**Verifier (codex), pass 1 · F1** (major): a gap\n\nit fails"},
                        {
                            "body": "**Verifier (codex), pass 2 · F1** (major): reworded\n\n"
                            "Origin: prior F1 not fixedish\n"
                        },
                    ]
                },
            }
        ],
    }
    assert loop.repeat_counts(pr, 2) == {"F1": 1}


def test_release_keeps_an_assignment_the_account_held_before_the_build(
    monkeypatch: pytest.MonkeyPatch,
    assigned: list[tuple[Any, ...]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`check build` over an issue already assigned writes a `Preassigned:` record, which release never undoes (#4287)."""
    record = note(
        gk.fold("Assigned: @ann", details="By: claim\nPreassigned: yes\nPR: #7"),
    )
    monkeypatch.setattr(gk, "comment", lambda _n, _body: None)
    found = held(issue(1, comments=(record,)), "ann", events=(assigned_event("ann", PUSHED),))
    monkeypatch.setattr(gk, "issue_node", lambda _n: found)
    assert loop.main(["release", "1"]) == 0
    assert assigned == []
    assert "#1: kept @ann" in capsys.readouterr().out
