from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
JOB_SCRIPT = ROOT / "loop" / "skills" / "engineering-loop" / "scripts" / "job.py"
VERIFIER_MD = ROOT / "loop" / "skills" / "engineering-loop" / "verifier.md"


def load_job_module() -> Any:
    spec = importlib.util.spec_from_file_location("job_helper", JOB_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def run_job(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(JOB_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def wait_for_file(path: Path, timeout: float = 5.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                return text
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {path}")


def pid_exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def is_locked(lock_path: Path) -> bool:
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def test_detached_setsid_child_is_fully_gone_after_stop(tmp_path: Path) -> None:
    record_path = tmp_path / "job.json"
    child_pid_file = tmp_path / "detached.pid"
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # Job spawns an intermediate child that calls os.setsid(), spawns a grandchild in that
    # new session, and exits immediately (so the grandchild is reparented and outside pgid).
    inner = (
        "import subprocess, sys\n"
        "from pathlib import Path\n"
        "grandchild = subprocess.Popen(\n"
        "    [sys.executable, '-c', 'import time; time.sleep(60)'],\n"
        "    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\n"
        ")\n"
        f"Path({str(child_pid_file)!r}).write_text(str(grandchild.pid), encoding='utf-8')\n"
    )
    script = (
        "import subprocess, sys, time\n"
        f"mid = subprocess.Popen([sys.executable, '-c', {inner!r}], start_new_session=True, "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "mid.wait()\n"
        "time.sleep(60)\n"
    )

    started = run_job(
        "start",
        "--record",
        str(record_path),
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        script,
    )
    assert started.returncode == 0, started.stderr
    record = json.loads(record_path.read_text(encoding="utf-8"))
    leader_pid = record["pid"]
    detached_pid = int(wait_for_file(child_pid_file))

    try:
        assert pid_exists(leader_pid)
        assert pid_exists(detached_pid)
        # Prove the detached child actually left the job's process group.
        assert os.getpgid(detached_pid) != record["pgid"]

        st = run_job("status", "--record", str(record_path))
        assert st.returncode == 0
        st_data = json.loads(st.stdout)
        assert leader_pid in st_data["alive_pids"]
        assert detached_pid in st_data["alive_pids"]

        stopped = run_job(
            "stop", "--record", str(record_path), "--timeout", "1.0", "--host-md", str(empty_host)
        )
        assert stopped.returncode == 0, stopped.stderr

        assert not pid_exists(leader_pid)
        assert not pid_exists(detached_pid)

        st_after = run_job("status", "--record", str(record_path))
        assert st_after.returncode == 1
        assert json.loads(st_after.stdout)["alive_pids"] == []
    finally:
        for p in (leader_pid, detached_pid):
            with contextlib.suppress(OSError):
                os.kill(p, signal.SIGKILL)


def test_broken_stderr_pipe_keeps_lock_until_group_is_gone(tmp_path: Path) -> None:
    record_path = tmp_path / "job.json"
    lock_path = tmp_path / "job.lock"
    child_pid_file = tmp_path / "group_child.pid"
    ready_file = tmp_path / "ready"
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # Leader spawns a sleeping child in the SAME process group, then writes to stderr until EPIPE/SIGPIPE.
    script = (
        "import os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        f"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        f"Path({str(child_pid_file)!r}).write_text(str(child.pid), encoding='utf-8')\n"
        f"Path({str(ready_file)!r}).write_text('ready', encoding='utf-8')\n"
        "while True:\n"
        "    sys.stderr.write('x' * 4096 + '\\n')\n"
        "    sys.stderr.flush()\n"
        "    time.sleep(0.02)\n"
    )

    proc = subprocess.Popen(
        [
            sys.executable,
            str(JOB_SCRIPT),
            "start",
            "--record",
            str(record_path),
            "--lock",
            str(lock_path),
            "--host-md",
            str(empty_host),
            "--inherit-stdio",
            "--",
            sys.executable,
            "-c",
            script,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert proc.wait(timeout=10) == 0
    record = json.loads(record_path.read_text(encoding="utf-8"))
    leader_pid = record["pid"]
    child_pid = int(wait_for_file(child_pid_file))
    wait_for_file(ready_file)

    try:
        assert is_locked(lock_path), "lock should be held while job is running"

        # Break the job's stderr pipe: leader dies from BrokenPipeError/SIGPIPE,
        # while its child in the process group keeps running.
        assert proc.stderr is not None
        proc.stderr.close()

        deadline = time.monotonic() + 5.0
        while pid_exists(leader_pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not pid_exists(leader_pid), "leader should have exited after broken stderr pipe"
        assert pid_exists(child_pid), "group child should still be alive"

        # Give the guardian a moment to notice the leader exited; lock MUST remain held.
        time.sleep(0.2)
        assert is_locked(lock_path), "lock must stay held until the whole group is gone"

        stopped = run_job(
            "stop", "--record", str(record_path), "--timeout", "1.0", "--host-md", str(empty_host)
        )
        assert stopped.returncode == 0, stopped.stderr
        assert not pid_exists(child_pid)
        assert not is_locked(lock_path), "lock must be released once the group is gone"
    finally:
        for p in (leader_pid, child_pid, record.get("guardian_pid")):
            if isinstance(p, int):
                with contextlib.suppress(OSError):
                    os.kill(p, signal.SIGKILL)


def test_refuses_host_md_protected_target_and_unrecorded_pid(tmp_path: Path) -> None:
    host_md = tmp_path / "host.md"
    host_md.write_text(
        "# Host notes\n- Protected: broker-gateway\nProtected: `special-marker-token`\n",
        encoding="utf-8",
    )
    empty_host = tmp_path / "empty-host.md"
    empty_host.write_text("", encoding="utf-8")

    # 1. `start` refuses a protected target in host.md.
    blocked_rec = tmp_path / "blocked.json"
    res_start = run_job(
        "start",
        "--record",
        str(blocked_rec),
        "--host-md",
        str(host_md),
        "--",
        "broker-gateway",
        "--serve",
    )
    assert res_start.returncode == 2
    assert "protected target" in res_start.stderr.lower()
    assert not blocked_rec.exists()

    # 2. Start a real job whose command carries a token we then protect in host.md.
    rec_path = tmp_path / "real.json"
    started = run_job(
        "start",
        "--record",
        str(rec_path),
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        "import time; time.sleep(60)",
        "special-marker-token",
    )
    assert started.returncode == 0, started.stderr
    rec = json.loads(rec_path.read_text(encoding="utf-8"))

    # Spawn an unrelated process NOT in the record.
    unrelated = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # `stop` refuses when the recorded command matches host.md.
        refused_host = run_job("stop", "--record", str(rec_path), "--host-md", str(host_md))
        assert refused_host.returncode == 2
        assert "protected target" in refused_host.stderr.lower()
        assert pid_exists(rec["pid"]), "protected job must still be alive"

        # `stop` refuses a PID not in the record.
        refused_pid = run_job(
            "stop",
            "--record",
            str(rec_path),
            "--pid",
            str(unrelated.pid),
            "--host-md",
            str(empty_host),
        )
        assert refused_pid.returncode == 2
        assert "not in record" in refused_pid.stderr.lower()
        assert pid_exists(unrelated.pid), "unrelated process must not be signaled"
        assert pid_exists(rec["pid"]), "recorded job must not be signaled on refusal"

        # `stop` refuses a PGID not in the record.
        refused_pgid = run_job(
            "stop",
            "--record",
            str(rec_path),
            "--pgid",
            str(os.getpgid(unrelated.pid)),
            "--host-md",
            str(empty_host),
        )
        assert refused_pgid.returncode == 2
        assert "not in record" in refused_pgid.stderr.lower()
        assert pid_exists(unrelated.pid)
    finally:
        run_job("stop", "--record", str(rec_path), "--timeout", "1.0", "--host-md", str(empty_host))
        unrelated.kill()
        unrelated.wait()


def test_stop_never_signals_its_own_callers_group(tmp_path: Path) -> None:
    record_path = tmp_path / "self_group.json"
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # Run a child in its own session that writes its OWN pgid into the record and invokes `stop`.
    # If `stop` signaled the caller's group, the child would receive SIGTERM and fail.
    caller_script = (
        "import json, os, signal, subprocess, sys\n"
        "from pathlib import Path\n"
        "got_signal = []\n"
        "signal.signal(signal.SIGTERM, lambda s, f: got_signal.append(s))\n"
        f"rec_path = Path({str(record_path)!r})\n"
        "rec_path.write_text(json.dumps({\n"
        "    'job_id': 'job-caller-test',\n"
        "    'pid': os.getpid(),\n"
        "    'pgid': os.getpgrp(),\n"
        "    'pids': [os.getpid()],\n"
        "    'guardian_pid': 99999999,\n"
        "    'guardian_pgid': 99999999,\n"
        "    'command': ['sleep', '60'],\n"
        "}), encoding='utf-8')\n"
        f"res = subprocess.run([sys.executable, {str(JOB_SCRIPT)!r}, 'stop', '--record', str(rec_path), "
        f"'--host-md', {str(empty_host)!r}], capture_output=True, text=True)\n"
        "assert res.returncode == 2, f'expected 2, got {res.returncode}: {res.stderr}'\n"
        "assert 'caller' in res.stderr.lower(), res.stderr\n"
        "assert not got_signal, f'caller received signal: {got_signal}'\n"
    )
    res = subprocess.run(
        [sys.executable, "-c", caller_script],
        capture_output=True,
        text=True,
        start_new_session=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr


def test_bsd_ps_eww_fallback_matches_job_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify the macOS (no /proc) environment scan parses `ps eww` output."""
    job = load_job_module()
    monkeypatch.setattr(job.Path, "is_dir", lambda self: str(self) != "/proc")

    fake_out = (
        "  101 /usr/bin/python3 worker.py PATH=/usr/bin AGENT_JOB_ID=job-abc123 HOME=/tmp\n"
        "  102 /usr/bin/python3 other.py AGENT_JOB_ID=job-abc1234\n"
        "  103 /usr/bin/sleep 60 AGENT_JOB_ID=job-abc123\n"
    )
    monkeypatch.setattr(
        job.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 0, stdout=fake_out, stderr=""),
    )
    assert job.pids_with_job_id("job-abc123") == {101, 103}


def test_verifier_md_uses_job_helper_and_checklist_line() -> None:
    text = " ".join(VERIFIER_MD.read_text(encoding="utf-8").split())
    assert "scripts/job.py start" in text
    assert "scripts/job.py stop" in text
    assert "perl -MPOSIX=setsid" not in text
    assert "Every long-lived process the change starts goes through `scripts/job.py`" in text
