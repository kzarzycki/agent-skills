"""#5010: `since` reads a process whose main thread alone ended as living, though `ps` calls it a zombie."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from approvals_harness import approvals

HEADLESS = (
    "import ctypes,threading,time\n"
    "threading.Thread(target=time.sleep,args=(60,)).start()\n"
    "ctypes.CDLL(None).pthread_exit(None)\n"
)


def until_zombie(pid: int) -> None:
    end = time.monotonic() + 10
    while Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z":
        assert time.monotonic() < end
        time.sleep(0.02)


@pytest.mark.skipif(not Path("/proc/self/task").is_dir(), reason="only Linux shows it as a zombie")
def test_a_process_without_its_main_thread_lives_and_a_zombie_does_not() -> None:
    headless = subprocess.Popen([sys.executable, "-c", HEADLESS], env=dict(os.environ))
    zombie = subprocess.Popen(["true"])
    try:
        until_zombie(headless.pid)
        until_zombie(zombie.pid)
        assert approvals.since(headless.pid)
        assert approvals.since(zombie.pid) is None
    finally:
        headless.kill()
        headless.wait()
        zombie.wait()
