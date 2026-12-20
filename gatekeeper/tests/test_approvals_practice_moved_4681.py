"""`practice:` moved to `.agents/loop.yml`'s `workflow.stage_skills` (#4681): `check setup` refuses a `.gatekeeper.yml`
that still sets it, in one line naming the new place, and every other read drops it with one `ignored:` line, since
the base's copy can't lose it before the PR that moves it lands."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import approvals, gatekeeper_md, git_in

UV_TASK = '[tasks."loop:approvals"]\nrun = "uv run .agents/skills/engineering-loop/scripts/approvals.py check merge"\n'
PRACTICE = "practice:\n  test: property-testing\n"
MOVED = (
    ".gatekeeper.yml's `practice` is gone (#4681): the loop's stage skills moved to `.agents/loop.yml`"
    " `workflow.stage_skills`: move the section there"
)


@pytest.fixture(autouse=True)
def fresh() -> None:
    for cached in (approvals.default_base, approvals.unbased, approvals.differs):
        if clear := getattr(cached, "cache_clear", None):
            clear()
    approvals.DEPRECATED.clear()


def test_check_setup_refuses_practice_in_one_line_naming_workflow_stage_skills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git_in(repo, "init", "-q", "-b", "main")
    (repo / ".gatekeeper.yml").write_text(gatekeeper_md(f"spec:\n  auto: true\n{PRACTICE}"))
    (repo / "mise.toml").write_text(UV_TASK)
    monkeypatch.chdir(repo)
    assert approvals.main(["check", "setup"]) == 1
    said = capsys.readouterr()
    assert [line.strip() for line in said.out.splitlines() if "practice" in line] == [MOVED]
    # without it, the same tree sets nothing removed
    (repo / ".gatekeeper.yml").write_text(gatekeeper_md("spec:\n  auto: true\n"))
    assert approvals.main(["check", "setup"]) == 0, capsys.readouterr().out


def test_every_other_read_drops_practice_saying_so_once(capsys: pytest.CaptureFixture[str]) -> None:
    policy = gatekeeper_md(f"spec:\n  auto: true\n{PRACTICE}")
    assert approvals.settings(policy) == approvals.settings(gatekeeper_md("spec:\n  auto: true\n"))
    approvals.settings(policy)
    assert capsys.readouterr().err == f"ignored: {MOVED}\n"
    with pytest.raises(approvals.Gone, match=r"`practice` is gone \(#4681\)"):
        approvals.settings(policy, strict=True)
