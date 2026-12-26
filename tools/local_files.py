"""Tests never read the developer's own untracked config: the `.agents/*.local.*` files of the checkout under test and,
in a linked worktree, of its main checkout read as absent (#5010). A list such as `harnesses:` there would otherwise
decide what tests see. The root conftest.py calls `hide` on import; files a test writes elsewhere are untouched."""

from __future__ import annotations

import errno
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

HIDDEN: set[str] = set()  # the `.agents` folders whose local files read as absent


def config_dirs(root: Path) -> set[str]:
    """``root``'s `.agents` folder, and its main checkout's where ``root`` is a linked worktree."""
    roots = [root]
    dot = root / ".git"
    if dot.is_file() and (found := re.match(r"gitdir:\s*(.+?)\s*$", dot.read_text())):
        gitdir = Path(os.path.normpath(root / found[1]))
        if gitdir.parent.name == "worktrees":
            roots.append(gitdir.parents[2])
    return {os.path.realpath(base / ".agents") for base in roots}


def hidden(path: Path) -> bool:
    return ".local." in path.name and os.path.realpath(path.parent) in HIDDEN


def _absent(path: Path) -> None:
    raise FileNotFoundError(errno.ENOENT, "hidden from tests (tools/local_files.py)", str(path))


def _wrapped(name: str, gone: Callable[[Path], Any]) -> None:
    real = getattr(Path, name)

    def method(self: Path, *args: Any, **kwargs: Any) -> Any:
        return gone(self) if hidden(self) else real(self, *args, **kwargs)

    setattr(Path, name, method)


def hide(root: Path) -> None:
    """Make ``root``'s local config files read as absent through ``pathlib.Path`` in this process."""
    if not HIDDEN:
        for name in ("stat", "open", "read_text", "read_bytes"):
            _wrapped(name, _absent)
        for name in ("exists", "is_file"):
            _wrapped(name, lambda _path: False)
    HIDDEN.update(config_dirs(root))
