"""A remote claude-cloud `--pr N` start sends the PR's current branch and expected head (#4623)."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    FakeOmnigent,
    no_model,
    no_sleep,
    trusted_folders,
)
from test_omnigent_agent_cloud_host import CLOUD, cloud_far, row, started

omnigent_agent = base.omnigent_agent
TIP = "a" * 40


def pr_at(monkeypatch: pytest.MonkeyPatch, branch: str = "claude/ready-x", head: str = TIP) -> None:
    monkeypatch.setattr(omnigent_agent, "pr_repo", lambda *a: "o/r")
    monkeypatch.setattr(omnigent_agent, "pr_branch", lambda *a: branch)
    monkeypatch.setattr(omnigent_agent, "pr_head", lambda *a: head)


def far(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeOmnigent:
    return cloud_far(monkeypatch, tmp_path, [row("far", 9000, CLOUD)])


def test_a_remote_pr_start_sends_the_prs_current_branch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    og = far(monkeypatch, tmp_path)
    pr_at(monkeypatch, "claude/ready-moved")
    assert (
        started(og, "/there/repo", "--host", "far", "--pr", "7", report=str(tmp_path / "r.md")) == 0
    )
    assert og.clouds[0]["cloud_ref"] == "claude/ready-moved"


def test_the_expected_head_is_named_in_the_brief_the_session_gets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    og = far(monkeypatch, tmp_path)
    pr_at(monkeypatch, head="b" * 40)
    assert (
        started(og, "/there/repo", "--host", "far", "--pr", "7", report=str(tmp_path / "r.md")) == 0
    )
    sent = " ".join(omnigent_agent.text_of(m) for m in og.sessions["s0"][1:])
    assert "b" * 40 in sent and "git rev-parse HEAD" in sent and "pull/7/head" in sent


def test_an_explicit_cloud_ref_wins_over_the_prs_branch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    og = far(monkeypatch, tmp_path)
    pr_at(monkeypatch)
    argv = ["--host", "far", "--pr", "7", "--cloud-ref", "claude/other"]
    assert started(og, "/there/repo", *argv, report=str(tmp_path / "r.md")) == 0
    assert og.clouds[0]["cloud_ref"] == "claude/other"


def test_unresolved_pr_metadata_refuses_before_any_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    og = far(monkeypatch, tmp_path)
    monkeypatch.setattr(omnigent_agent, "pr_repo", lambda *a: "o/r")

    def down(*a: object) -> str:
        raise omnigent_agent.Fail("PR 7: no head commit read (offline)")

    monkeypatch.setattr(omnigent_agent, "pr_head", down)
    assert (
        started(og, "/there/repo", "--host", "far", "--pr", "7", report=str(tmp_path / "r.md")) == 1
    )
    assert og.sessions == {} and "no head commit read" in capsys.readouterr().err


def test_a_remote_start_without_pr_resolves_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    og = far(monkeypatch, tmp_path)

    def never(*a: object) -> str:
        raise AssertionError("no PR to resolve")

    for name in ("pr_repo", "pr_branch", "pr_head"):
        monkeypatch.setattr(omnigent_agent, name, never)
    assert started(og, "/there/repo", "--host", "far", report=str(tmp_path / "r.md")) == 0
    assert "cloud_ref" not in (og.clouds[0] or {})
