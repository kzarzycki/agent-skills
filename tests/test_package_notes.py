"""A package's maintainer notes stay out of its consumers' context (#3747).

APM's compile adds a `## Dependencies` section to a project's `CLAUDE.md` that imports each installed package's
root `CLAUDE.md`, and nothing else from it. A package folder (one holding an `apm.yml`) therefore keeps its notes
in a root `AGENTS.md`, which APM doesn't import, and this repo's own instructions import those for its sessions.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[1]
NOTES = ("engineering/AGENTS.md", "loop/AGENTS.md")


def package_folders_with_claude_md(root: Path) -> list[str]:
    """Each folder below `root` holding a tracked `apm.yml` and a root `CLAUDE.md`; `root` is the consumer."""
    listed = subprocess.run(
        [
            "git",
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            "apm.yml",
            "*/apm.yml",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    folders = sorted({Path(path).parent for path in listed if Path(path).parent != Path(".")})
    return [str(folder) for folder in folders if (root / folder / "CLAUDE.md").exists()]


@pytest.mark.slow  # runs git ls-files on this repo (#3747)
def test_no_package_folder_has_a_root_claude_md() -> None:
    assert package_folders_with_claude_md(REPOSITORY) == [], (
        "APM imports a package's root CLAUDE.md into every consumer's CLAUDE.md: keep its notes in AGENTS.md"
    )


@pytest.mark.slow  # runs git init and git ls-files on a scratch repo (#3747)
def test_the_check_names_a_package_with_a_root_claude_md(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for folder in ("", "pkg", "other", "nested/pkg"):
        (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / folder / "apm.yml").write_text("name: x\n")
    (tmp_path / "CLAUDE.md").write_text("@AGENTS.md\n")  # the consumer's own, generated
    (tmp_path / "pkg" / "CLAUDE.md").write_text("notes\n")
    (tmp_path / "nested" / "pkg" / "CLAUDE.md").write_text("notes\n")
    (tmp_path / "other" / "AGENTS.md").write_text("notes\n")
    assert package_folders_with_claude_md(tmp_path) == ["nested/pkg", "pkg"]


def test_this_repo_imports_the_package_notes() -> None:
    for name in ("AGENTS.md", ".apm/instructions/project.instructions.md"):
        lines = (REPOSITORY / name).read_text().splitlines()
        for note in NOTES:
            assert f"@{note}" in lines, f"{name} no longer imports {note}"
    for note in NOTES:
        assert (REPOSITORY / note).is_file(), f"{note} is missing"
