"""agent-hygiene's pruning of stale ignored build output directories in idle checkouts (#952)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from test_agent_hygiene_sweep import load

DAY = 86400


def _age(path: Path, age_days: float) -> None:
    then = time.time() - age_days * DAY
    for item in [path, *path.rglob("*")]:
        os.utime(item, (then, then))


def _make_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / ".gitignore").write_text(
        "target/\n.build/\ndist/\ncache-dir/\nstatic/web-ui/\n.venv/\n"
    )
    return path


def test_stale_builds_prunes_old_ignored_build_dirs_and_keeps_fresh_tracked_and_envs(
    tmp_path: Path, monkeypatch
) -> None:
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_builds")
    repo = _make_repo(tmp_path / "dev" / "repo")

    old_target = repo / "target"
    old_target.mkdir()
    (old_target / "out").write_bytes(b"a" * 100)
    _age(old_target, 5)

    cached = repo / "cache-dir"
    cached.mkdir()
    (cached / "CACHEDIR.TAG").write_bytes(hygiene.CACHE_TAG + b"\n")
    _age(cached, 5)

    web_ui = repo / "static" / "web-ui"
    web_ui.mkdir(parents=True)
    (web_ui / "bundle.js").write_text("console.log(1)")
    _age(web_ui, 5)

    fresh_dist = repo / "dist"
    fresh_dist.mkdir()
    (fresh_dist / "out").write_bytes(b"b" * 100)
    _age(fresh_dist, 0.5)

    tracked_build = repo / "build"
    tracked_build.mkdir()
    (tracked_build / "keep.txt").write_text("tracked")
    subprocess.run(["git", "-C", str(repo), "add", "build/keep.txt"], check=True)
    _age(tracked_build, 10)

    venv = repo / ".venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text("")
    _age(venv, 10)

    run = hygiene.Run(False, tmp_path / "log")
    hygiene.stale_builds(run, {repo: [venv]}, hygiene.processes())

    log = (tmp_path / "log").read_text()
    assert not old_target.exists() and f"removed build {old_target}" in log
    assert not cached.exists() and f"removed build {cached}" in log
    assert not web_ui.exists() and f"removed build {web_ui}" in log
    assert fresh_dist.exists()
    assert tracked_build.exists()
    assert venv.exists()  # left to environments()
    assert not run.failed


def test_stale_builds_dry_run_and_in_use_checkout(tmp_path: Path, monkeypatch) -> None:
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_builds_dry")
    repo = _make_repo(tmp_path / "dev" / "repo")
    target = repo / "target"
    target.mkdir()
    (target / "out").write_bytes(b"a" * 100)
    _age(target, 5)

    dry_run = hygiene.Run(True, tmp_path / "dry.log")
    hygiene.stale_builds(dry_run, {repo: []}, hygiene.processes())
    assert target.exists()
    assert f"would remove build {target}" in (tmp_path / "dry.log").read_text()

    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys,time; f=open(sys.argv[1]); print('up',flush=True); time.sleep(60)",
            str(target / "out"),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "up"
        live_run = hygiene.Run(False, tmp_path / "live.log")
        hygiene.stale_builds(live_run, {repo: []}, hygiene.processes())
    finally:
        holder.kill()
        holder.wait()

    assert target.exists()
    assert f"skip build {target}:" in (tmp_path / "live.log").read_text()
