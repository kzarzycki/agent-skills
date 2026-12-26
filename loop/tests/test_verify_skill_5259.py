"""The verifier brief points at the `verify` skill's `SKILL.md` as a file and forbids the Skill tool (#5259)."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest
import yaml
from test_cloud_verifier import checkout, cv  # noqa: F401  (fixture)
from test_cloud_verifier_claude import claude  # noqa: F401  (fixture)
from test_loop import loop
from test_loop_brief_2407 import brief
from test_loop_brief_2870 import clone, git, stand_in  # noqa: F401  (fixture)
from test_loop_brief_3429 import other_checkout, run_from

ROOT = Path(__file__).resolve().parents[2]
VERIFIER = ROOT / "loop/skills/engineering-loop/verifier.md"
VERIFY_SKILL = ROOT / "loop/skills/verify/SKILL.md"
PROTOCOL_PATH = re.compile(r"^- Protocol: .*read `([^`]+SKILL\.md)` as a file", re.MULTILINE)


def protocol_line(out: str) -> str:
    return next(line for line in out.splitlines() if line.startswith("- Protocol:"))


def test_brief_points_at_existing_verify_skill_file_and_forbids_skill_tool(
    clone: tuple[Path, str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    work, _, _ = clone
    rel = Path("loop/skills/verify/SKILL.md")
    (work / rel).parent.mkdir(parents=True, exist_ok=True)
    (work / rel).write_text("---\nname: verify\ndisable-model-invocation: true\n---\n")

    out = brief(monkeypatch, capsys, clone)
    assert not out.startswith("/verify")
    line = protocol_line(out)
    match = PROTOCOL_PATH.match(line)
    assert match is not None, line
    named = Path(match.group(1))
    assert named == rel
    assert (work / named).is_file()
    assert "not through the Skill tool" in line


@pytest.mark.parametrize(
    "skill_rel",
    [
        Path(".agents/skills/verify/SKILL.md"),
        Path(".claude/skills/verify/SKILL.md"),
        Path(".codex/skills/verify/SKILL.md"),
        Path(".agents/plugins/loop/skills/verify/SKILL.md"),
    ],
)
def test_brief_finds_verify_skill_in_consuming_repo_layout(
    clone: tuple[Path, str, str],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    skill_rel: Path,
) -> None:
    work, base, head = clone
    (work / skill_rel).parent.mkdir(parents=True, exist_ok=True)
    (work / skill_rel).write_text("---\nname: verify\ndisable-model-invocation: true\n---\n")
    other, script = other_checkout(tmp_path)
    stand_in(monkeypatch, base, head, "Closes #5259\nSpec deviations: none\n")
    run_from(monkeypatch, other, script)

    assert loop.brief(7, None, []) == 0
    out = capsys.readouterr().out
    line = protocol_line(out)
    match = PROTOCOL_PATH.match(line)
    assert match is not None, line
    assert Path(match.group(1)) == skill_rel
    assert (work / skill_rel).is_file()
    assert str(other) not in line and "../other" not in line

    # Committed on head: --far maps into the verifier's worktree, where git worktree add puts it.
    git(work, "add", "-f", str(skill_rel))
    git(work, "commit", "-q", "-m", "commit verify skill")
    committed_head = git(work, "rev-parse", "HEAD")
    stand_in(monkeypatch, base, committed_head, "Closes #5259\nSpec deviations: none\n")
    assert loop.brief(7, None, [], far=work) == 0
    far_line = protocol_line(capsys.readouterr().out)
    far_match = PROTOCOL_PATH.match(far_line)
    assert far_match is not None, far_line
    far_named = Path(far_match.group(1))
    assert far_named == work / "tmp/loop/pr7-v1-tree" / skill_rel
    git(
        work,
        "worktree",
        "add",
        "-q",
        "--detach",
        str(work / "tmp/loop/pr7-v1-tree"),
        committed_head,
    )
    assert far_named.is_file()


def test_far_maps_own_copy_into_verifier_tree(
    clone: tuple[Path, str, str],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When the reviewed repo tracks its own copy at the script's relative path, --far maps it into the verifier's tree."""
    work, base, _ = clone
    rel = Path("loop/skills/verify/SKILL.md")
    (work / rel).parent.mkdir(parents=True, exist_ok=True)
    (work / rel).write_text("---\nname: verify\ndisable-model-invocation: true\n---\n")
    git(work, "add", str(rel))
    git(work, "commit", "-q", "-m", "commit own verify skill")
    committed_head = git(work, "rev-parse", "HEAD")
    other, script = other_checkout(tmp_path)
    stand_in(monkeypatch, base, committed_head, "Closes #5259\nSpec deviations: none\n")
    run_from(monkeypatch, other, script)

    assert loop.brief(7, None, [], far=work) == 0
    far_line = protocol_line(capsys.readouterr().out)
    far_match = PROTOCOL_PATH.match(far_line)
    assert far_match is not None, far_line
    far_named = Path(far_match.group(1))
    assert far_named == work / "tmp/loop/pr7-v1-tree" / rel
    assert far_named != work / rel
    assert str(other) not in far_line
    git(
        work,
        "worktree",
        "add",
        "-q",
        "--detach",
        str(work / "tmp/loop/pr7-v1-tree"),
        committed_head,
    )
    assert far_named.is_file()


@pytest.mark.parametrize("uncommitted", [None, Path(".agents/skills/verify/SKILL.md")])
def test_far_without_committed_verify_skill_never_emits_nonexistent_path(
    clone: tuple[Path, str, str],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    uncommitted: Path | None,
) -> None:
    """A consuming repo with no committed verify skill (absent or only an uncommitted install) never gets a missing worktree path."""
    work, base, head = clone
    if uncommitted is not None:
        (work / uncommitted).parent.mkdir(parents=True, exist_ok=True)
        (work / uncommitted).write_text("---\nname: verify\ndisable-model-invocation: true\n---\n")
    other, script = other_checkout(tmp_path)
    stand_in(monkeypatch, base, head, "Closes #5259\nSpec deviations: none\n")
    run_from(monkeypatch, other, script)

    assert loop.brief(7, None, [], far=work) == 0
    line = protocol_line(capsys.readouterr().out)
    assert str(work / "tmp/loop/pr7-v1-tree") not in line
    assert str(other) not in line
    assert "read your installed `verify/SKILL.md` as a file" in line
    assert "not through the Skill tool" in line


def test_brief_falls_back_to_scripts_sibling_verify_skill_when_checkout_has_none(
    clone: tuple[Path, str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = brief(monkeypatch, capsys, clone)
    line = protocol_line(out)
    match = PROTOCOL_PATH.match(line)
    assert match is not None, line
    assert Path(match.group(1)).resolve() == VERIFY_SKILL.resolve()
    assert Path(match.group(1)).is_file()


def test_verifier_role_forbids_skill_tool_and_skill_keeps_disable_model_invocation() -> None:
    text = VERIFIER.read_text()
    assert "SKILL.md" in text
    assert "never through the Skill tool" in text
    meta = yaml.safe_load(VERIFY_SKILL.read_text().split("---")[1])
    assert meta["disable-model-invocation"] is True


def test_claude_run_ending_without_a_report_exits_nonzero_and_says_so(
    claude,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, _, brief_file, posted, _, _, _ = claude
    bin_dir = tmp_path / "no-report-bin"
    bin_dir.mkdir()
    script = bin_dir / "claude"
    script.write_text(
        f"#!{sys.executable}\n"
        "print('Skill verify cannot be used with Skill tool due to disable-model-invocation')\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    assert cv.verify(7, brief_file, None, None, "claude") == 1
    assert posted == []
    out = capsys.readouterr().out
    assert "no report with a SATISFIED: line (claude exit 0)" in out
    assert "disable-model-invocation" in out
