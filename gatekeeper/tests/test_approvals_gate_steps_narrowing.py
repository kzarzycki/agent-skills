"""approvals.py: a `gate_steps` of one step beside `on_demand` steps keeps loop.md's `Affected tests:` narrowing, so a PR's
tests run once, on its head, and `land` and the merge queue reuse that record; a `gate_steps` that can't narrow says so
in `check setup` and `check build` (#4060)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, gatekeeper_md, git_in

# the real read: conftest.py's autouse `_land_heads_recorded` stubs approvals.head_recorded, so it is taken at import
HEAD_RECORDED = approvals.head_recorded
# origin's record branches, real: the harness's `refs` fixture keeps them in memory, but here every record is pushed to
# and read from the fixture's bare origin, as a consumer's are, inputs-keyed lookups included
REAL_REFS = {name: getattr(approvals, name) for name in ("record_ref", "push_record")}

# every command here: it logs its first argument, so a test sees what ran
LOG = """import pathlib, sys
(pathlib.Path(__file__).parent / "ran.log").open("a").write(sys.argv[1] + "\\n")
"""

WARNING = "so narrowing is off"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A clone of a bare origin whose main holds loop.md's `Affected tests:` line and a `gate_steps` of `unit` (with
    `lint` too under `start(two=True)`) and the on-demand `reference`, keyed by `ref/**`. `pr(n)` branches PR n off
    main, commits a file and pushes it, leaving HEAD on it; `batch(*prs)` merges them onto a batch branch as a queue
    does (`Merge of PR <n>`); `ran()` lists what ran."""
    origin, repo, tools = tmp_path / "origin.git", tmp_path / "repo", tmp_path / "tools"
    tools.mkdir()
    (tools / "log.py").write_text(LOG)
    log = tools / "ran.log"
    command = f"{sys.executable} {tools / 'log.py'}"
    monkeypatch.delenv("GATE_BASE", raising=False)
    monkeypatch.setenv(approvals.WORKING_TREE_POLICY, "1")
    monkeypatch.setattr(approvals, "open_pulls", list)
    for name, real in REAL_REFS.items():
        monkeypatch.setattr(approvals, name, real)

    def start(two: bool = False) -> None:
        git_in(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
        git_in(tmp_path, "clone", "-q", str(origin), str(repo))
        git_in(repo, "config", "user.email", "loop@example.com")
        git_in(repo, "config", "user.name", "loop")
        git_in(repo, "checkout", "-q", "-b", "main")
        agents = repo / "docs" / "agents"
        agents.mkdir(parents=True)
        (agents / "loop.md").write_text(f"# Loop\n\nAffected tests: {command} selector\n")
        lint = f"    - name: lint\n      command: {command} lint\n      where: any\n" if two else ""
        (agents / "gatekeeper.md").write_text(
            gatekeeper_md(
                "loop:\n  gate_steps:\n"
                f"{lint}"
                f"    - name: unit\n      command: {command} unit\n      where: any\n"
                f"    - name: reference\n      command: {command} reference\n      where: any\n"
                "      paths: [ref/**]\n      on_demand: true\n"
            )
        )
        for name, text in {"src/app.py": "value = 1\n", "ref/run.py": "budget = 1\n"}.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text)
        git_in(repo, "add", "-A")
        git_in(repo, "commit", "-qm", "base")
        git_in(repo, "push", "-q", "-u", "origin", "main")
        git_in(repo, "remote", "set-head", "origin", "main")
        monkeypatch.chdir(repo)

    def pr(number: int) -> str:
        git_in(repo, "checkout", "-q", "-b", f"pr{number}", "main")
        (repo / "src" / f"f{number}.py").write_text(f"x = {number}\n")
        git_in(repo, "add", "-A")
        git_in(repo, "commit", "-qm", f"pr {number}")
        git_in(repo, "push", "-q", "origin", f"pr{number}")
        return git_in(repo, "rev-parse", "HEAD").strip()

    def batch(*prs: int) -> None:
        git_in(repo, "checkout", "-q", "-b", "batch", "main")
        for number in prs:
            git_in(repo, "merge", "-q", "--no-ff", "-m", f"Merge of PR {number}", f"pr{number}")

    return {
        "start": start,
        "pr": pr,
        "batch": batch,
        "command": command,
        "point": lambda: git_in(repo, "merge-base", "origin/main", "HEAD").strip(),
        "ran": lambda: log.read_text().splitlines() if log.exists() else [],
    }


def test_one_step_beside_an_on_demand_step_records_the_narrowed_run_once(
    project: dict[str, Any],
) -> None:
    """`affected-tests --record` runs the selector in the gate step's place and records it; `land`'s read and the
    queue's find that record, and a second record on the same head runs nothing."""
    project["start"]()
    head = project["pr"](1)
    point = project["point"]()
    assert approvals.main(["affected-tests", "--record", "--base", "origin/main"]) == 0
    assert project["ran"]() == ["selector"]  # neither `unit` nor the on-demand `reference`
    words = approvals.tests_record_words(point, head)
    assert words is not None and words[-1] == "(narrowed)" and f"GATE_BASE={point}" in words
    assert approvals.main(["gate-record", head, "--", *words]) == 0
    found, said = approvals.queue_recorded(head, point)
    assert found, said
    assert HEAD_RECORDED({"number": 1, "headRefOid": head, "baseRefName": "main"})
    assert approvals.main(["affected-tests", "--record", "--base", "origin/main"]) == 0
    assert project["ran"]() == ["selector"]  # reused: the tests ran once


def test_queue_select_prints_no_floor_for_a_pr_with_its_record(
    project: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    project["start"]()
    project["pr"](1)
    assert approvals.main(["affected-tests", "--record", "--base", "origin/main"]) == 0
    project["pr"](2)  # no record
    project["batch"](1, 2)
    capsys.readouterr()
    assert approvals.main(["queue-select", "main"]) == 0
    captured = capsys.readouterr()
    assert "PR #1" in captured.err and "record found" in captured.err, captured.err
    lines = captured.out.splitlines()
    point = git_in(Path.cwd(), "rev-parse", "main").strip()
    assert len(lines) == 1 and lines[0].endswith(f"affected-tests --base {point}"), captured.out
    assert "PR #2: no record, so its own affected tests run" in captured.err


def test_the_on_demand_step_still_runs_and_records_when_named(
    project: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    project["start"]()
    head = project["pr"](1)
    assert (
        approvals.main(["local-ci", "--record"]) == 0
    )  # the full gate: `unit`, the on-demand step skipped
    assert project["ran"]() == ["unit"]
    assert "reference: skipped, on demand" in capsys.readouterr().out
    assert approvals.main(["local-ci", "--record", "--step", "reference"]) == 0
    assert project["ran"]() == ["unit", "reference"]
    assert (
        approvals.main(["gate-record", head, "--", *f"{project['command']} reference".split()]) == 0
    )


def test_a_gate_steps_that_cant_narrow_records_nothing_and_says_so(
    project: dict[str, Any], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    project["start"](two=True)
    head = project["pr"](1)
    point = project["point"]()
    assert approvals.main(["affected-tests", "--record", "--base", "origin/main"]) == 0
    assert "steps without `on_demand` (lint, unit)" in capsys.readouterr().err
    assert approvals.tests_record_words(point, head) is None
    found, said = approvals.queue_recorded(head, point)
    assert not found and "two or more steps without `on_demand`" in said
    line = approvals.unnarrowed_line()
    assert line is not None and WARNING in line and "lint, unit" in line
    monkeypatch.setattr(
        approvals, "unbuilt", lambda *_a: 0
    )  # the spec check is GitHub's; the line is `check`'s
    approvals.main(["check", "build", "--issue", "1"])
    assert capsys.readouterr().err.count(WARNING) == 1
    approvals.main(["check", "setup"])
    assert capsys.readouterr().out.count(WARNING) == 1


def test_a_gate_steps_that_narrows_gets_no_warning(
    project: dict[str, Any], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    project["start"]()
    project["pr"](1)
    assert approvals.unnarrowed_line() is None
    monkeypatch.setattr(approvals, "unbuilt", lambda *_a: 0)
    approvals.main(["check", "build", "--issue", "1"])
    approvals.main(["check", "setup"])
    captured = capsys.readouterr()
    assert WARNING not in captured.out + captured.err


@pytest.mark.parametrize(
    ("steps", "blocking"),
    [
        ([], []),
        ([{"name": "unit"}], []),
        ([{"name": "unit"}, {"name": "ref", "on_demand": True}], []),
        (
            [{"name": "lint"}, {"name": "unit"}, {"name": "ref", "on_demand": True}],
            ["lint", "unit"],
        ),
    ],
    ids=["none", "one", "one-and-on-demand", "two-and-on-demand"],
)
def test_unnarrowed_steps_counts_only_the_steps_the_gate_needs(
    monkeypatch: pytest.MonkeyPatch, steps: list[dict[str, Any]], blocking: list[str]
) -> None:
    monkeypatch.setattr(approvals, "settings", lambda _loop: {"gate_steps": steps} if steps else {})
    assert approvals.unnarrowed_steps(None) == blocking
