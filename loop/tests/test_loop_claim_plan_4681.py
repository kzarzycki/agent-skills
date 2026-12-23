"""`loop.py claim --pr` refuses to start a build while a closing issue owes the plan `.agents/loop.yml`'s
`workflow.stage_skills.plan` asks for (#4681): the check `check build` made on `.gatekeeper.yml`'s `practice.plan`
before the gatekeeper stopped reading the loop's stage skills. The gatekeeper's check passes either way."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, approved, pull
from loop_claims import (  # noqa: F401  (fixtures; claim_harness is autouse)
    build,
    claim_harness,
    claims,
    session_fields,
)
from test_approvals import TRACKER, in_project, loop_md, note
from test_loop import loop

# the real reader, before claim_harness stubs it for every test
stage_skills = loop.stage_skills
PLAN = {"plan": "writing-plans"}


@pytest.fixture
def posted(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, str]]:
    calls: list[tuple[int, str]] = []
    monkeypatch.setattr(approvals, "assign", lambda *_a, **_k: None)
    monkeypatch.setattr(loop, "session_field", lambda *_a: None)
    monkeypatch.setattr(approvals, "comment", lambda number, body: calls.append((number, body)))
    return calls


def project(
    monkeypatch: pytest.MonkeyPatch, skills: dict[str, Any], *labels: str, plan: bool = False
) -> None:
    """A project whose PR 7 closes issue 1 (with a `## Plan` comment where `plan`) and whose loop config names `skills`."""
    in_project(monkeypatch)
    monkeypatch.setattr(approvals, "project", lambda: (TRACKER, loop_md()))
    monkeypatch.setattr(approvals, "viewer", lambda: "owner")
    monkeypatch.setattr(loop, "stage_skills", lambda: skills)
    issue = approved(1, "area:web", "kind:bug", *labels)
    if plan:
        issue["comments"]["nodes"].append(note("## Plan\n\n1. slice"))
    monkeypatch.setattr(approvals, "issue_node", lambda _n: issue)
    pr = pull()
    pr["closingIssuesReferences"]["nodes"] = [issue]
    monkeypatch.setattr(approvals, "pull_request", lambda _pr: pr)


def test_claim_pr_refuses_while_a_named_plan_skill_s_plan_is_missing_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch,
    posted: list[tuple[int, str]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    project(monkeypatch, PLAN)
    assert build() == 1  # `check build` passed inside build(): the gatekeeper no longer asks
    assert capsys.readouterr().out == (
        "#1 has no `## Plan` comment, and one is due (`workflow.stage_skills.plan` names `writing-plans`)\n"
    )
    assert posted == []


def test_claim_pr_starts_the_build_once_the_plan_comment_is_there(
    monkeypatch: pytest.MonkeyPatch, posted: list[tuple[int, str]]
) -> None:
    project(monkeypatch, PLAN, plan=True)
    assert build() == 0


@pytest.mark.parametrize("skills", [{}, {"test": "property-testing"}, {"plan": ""}])
def test_no_plan_is_due_where_no_plan_skill_is_named(
    monkeypatch: pytest.MonkeyPatch, posted: list[tuple[int, str]], skills: dict[str, Any]
) -> None:
    project(monkeypatch, skills)
    assert build() == 0


def test_a_wayfinder_map_owes_no_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    project(monkeypatch, PLAN)
    assert loop.plans_due([approved(1, "wayfinder:map")], PLAN) == []
    assert loop.plans_due([approved(2)], PLAN) == [
        "#2 has no `## Plan` comment, and one is due (`workflow.stage_skills.plan` names `writing-plans`)"
    ]


def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str]) -> Path:
    """A git checkout holding `files`, with a home of its own, as the working directory."""
    repo, home = tmp_path / "repo", tmp_path / "home"
    home.mkdir()
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(repo)
    return repo


REPO_FILE = (
    "workflow:\n  stage_skills:\n    plan: writing-plans\n    test: [tdd, property-testing]\n"
)


def test_stage_skills_reads_the_checkout_s_loop_yml_through_the_loop_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout(
        tmp_path,
        monkeypatch,
        {
            ".agents/loop.yml": REPO_FILE,
            # a checkout's own file swaps one stage's skill and keeps the repo's others
            ".agents/loop.local.yml": "workflow:\n  stage_skills:\n    plan: my-plans\n",
        },
    )
    assert stage_skills() == {"plan": "my-plans", "test": ["tdd", "property-testing"]}


def test_stage_skills_reads_the_checkout_s_own_file_without_the_omnigent_agents_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout(tmp_path, monkeypatch, {".agents/loop.yml": REPO_FILE})
    monkeypatch.setattr(loop, "found", lambda _skill: None)
    assert stage_skills() == {"plan": "writing-plans", "test": ["tdd", "property-testing"]}
    (Path.cwd() / ".agents" / "loop.yml").unlink()
    assert stage_skills() == {}


@pytest.mark.parametrize("without_config", [False, True])
def test_a_loop_yml_that_does_not_read_refuses_rather_than_owing_no_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, without_config: bool
) -> None:
    checkout(tmp_path, monkeypatch, {".agents/loop.yml": "workflow: [unclosed\n"})
    if without_config:
        monkeypatch.setattr(loop, "found", lambda _skill: None)
    with pytest.raises(approvals.Refused, match="no plan can be judged due"):
        stage_skills()
