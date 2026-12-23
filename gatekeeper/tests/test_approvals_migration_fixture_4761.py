"""#4761: a repo in the layout before Part D of #611 fails `check setup` with one line per old setting, each naming its
replacement and MIGRATING.md, and the same repo converted by following those lines passes (exit 0)."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import approvals, git_in

UV_TASK = '[tasks."loop:approvals"]\nrun = "uv run .agents/skills/engineering-loop/scripts/approvals.py check merge"\n'
OLD = """spec:
  auto: true
checks:
  cost: {cores: 2}
loop:
  short_seconds: 60
practice:
  test: property-testing
"""
CONVERTED = """spec:
  auto: true
"""
# written raw: the harness's gatekeeper_md converts an old check name itself
# each old setting, with the words its line must carry
EXPECTED = {
    "checks.cost": "#4757",
    "loop.short_seconds": "#4757",
    "practice": "workflow.stage_skills",
}


@pytest.fixture(autouse=True)
def fresh() -> None:
    for cached in (approvals.default_base, approvals.unbased, approvals.differs):
        if clear := getattr(cached, "cache_clear", None):
            clear()
    approvals.DEPRECATED.clear()


def repo_with(tmp_path: Path, policy: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git_in(repo, "init", "-q", "-b", "main")
    (repo / ".gatekeeper.yml").write_text(policy)
    (repo / "mise.toml").write_text(UV_TASK)
    return repo


def test_migration_fixture_pre_part_d_repo_fails_with_one_line_per_item_and_converted_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_with(tmp_path, OLD)
    monkeypatch.chdir(repo)
    assert approvals.main(["check", "setup"]) == 1
    lines = [line.strip() for line in capsys.readouterr().out.splitlines()]
    for old, says in EXPECTED.items():
        found = [line for line in lines if f"`{old}`" in line]
        assert len(found) == 1 and says in found[0], (old, lines)
    (repo / ".gatekeeper.yml").write_text(CONVERTED)
    assert approvals.main(["check", "setup"]) == 0, capsys.readouterr().out


def test_migration_fixture_a_renamed_key_is_refused_naming_its_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = repo_with(tmp_path, "checks:\n  gate: mise run check\n")
    monkeypatch.chdir(repo)
    assert approvals.main(["check", "setup"]) == 1
    assert "`checks.gate` is renamed (#4755): write it as `checks.full`" in capsys.readouterr().out
    (repo / ".gatekeeper.yml").write_text("checks:\n  full: mise run check\n")
    assert approvals.main(["check", "setup"]) == 0, capsys.readouterr().out
