from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
JOB_SCRIPT = ROOT / "loop" / "skills" / "engineering-loop" / "scripts" / "job.py"
SKILL_MD = ROOT / "loop" / "skills" / "engineering-loop" / "SKILL.md"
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
    assert "SKILL.md, Long-lived processes go through `scripts/job.py`" in text


def test_skill_md_rules_for_every_role_requires_job_helper() -> None:
    raw = SKILL_MD.read_text(encoding="utf-8")
    _, after = raw.split("## Rules for every role", 1)
    rules_section = after.split("\n## ", 1)[0]
    text = " ".join(rules_section.split())
    assert "Long-lived processes go through `scripts/job.py`" in text
    assert "scripts/job.py start" in text
    assert "scripts/job.py stop --record" in text
    assert "verifier.md, A long or locked run is detached" in text


def test_stale_record_refuses_to_signal_reused_pgid_or_guardian_pid(tmp_path: Path) -> None:
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # 1. Run a real short-lived job to completion so we have a genuine exited record.
    record_path = tmp_path / "exited.json"
    started = run_job(
        "start",
        "--record",
        str(record_path),
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        "pass",
    )
    assert started.returncode == 0, started.stderr

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        data = json.loads(record_path.read_text(encoding="utf-8"))
        if data.get("status") == "exited":
            break
        time.sleep(0.05)
    exited_rec = json.loads(record_path.read_text(encoding="utf-8"))
    assert exited_rec["status"] == "exited"

    # Spawn an unrelated process in its own session to simulate PGID / PID reuse.
    unrelated = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        unrelated_pgid = os.getpgid(unrelated.pid)

        # Case A: Exited record whose PGID is now reused by an unrelated group.
        reused_exited = {
            **exited_rec,
            "pid": unrelated.pid,
            "pgid": unrelated_pgid,
            "pids": [unrelated.pid],
        }
        exited_reused_path = tmp_path / "reused_exited.json"
        exited_reused_path.write_text(json.dumps(reused_exited), encoding="utf-8")
        res_exited = run_job(
            "stop", "--record", str(exited_reused_path), "--host-md", str(empty_host)
        )
        assert res_exited.returncode == 2, res_exited.stderr
        assert "stale" in res_exited.stderr.lower()
        assert pid_exists(unrelated.pid), "unrelated process must not be signaled by exited record"

        # Case B: Record still marked running (e.g. guardian crashed), but leader_start_id mismatches.
        reused_running = {
            **reused_exited,
            "status": "running",
            "leader_start_id": "proc:0",
            "guardian_pid": 99999999,
            "guardian_pgid": 99999999,
        }
        running_reused_path = tmp_path / "reused_running.json"
        running_reused_path.write_text(json.dumps(reused_running), encoding="utf-8")
        res_running = run_job(
            "stop", "--record", str(running_reused_path), "--host-md", str(empty_host)
        )
        assert res_running.returncode == 2, res_running.stderr
        assert "stale" in res_running.stderr.lower()
        assert pid_exists(unrelated.pid), (
            "unrelated process must not be signaled on start-id mismatch"
        )

        # Case C: Queued (waiting_lock) record whose guardian_pid was reused by an unrelated process.
        reused_queued = {
            "job_id": "job-queued-stale",
            "pid": None,
            "pgid": None,
            "pids": [],
            "guardian_pid": unrelated.pid,
            "guardian_pgid": unrelated_pgid,
            "guardian_start_id": "proc:0",
            "leader_start_id": None,
            "command": ["sleep", "60"],
            "status": "waiting_lock",
        }
        queued_reused_path = tmp_path / "reused_queued.json"
        queued_reused_path.write_text(json.dumps(reused_queued), encoding="utf-8")
        res_queued = run_job(
            "stop", "--record", str(queued_reused_path), "--host-md", str(empty_host)
        )
        assert res_queued.returncode == 2, res_queued.stderr
        assert "stale" in res_queued.stderr.lower()
        assert pid_exists(unrelated.pid), (
            "unrelated process must not be signaled by stale queued record"
        )
    finally:
        unrelated.kill()
        unrelated.wait()


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="PR_SET_CHILD_SUBREAPER tracking of env-clearing orphans is Linux-only",
)
def test_detached_env_clearing_child_is_tracked_by_lock_and_stop(tmp_path: Path) -> None:
    record_path = tmp_path / "env_clear.json"
    lock_path = tmp_path / "env_clear.lock"
    child_pid_file = tmp_path / "env_clear_child.pid"
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # Leader spawns a detached child (new session) with a clean environment (no AGENT_JOB_ID),
    # then the leader exits immediately so the child is reparented to the guardian subreaper.
    script = (
        "import subprocess, sys\n"
        "from pathlib import Path\n"
        "child = subprocess.Popen(\n"
        "    [sys.executable, '-c', 'import time; time.sleep(60)'],\n"
        "    start_new_session=True,\n"
        "    env={'PATH': '/usr/bin:/bin'},\n"
        "    stdin=subprocess.DEVNULL,\n"
        "    stdout=subprocess.DEVNULL,\n"
        "    stderr=subprocess.DEVNULL,\n"
        ")\n"
        f"Path({str(child_pid_file)!r}).write_text(str(child.pid), encoding='utf-8')\n"
    )

    started = run_job(
        "start",
        "--record",
        str(record_path),
        "--lock",
        str(lock_path),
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
    child_pid = int(wait_for_file(child_pid_file))

    try:
        # Wait for the leader to exit while the detached env-cleared child keeps running.
        deadline = time.monotonic() + 5.0
        while pid_exists(leader_pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not pid_exists(leader_pid), "leader should have exited"
        assert pid_exists(child_pid), "detached env-cleared child should still be alive"
        assert os.getpgid(child_pid) != record["pgid"]

        # Confirm AGENT_JOB_ID is truly absent from the child's environment.
        environ_bytes = Path(f"/proc/{child_pid}/environ").read_bytes()
        assert b"AGENT_JOB_ID=" not in environ_bytes

        # Give the guardian a moment to notice leader exit; lock MUST remain held.
        time.sleep(0.2)
        assert is_locked(lock_path), "lock must stay held while detached env-cleared child is alive"

        st = run_job("status", "--record", str(record_path))
        assert st.returncode == 0
        st_data = json.loads(st.stdout)
        assert child_pid in st_data["alive_pids"]

        stopped = run_job(
            "stop", "--record", str(record_path), "--timeout", "1.0", "--host-md", str(empty_host)
        )
        assert stopped.returncode == 0, stopped.stderr
        assert not pid_exists(child_pid), "detached env-cleared child must be gone after stop"
        assert not is_locked(lock_path), "lock must be released once detached child is gone"
    finally:
        for p in (leader_pid, child_pid, record.get("guardian_pid")):
            if isinstance(p, int):
                with contextlib.suppress(OSError):
                    os.kill(p, signal.SIGKILL)


def test_bsd_process_start_id_fallback_uses_ps_lstart(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify the macOS (no /proc) start-time identity reads `ps -p <pid> -o lstart=`."""
    job = load_job_module()
    monkeypatch.setattr(job.Path, "is_dir", lambda self: False)
    monkeypatch.setattr(
        job.subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            a[0], 0, stdout="  Sat Nov 28 22:52:28 2026\n", stderr=""
        ),
    )
    assert job.process_start_id(12345) == "lstart:Sat Nov 28 22:52:28 2026"


OMNIGENT_AGENT_SCRIPT = (
    ROOT / "omnigent" / "skills" / "omnigent-agents" / "scripts" / "omnigent_agent.py"
)


def test_started_job_does_not_inherit_ignored_sigterm(tmp_path: Path) -> None:
    """F2: a started job must inherit default SIGTERM (not SIG_IGN) and exit gracefully on stop."""
    record_path = tmp_path / "sig.json"
    out_file = tmp_path / "sigterm.txt"
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # 1. Check initial SIGTERM disposition in the started process.
    probe = (
        "import signal\n"
        "from pathlib import Path\n"
        f"Path({str(out_file)!r}).write_text(str(int(signal.getsignal(signal.SIGTERM))), encoding='utf-8')\n"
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
        probe,
    )
    assert started.returncode == 0, started.stderr
    assert int(wait_for_file(out_file)) == int(signal.SIG_DFL)

    # 2. A sleeping job stopped with a long --timeout must exit promptly on SIGTERM (not wait for SIGKILL).
    grace_rec = tmp_path / "grace.json"
    started2 = run_job(
        "start",
        "--record",
        str(grace_rec),
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        "import time; time.sleep(60)",
    )
    assert started2.returncode == 0, started2.stderr
    rec2 = json.loads(grace_rec.read_text(encoding="utf-8"))
    try:
        t0 = time.monotonic()
        stopped = run_job(
            "stop", "--record", str(grace_rec), "--timeout", "5.0", "--host-md", str(empty_host)
        )
        elapsed = time.monotonic() - t0
        assert stopped.returncode == 0, stopped.stderr
        assert elapsed < 3.0, f"stop waited {elapsed:.2f}s (likely SIGKILL instead of SIGTERM)"
        assert not pid_exists(rec2["pid"])
    finally:
        with contextlib.suppress(OSError):
            os.kill(rec2["pid"], signal.SIGKILL)


def test_signal_exit_code_normalized_for_wait_for_and_lock_released_before_on_exit(
    tmp_path: Path,
) -> None:
    """F3: signal exit codes normalize to 128+sig for wait-for, and --lock unlocks before --on-exit."""
    record_path = tmp_path / "job.json"
    log_path = tmp_path / "job.log"
    pid_path = tmp_path / "job.pid"
    lock_path = tmp_path / "job.lock"
    probe_file = tmp_path / "on_exit_probe.txt"
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # --on-exit checks whether lock_path is already unlocked, then runs omnigent_agent.py wait-for.
    probe_script = tmp_path / "on_exit_probe.py"
    probe_script.write_text(
        "import fcntl, os, subprocess, sys\n"
        "from pathlib import Path\n"
        f"lock = Path({str(lock_path)!r})\n"
        "fd = os.open(str(lock), os.O_CREAT | os.O_RDWR, 0o666)\n"
        "try:\n"
        "    try:\n"
        "        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "        lock_state = 'unlocked'\n"
        "        fcntl.flock(fd, fcntl.LOCK_UN)\n"
        "    except BlockingIOError:\n"
        "        lock_state = 'locked'\n"
        "finally:\n"
        "    os.close(fd)\n"
        f"pid = Path({str(pid_path)!r}).read_text().strip()\n"
        f"wf = subprocess.run([sys.executable, {str(OMNIGENT_AGENT_SCRIPT)!r}, 'wait-for', "
        f"'--log', {str(log_path)!r}, '--pid', pid, '--budget', '3', '--stall', '0'], "
        "capture_output=True, text=True, check=False)\n"
        f"Path({str(probe_file)!r}).write_text(f'{{lock_state}} {{wf.returncode}}\\n', encoding='utf-8')\n",
        encoding="utf-8",
    )
    on_exit_cmd = f"{shlex.quote(sys.executable)} {shlex.quote(str(probe_script))}"

    started = run_job(
        "start",
        "--record",
        str(record_path),
        "--log",
        str(log_path),
        "--pid-file",
        str(pid_path),
        "--lock",
        str(lock_path),
        "--on-exit",
        on_exit_cmd,
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        "import time; time.sleep(60)",
    )
    assert started.returncode == 0, started.stderr
    rec = json.loads(record_path.read_text(encoding="utf-8"))
    try:
        t0 = time.monotonic()
        stopped = run_job(
            "stop", "--record", str(record_path), "--timeout", "1.0", "--host-md", str(empty_host)
        )
        elapsed = time.monotonic() - t0
        assert stopped.returncode == 0, stopped.stderr
        assert elapsed < 3.0, f"stop took {elapsed:.2f}s (deadlocked on --on-exit)"

        final_rec = json.loads(record_path.read_text(encoding="utf-8"))
        assert final_rec["exit_code"] == 143
        log_lines = [line.strip() for line in log_path.read_text(encoding="utf-8").splitlines()]
        assert "exit 143" in log_lines, f"expected 'exit 143' in log, got {log_lines!r}"

        probe_out = wait_for_file(probe_file, timeout=3.0)
        assert probe_out == "unlocked 143", f"unexpected --on-exit probe: {probe_out!r}"
        assert not is_locked(lock_path)
    finally:
        for p in (rec.get("pid"), rec.get("guardian_pid")):
            if isinstance(p, int):
                with contextlib.suppress(OSError):
                    os.kill(p, signal.SIGKILL)


def test_wait_for_stall_kill_stops_job_group_and_holds_lock_until_gone(tmp_path: Path) -> None:
    """F4: stall kill (SIGTERM to guardian) stops the job group and frees lock only after group exits."""
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # Part A: wait-for stall kill on a job with a child in its group kills the whole job group.
    rec_a = tmp_path / "stall_a.json"
    log_a = tmp_path / "stall_a.log"
    pid_a = tmp_path / "stall_a.pid"
    lock_a = tmp_path / "stall_a.lock"
    child_pid_file = tmp_path / "child_a.pid"
    script_a = (
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        f"Path({str(child_pid_file)!r}).write_text(str(child.pid), encoding='utf-8')\n"
        "print('started', flush=True)\n"
        "time.sleep(60)\n"
    )
    started_a = run_job(
        "start",
        "--record",
        str(rec_a),
        "--log",
        str(log_a),
        "--pid-file",
        str(pid_a),
        "--lock",
        str(lock_a),
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        script_a,
    )
    assert started_a.returncode == 0, started_a.stderr
    data_a = json.loads(rec_a.read_text(encoding="utf-8"))
    child_a = int(wait_for_file(child_pid_file))
    try:
        wf = subprocess.run(
            [
                sys.executable,
                str(OMNIGENT_AGENT_SCRIPT),
                "wait-for",
                "--log",
                str(log_a),
                "--pid",
                str(pid_a),
                "--budget",
                "10",
                "--stall",
                "1",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert wf.returncode == 1, (
            f"expected stall exit 1, got {wf.returncode}: {wf.stdout} {wf.stderr}"
        )
        assert "stalled:" in wf.stdout
        assert not pid_exists(data_a["guardian_pid"]), "guardian should have exited"
        assert not pid_exists(data_a["pid"]), "hung job leader must be gone after stall kill"
        assert not pid_exists(child_a), "hung job child must be gone after stall kill"
        assert not is_locked(lock_a), "lock must be released after job group is gone"
    finally:
        for p in (data_a.get("pid"), child_a, data_a.get("guardian_pid")):
            if isinstance(p, int):
                with contextlib.suppress(OSError):
                    os.kill(p, signal.SIGKILL)

    # Part B: a job that ignores SIGTERM is escalated to SIGKILL by the guardian before wait-for's
    # own SIGKILL fires, and a job that handles SIGTERM slowly sees the lock stay held until it exits.
    rec_b = tmp_path / "stall_b.json"
    log_b = tmp_path / "stall_b.log"
    pid_b = tmp_path / "stall_b.pid"
    lock_b = tmp_path / "stall_b.lock"
    ready_b = tmp_path / "ready_b"
    lock_obs = tmp_path / "lock_obs.txt"
    script_b = (
        "import fcntl, os, signal, sys, time\n"
        "from pathlib import Path\n"
        f"lock = Path({str(lock_b)!r})\n"
        "def check_locked():\n"
        "    fd = os.open(str(lock), os.O_CREAT | os.O_RDWR, 0o666)\n"
        "    try:\n"
        "        try:\n"
        "            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "            fcntl.flock(fd, fcntl.LOCK_UN)\n"
        "            return 'unlocked'\n"
        "        except BlockingIOError:\n"
        "            return 'locked'\n"
        "    finally:\n"
        "        os.close(fd)\n"
        "def on_term(s, f):\n"
        "    first = check_locked()\n"
        "    time.sleep(0.3)\n"
        "    second = check_locked()\n"
        f"    Path({str(lock_obs)!r}).write_text(f'{{first}} {{second}}', encoding='utf-8')\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, on_term)\n"
        f"Path({str(ready_b)!r}).write_text('ready', encoding='utf-8')\n"
        "while True:\n"
        "    time.sleep(0.1)\n"
    )
    started_b = run_job(
        "start",
        "--record",
        str(rec_b),
        "--log",
        str(log_b),
        "--pid-file",
        str(pid_b),
        "--lock",
        str(lock_b),
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        script_b,
    )
    assert started_b.returncode == 0, started_b.stderr
    data_b = json.loads(rec_b.read_text(encoding="utf-8"))
    wait_for_file(ready_b)
    try:
        os.kill(data_b["guardian_pid"], signal.SIGTERM)
        obs = wait_for_file(lock_obs, timeout=5.0)
        assert obs == "locked locked", f"lock dropped before job finished exiting: {obs!r}"
        deadline = time.monotonic() + 5.0
        while pid_exists(data_b["guardian_pid"]) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not pid_exists(data_b["pid"])
        assert not pid_exists(data_b["guardian_pid"])
        assert not is_locked(lock_b)
    finally:
        for p in (data_b.get("pid"), data_b.get("guardian_pid")):
            if isinstance(p, int):
                with contextlib.suppress(OSError):
                    os.kill(p, signal.SIGKILL)

    # Part C: a job that ignores SIGTERM completely is escalated to SIGKILL by the guardian
    # during a wait-for stall kill before wait-for kills the guardian.
    rec_c = tmp_path / "stall_c.json"
    log_c = tmp_path / "stall_c.log"
    pid_c = tmp_path / "stall_c.pid"
    lock_c = tmp_path / "stall_c.lock"
    ready_c = tmp_path / "ready_c"
    script_c = (
        "import signal, time\n"
        "from pathlib import Path\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        f"Path({str(ready_c)!r}).write_text('ready', encoding='utf-8')\n"
        "time.sleep(60)\n"
    )
    started_c = run_job(
        "start",
        "--record",
        str(rec_c),
        "--log",
        str(log_c),
        "--pid-file",
        str(pid_c),
        "--lock",
        str(lock_c),
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        script_c,
    )
    assert started_c.returncode == 0, started_c.stderr
    data_c = json.loads(rec_c.read_text(encoding="utf-8"))
    wait_for_file(ready_c)
    try:
        wf_c = subprocess.run(
            [
                sys.executable,
                str(OMNIGENT_AGENT_SCRIPT),
                "wait-for",
                "--log",
                str(log_c),
                "--pid",
                str(pid_c),
                "--budget",
                "10",
                "--stall",
                "1",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert wf_c.returncode == 1, f"expected stall exit 1, got {wf_c.returncode}: {wf_c.stdout}"
        assert "stalled:" in wf_c.stdout
        assert not pid_exists(data_c["pid"]), "SIGTERM-ignoring job must be SIGKILLed on stall"
        assert not pid_exists(data_c["guardian_pid"]), "guardian must exit after job is killed"
        assert not is_locked(lock_c), "lock must be released after job is gone"
    finally:
        for p in (data_c.get("pid"), data_c.get("guardian_pid")):
            if isinstance(p, int):
                with contextlib.suppress(OSError):
                    os.kill(p, signal.SIGKILL)


def test_uncontended_lock_writes_lock_and_locked_log_lines(tmp_path: Path) -> None:
    """F5: uncontended --lock must still write `lock <path>` and `locked` so wait-for applies gate_stall."""
    record_path = tmp_path / "gate.json"
    log_path = tmp_path / "gate.log"
    lock_path = tmp_path / "gate.lock"
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    started = run_job(
        "start",
        "--record",
        str(record_path),
        "--log",
        str(log_path),
        "--lock",
        str(lock_path),
        "--host-md",
        str(empty_host),
        "--",
        sys.executable,
        "-c",
        "print('ok')",
    )
    assert started.returncode == 0, started.stderr
    rec = json.loads(record_path.read_text(encoding="utf-8"))

    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        cur = json.loads(record_path.read_text(encoding="utf-8"))
        if cur.get("status") == "exited":
            break
        time.sleep(0.05)

    lines = [
        line.strip() for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    run_line = f"run {rec['guardian_pid']}"
    lock_line = f"lock {lock_path.resolve()}"
    assert run_line in lines, lines
    assert lock_line in lines, lines
    assert "locked" in lines, lines
    assert lines.index(run_line) < lines.index(lock_line) < lines.index("locked")
    assert "exit 0" in lines


def test_stop_during_waiting_lock_to_running_transition_stops_job(tmp_path: Path) -> None:
    """F6: stop on a waiting_lock record that transitioned to running must stop the job or fail non-zero."""
    record_path = tmp_path / "queued.json"
    snapped_path = tmp_path / "snapped_waiting.json"
    lock_path = tmp_path / "shared.lock"
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # Hold the lock so the job starts in waiting_lock.
    lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    rec_running: dict[str, Any] = {}
    try:
        started = run_job(
            "start",
            "--record",
            str(record_path),
            "--lock",
            str(lock_path),
            "--host-md",
            str(empty_host),
            "--",
            sys.executable,
            "-c",
            "import time; time.sleep(60)",
        )
        assert started.returncode == 0, started.stderr
        waiting_rec = json.loads(record_path.read_text(encoding="utf-8"))
        assert waiting_rec["status"] == "waiting_lock"
        assert waiting_rec["pid"] is None
        snapped_path.write_text(json.dumps(waiting_rec), encoding="utf-8")

        # Release the lock and wait until the guardian spawns the job and updates record_path.
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)
        lock_fd = -1

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            cur = json.loads(record_path.read_text(encoding="utf-8"))
            if cur.get("status") == "running" and isinstance(cur.get("pid"), int):
                rec_running = cur
                break
            time.sleep(0.05)
        assert rec_running, "job never transitioned from waiting_lock to running"
        assert pid_exists(rec_running["pid"])

        # Invoke stop with the snapped waiting_lock record: must actually stop the running job!
        stopped = run_job(
            "stop",
            "--record",
            str(snapped_path),
            "--timeout",
            "1.0",
            "--host-md",
            str(empty_host),
        )
        assert stopped.returncode == 0, stopped.stderr
        assert not pid_exists(rec_running["pid"]), "job must not survive stop after transition"
        assert not pid_exists(rec_running["guardian_pid"]), "guardian must be gone after stop"
        assert not is_locked(lock_path), "lock must be released after stop"
    finally:
        if lock_fd >= 0:
            with contextlib.suppress(OSError):
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            with contextlib.suppress(OSError):
                os.close(lock_fd)
        for p in (rec_running.get("pid"), rec_running.get("guardian_pid")):
            if isinstance(p, int):
                with contextlib.suppress(OSError):
                    os.kill(p, signal.SIGKILL)


def test_stop_returns_nonzero_if_guardian_remains_alive_past_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F6: stop must return non-zero if the owned guardian is still alive after waiting."""
    job = load_job_module()
    monkeypatch.setattr(job, "GUARDIAN_WAIT_SECONDS", 0.2)
    empty_host = tmp_path / "host.md"
    empty_host.write_text("", encoding="utf-8")

    # Spawn a dummy process whose cmdline contains `_guard` and the job_id and that ignores SIGTERM.
    job_id = "job-stuck-guardian"
    stuck = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)",
            "_guard",
            job_id,
        ],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        # Wait briefly so the dummy process installs SIG_IGN before stop runs.
        time.sleep(0.2)
        g_start_id = job.process_start_id(stuck.pid)
        rec_path = tmp_path / "stuck.json"
        rec_path.write_text(
            json.dumps(
                {
                    "job_id": job_id,
                    "pid": None,
                    "pgid": None,
                    "pids": [],
                    "guardian_pid": stuck.pid,
                    "guardian_pgid": os.getpgid(stuck.pid),
                    "guardian_start_id": g_start_id,
                    "leader_start_id": None,
                    "command": ["sleep", "60"],
                    "status": "waiting_lock",
                }
            ),
            encoding="utf-8",
        )
        rc = job.main(
            ["stop", "--record", str(rec_path), "--timeout", "0.2", "--host-md", str(empty_host)]
        )
        assert rc != 0, "stop must fail non-zero when queued guardian stays alive past timeout"

        # Also verify the post-stop guardian wait returns non-zero when a running job's guardian hangs.
        rec_running_path = tmp_path / "stuck_running.json"
        rec_running_path.write_text(
            json.dumps(
                {
                    "job_id": job_id,
                    "pid": 99999998,
                    "pgid": 99999998,
                    "pids": [99999998],
                    "guardian_pid": stuck.pid,
                    "guardian_pgid": os.getpgid(stuck.pid),
                    "guardian_start_id": g_start_id,
                    "leader_start_id": "proc:0",
                    "command": ["sleep", "60"],
                    "status": "running",
                }
            ),
            encoding="utf-8",
        )
        rc_running = job.main(
            [
                "stop",
                "--record",
                str(rec_running_path),
                "--timeout",
                "0.2",
                "--host-md",
                str(empty_host),
            ]
        )
        assert rc_running != 0, "stop must fail non-zero when running job's guardian stays alive"
    finally:
        stuck.kill()
        stuck.wait()


def test_matches_protected_multi_word_target_inside_sh_c(tmp_path: Path) -> None:
    """F7: multi-word Protected: target in host.md must also be refused inside `sh -c`."""
    job = load_job_module()
    targets = ["launchctl stop", "broker-gateway"]

    assert (
        job.matches_protected(["sh", "-c", "echo launchctl stop foo"], targets) == "launchctl stop"
    )
    assert (
        job.matches_protected(["sh", "-c", "/bin/launchctl stop foo"], targets) == "launchctl stop"
    )
    assert (
        job.matches_protected(["sh", "-c", "echo $(launchctl stop foo)"], targets)
        == "launchctl stop"
    )
    assert job.matches_protected(["sh", "-c", "launchctl 'stop' foo"], targets) == "launchctl stop"
    assert (
        job.matches_protected(["sh", "-c", "broker-gateway; echo hi"], targets) == "broker-gateway"
    )

    # Negative cases: no false positives on partial words or non-contiguous commands.
    assert job.matches_protected(["sh", "-c", "echo my-launchctl stop"], targets) is None
    assert job.matches_protected(["sh", "-c", "echo launchctl stopper"], targets) is None
    assert job.matches_protected(["sh", "-c", "echo launchctl list stop"], targets) is None
    assert job.matches_protected(["sh", "-c", "echo launchctl; stop"], targets) is None

    # End-to-end CLI check.
    host_md = tmp_path / "host.md"
    host_md.write_text("- Protected: launchctl stop\n", encoding="utf-8")
    rec_path = tmp_path / "blocked_sh.json"
    res = run_job(
        "start",
        "--record",
        str(rec_path),
        "--host-md",
        str(host_md),
        "--",
        "sh",
        "-c",
        "echo launchctl stop foo",
    )
    assert res.returncode == 2
    assert "protected target" in res.stderr.lower()
    assert not rec_path.exists()
