"""#4948: loop_config.py reads a base's .gatekeeper.yml that still holds the pre-#4755 keys under their current names,
since a PR that bumps the pack can't change that copy; the working tree's copy stays refused."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_omnigent_agent as base
import test_omnigent_agent_needs_3133 as placing

LC = base.omnigent_agent.LOOP_CONFIG
OLD = """checks: {gate: make check}
loop: {forge_remote: origin, cap: 3}
bot: {"a[bot]": {paths: [x]}}
targets:
  dev:
    loop: {spec_required: false}
"""


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


def test_the_old_base_is_read_under_the_new_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / ".gatekeeper.yml").write_text(OLD)
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    data, _ = LC.load_gatekeeper(tmp_path, "main")
    assert data["checks"] == {"full": "make check"} and data["land"] == {"remote": "origin"}
    assert data["bot_lanes"] == {"a[bot]": {"paths": ["x"]}}
    assert data["branches"] == {"dev": {"spec": {"required": False}}}
    said = capsys.readouterr().err
    assert "loop" not in data and "checks.gate: is renamed" in said
    assert "loop.cap: is no merge rule" in said
    with pytest.raises(LC.ConfigError, match="is renamed"):
        LC.load_gatekeeper(tmp_path, working_tree=True)


def test_old_risk_keys_on_the_base_do_not_stop_a_lead(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#5005: a `branches:` entry may set no `levels`, so the base's is dropped, and the risk keys are let through."""
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / ".gatekeeper.yml").write_text(
        "levels: {high: {rerun: true}}\nrisk: {paths: [a]}\nbranches:\n  dev:\n    levels: {high: {rerun: false}}\n"
    )
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    data, _ = LC.load_gatekeeper(tmp_path, "main")
    assert data["branches"] == {"dev": {}}
    assert "branches.dev: levels: is replaced by risk.levels" in capsys.readouterr().err


@pytest.mark.parametrize(
    "both",
    ["checks: {gate: a, full: b}", "bot: {}\nbot_lanes:", "targets: {main: {}}\nbranches:"],
)
def test_a_base_with_both_spellings_is_refused(both: str) -> None:
    with pytest.raises(LC.ConfigError, match="sets both"):
        LC.current_keys(LC.parse(both, "base"), "base")


def test_a_lead_is_placed_by_the_old_bases_needs(tmp_path: Path) -> None:
    """Through `start`'s placement: the needs a lead is judged by come from the base, read across the rename."""
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / ".gatekeeper.yml").write_text(OLD + "land: {needs: [tool:only-on-base]}\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    (tmp_path / ".gatekeeper.yml").write_text("checks: {full: make check}\n")
    args = placing.args(
        workspace=tmp_path, role="loop/skills/engineering-loop/lead.md", top_level=True
    )
    with pytest.raises(base.omnigent_agent.Fail, match="offers tool:only-on-base"):
        base.omnigent_agent.place_by_needs(
            placing.og_with(placing.row("h1", "here", 1, ["os:linux"])), args
        )
    assert args.host_needs == ["tool:only-on-base"]
