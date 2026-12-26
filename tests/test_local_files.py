"""#5010: the tests never read the checkout's or its main checkout's untracked local config."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import local_files

ROOT = Path(__file__).resolve().parents[1]


def test_the_suite_hides_this_checkouts_local_config() -> None:
    assert local_files.config_dirs(ROOT) <= local_files.HIDDEN
    assert local_files.hidden(ROOT / ".agents/loop.local.yml")
    assert not local_files.hidden(ROOT / ".agents/loop.yml")


def test_a_linked_worktree_hides_its_main_checkouts_too(tmp_path: Path) -> None:
    tree, main = tmp_path / "tree", tmp_path / "main"
    tree.mkdir()
    (tree / ".git").write_text(f"gitdir: {main}/.git/worktrees/tree\n")
    assert local_files.config_dirs(tree) == {str(tree / ".agents"), str(main / ".agents")}


@pytest.mark.parametrize("read", ["read_text", "read_bytes", "open", "stat"])
def test_a_hidden_file_reads_as_absent(tmp_path: Path, monkeypatch, read: str) -> None:
    (tmp_path / ".agents").mkdir()
    path = tmp_path / ".agents/loop.local.yml"
    path.write_text("harnesses: [codex]\n")
    assert path.is_file() and path.exists()
    monkeypatch.setattr(local_files, "HIDDEN", {*local_files.HIDDEN, str(path.parent)})
    assert not path.is_file() and not path.exists()
    with pytest.raises(FileNotFoundError):
        getattr(path, read)()
