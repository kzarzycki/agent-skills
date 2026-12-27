"""agent-hygiene's sweep of stale scratch directories under the temp folders (#2650)."""

import errno
import os
import subprocess
import sys
import time

import pytest
from test_agent_hygiene_sweep import load

DAY = 86400


def make(root, name, age_days):
    path = root / name
    path.mkdir(parents=True)
    (path / "data").write_text("x" * 100)
    then = time.time() - age_days * DAY
    for item in (path / "data", path):
        os.utime(item, (then, then))
    return path


def test_old_idle_temp_dir_goes_fresh_and_held_open_ones_stay(tmp_path, monkeypatch):
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp")
    root = tmp_path / "tmp"
    old, fresh = make(root, "old", 10), make(root, "fresh", 1)
    held = make(root, "held", 10)
    (root / "file").write_text("a file, not swept")
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys,time; f=open(sys.argv[1]); print('up',flush=True); time.sleep(60)",
            str(held / "data"),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "up"
        run = hygiene.Run(False, tmp_path / "log")
        hygiene.temp_dirs(run, hygiene.processes(), roots=[root])
    finally:
        holder.kill()
        holder.wait()
    log = (tmp_path / "log").read_text()
    assert not old.exists() and f"removed tmp {old}" in log
    assert fresh.exists() and held.exists() and (root / "file").exists()
    assert f"skip tmp {held}: a process has it open" in log
    assert not run.failed


def test_test_prefixed_dirs_go_after_a_day_others_wait_three_and_apple_folders_are_silent(
    tmp_path, monkeypatch
):
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp_prefix")
    root = tmp_path / "tmp"
    old = [make(root, f"{p}old", 2) for p in hygiene.TEST_PREFIXES]
    fresh = [make(root, f"{p}fresh", 0.5) for p in hygiene.TEST_PREFIXES]
    plain = make(root, "other-2-days", 2)
    held = make(root, "agent-task-bin-held", 2)
    apple = make(root, "com.apple.metadata", 30)
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys,time; f=open(sys.argv[1]); print('up',flush=True); time.sleep(60)",
            str(held / "data"),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "up"
        run = hygiene.Run(False, tmp_path / "log")
        hygiene.temp_dirs(run, hygiene.processes(), roots=[root])
    finally:
        holder.kill()
        holder.wait()
    log = (tmp_path / "log").read_text()
    assert not any(p.exists() for p in old)
    assert all(p.exists() for p in fresh) and plain.exists() and held.exists()
    assert apple.exists() and "com.apple" not in log and "FAIL" not in log
    assert f"skip tmp {held}: a process has it open" in log
    assert not run.failed


def test_dry_run_reports_and_removes_nothing(tmp_path, monkeypatch):
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp_dry")
    root = tmp_path / "tmp"
    old = make(root, "old", 10)
    run = hygiene.Run(True, tmp_path / "log")
    hygiene.temp_dirs(run, (set(), []), roots=[root])
    assert old.exists() and f"would remove tmp {old}" in (tmp_path / "log").read_text()


def test_another_users_dir_is_kept_and_named(tmp_path, monkeypatch):
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp_uid")
    root = tmp_path / "tmp"
    theirs = make(root, "theirs", 10)
    mine = os.getuid()
    monkeypatch.setattr(hygiene.os, "getuid", lambda: mine + 1)
    run = hygiene.Run(False, tmp_path / "log")
    hygiene.temp_dirs(run, (set(), []), roots=[root])
    assert (
        theirs.exists()
        and f"skip tmp {theirs}: owned by another user" in (tmp_path / "log").read_text()
    )


def test_restricted_flagged_dir_is_skipped_silently(tmp_path, monkeypatch):
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp_restricted")
    root = tmp_path / "tmp"
    sip = make(root, "SandboxHelper", 30)
    real = hygiene.Path.lstat

    class Flagged:
        st_flags = hygiene.SF_RESTRICTED

        def __init__(self, info):
            self._info = info

        def __getattr__(self, name):
            return getattr(self._info, name)

    monkeypatch.setattr(
        hygiene.Path, "lstat", lambda self: Flagged(real(self)) if self == sip else real(self)
    )
    removed = []
    monkeypatch.setattr(hygiene.shutil, "rmtree", lambda path, **_: removed.append(path))
    run = hygiene.Run(False, tmp_path / "log")
    hygiene.temp_dirs(run, (set(), []), roots=[root])
    assert removed == [] and sip.exists() and not run.failed
    log = tmp_path / "log"
    assert not log.exists() or "SandboxHelper" not in log.read_text()


def test_eperm_owned_dir_without_restricted_flag_still_fails(tmp_path, monkeypatch):
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp_eperm_owned")
    root = tmp_path / "tmp"
    owned = make(root, "owned", 30)

    def refuse(path, **_):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(hygiene.shutil, "rmtree", refuse)
    run = hygiene.Run(False, tmp_path / "log")
    hygiene.temp_dirs(run, (set(), []), roots=[root])
    assert run.failed and owned.exists()
    assert f"FAIL tmp {owned}: [Errno 1] Operation not permitted" in (tmp_path / "log").read_text()


def sweep_refusing(
    tmp_path, monkeypatch, name, *, code, platform="darwin", temp="var/folders/ab/cd/T"
):
    """Sweep a temp folder where removing `name` fails with `code`, beside a stale dir that goes."""
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp_refused")
    root = tmp_path / temp
    refused, stale = make(root, name, 30), make(root, "zz-stale", 30)
    real = hygiene.shutil.rmtree

    def rmtree(path, **_):
        if path == refused:
            raise OSError(code, os.strerror(code), str(path))
        real(path)

    monkeypatch.setattr(hygiene.shutil, "rmtree", rmtree)
    monkeypatch.setattr(hygiene.sys, "platform", platform)
    run = hygiene.Run(False, tmp_path / "log")
    hygiene.temp_dirs(run, (set(), []), roots=[root])
    log = (tmp_path / "log").read_text()
    assert refused.exists()
    assert not stale.exists() and f"removed tmp {stale}" in log  # the sweep went on past it
    return run, refused, log


@pytest.mark.parametrize("name", ["AudioComponentRegistrar", "mediaanalysisd-access", "studentd"])
def test_macos_daemon_dir_refused_with_eperm_is_named_and_the_round_passes(
    tmp_path, monkeypatch, name
):
    run, refused, log = sweep_refusing(tmp_path, monkeypatch, name, code=errno.EPERM)
    assert not run.failed and "FAIL" not in log
    assert f"skip tmp {refused}: macOS protects it" in log


@pytest.mark.parametrize(
    ("name", "case"),
    [
        ("studentd", {"code": errno.EACCES}),
        ("studentd", {"code": errno.EIO}),
        ("studentd", {"code": errno.EPERM, "platform": "linux"}),
        ("studentd", {"code": errno.EPERM, "temp": "var/tmp"}),
        ("agent-task-bin-x", {"code": errno.EPERM}),
    ],
    ids=["eacces", "eio", "linux", "outside-user-temp", "own-test-scratch"],
)
def test_any_other_refused_remove_still_fails_the_round(tmp_path, monkeypatch, name, case):
    run, refused, log = sweep_refusing(tmp_path, monkeypatch, name, **case)
    assert run.failed and f"FAIL tmp {refused}: " in log


def test_readonly_nested_temp_dir_is_removed_cleanly(tmp_path, monkeypatch):
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp_readonly")
    root = tmp_path / "tmp"
    readonly = root / "tmp.readonly"
    sub = readonly / "sub"
    sub.mkdir(parents=True)
    nested_file = sub / "file"
    nested_file.write_text("fixture")
    then = time.time() - 10 * DAY
    for item in (nested_file, sub, readonly):
        os.utime(item, (then, then))
    os.chmod(nested_file, 0o444)
    os.chmod(sub, 0o555)
    run = hygiene.Run(False, tmp_path / "log")
    try:
        hygiene.temp_dirs(run, (set(), []), roots=[root])
    finally:
        if sub.exists():
            os.chmod(sub, 0o755)
    log = (tmp_path / "log").read_text()
    assert not readonly.exists()
    assert f"removed tmp {readonly}" in log
    assert not run.failed


def test_0000_nested_temp_dir_is_removed_cleanly(tmp_path, monkeypatch):
    hygiene = load(tmp_path / "home", monkeypatch, "agent_hygiene_temp_0000")
    root = tmp_path / "tmp"
    locked = root / "tmp.locked"
    sub = locked / "sub"
    sub.mkdir(parents=True)
    nested_file = sub / "file"
    nested_file.write_text("fixture")
    then = time.time() - 10 * DAY
    for item in (nested_file, sub, locked):
        os.utime(item, (then, then))
    os.chmod(sub, 0o000)
    run = hygiene.Run(False, tmp_path / "log")
    try:
        hygiene.temp_dirs(run, (set(), []), roots=[root])
    finally:
        if sub.exists():
            os.chmod(sub, 0o755)
    log = (tmp_path / "log").read_text()
    assert not locked.exists()
    assert f"removed tmp {locked}" in log
    assert not run.failed
