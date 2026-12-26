"""gatekeeper.py: not_ready_exit (exit 78) lists the largest stale build directories before refusing (#952)."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (  # noqa: F401
    BARE,
    add,
    approvals,
    checkout,
    github,
    hub,
)

DAY = 86400


def _make_dir(path: Path, size: int, age_days: float) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    data = path / "artifact.bin"
    data.write_bytes(b"x" * size)
    then = time.time() - age_days * DAY
    os.utime(data, (then, then))
    os.utime(path, (then, then))
    return path


def test_stale_build_dirs_ranks_largest_ignores_fresh_and_tracked(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".gitignore").write_text("target/\n.build/\ncustom-cache/\nstatic/web-ui/\n")
    tracked = _make_dir(repo / "build", 50_000, 10)
    subprocess.run(["git", "-C", str(repo), "add", "build/artifact.bin"], check=True)

    big_target = _make_dir(repo / "target", 40_000, 5)
    small_build = _make_dir(repo / ".build", 10_000, 4)
    fresh_dist = _make_dir(repo / "dist", 60_000, 0.1)
    (repo / ".gitignore").write_text("target/\n.build/\ndist/\ncustom-cache/\nstatic/web-ui/\n")

    cached = _make_dir(repo / "custom-cache", 20_000, 6)
    tag = cached / "CACHEDIR.TAG"
    tag.write_bytes(approvals.CACHE_DIR_TAG + b"\n")
    old = time.time() - 6 * DAY
    os.utime(tag, (old, old))
    os.utime(cached, (old, old))

    web_ui = _make_dir(repo / "static" / "web-ui", 15_000, 7)

    found = approvals.stale_build_dirs(roots=[repo], min_age_seconds=DAY, limit=3)
    paths = [p for _, _, p in found]
    assert paths == [big_target, cached, web_ui]
    assert tracked not in paths
    assert fresh_dist not in paths
    assert small_build not in paths  # cut by limit=3


def test_local_ci_not_ready_exit_lists_stale_builds_without_leaking_to_status(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    hub: dict[str, list[dict[str, Any]]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stale_root = tmp_path / "stale-dev"
    big = _make_dir(stale_root / "app" / "target", 250_000, 4)
    monkeypatch.setattr(approvals, "_stale_build_roots", lambda: [stale_root])

    checkout.update({"exit": 78, "loop": add(BARE, "loop", "machine_exit: 78\n")})
    assert approvals.main(["local-ci", "7", "--run"]) == 1
    out = capsys.readouterr().out
    assert "hit a machine fault (exit 78" in out
    assert "stale build output" in out
    assert str(big) in out
    assert "idle 4d" in out

    # Commit status sent to GitHub must not contain local filesystem paths.
    statuses = [s for rows in hub.values() for s in rows]
    for status in statuses:
        assert str(big) not in str(status.get("description") or "")


def test_local_ci_ordinary_failure_skips_stale_build_list(
    github: list[tuple[Any, ...]],
    checkout: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stale_root = tmp_path / "stale-dev"
    big = _make_dir(stale_root / "app" / "target", 250_000, 4)
    monkeypatch.setattr(approvals, "_stale_build_roots", lambda: [stale_root])

    checkout.update({"exit": 2, "loop": add(BARE, "loop", "machine_exit: 78\n")})
    assert approvals.main(["local-ci", "7", "--run"]) == 1
    out = capsys.readouterr().out
    assert "exited 2: nothing recorded" in out
    assert "stale build output" not in out
    assert str(big) not in out
