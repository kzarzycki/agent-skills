"""wait-for --log --pid ends only on `loop-exit <pid> <n>` while the run lives, so a command
printing `exit 0` never ends the wait early (#1607); once the pid is gone, a final bare `exit <n>`
line still counts for logs written by the old recipe."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_omnigent_agent import omnigent_agent as oa

REPO = Path(__file__).resolve().parents[2]
JOB_PY = REPO / "agents/skills/orchestrating-agents/scripts/job.py"

LEGACY_RECIPE_PATTERNS = (
    re.compile(r'echo\s+"exit \$\?"'),
    re.compile(r"echo\s+'exit \$\?'"),
    re.compile(r'safe_append_log\([^,]+,\s*f?["\']exit\s+'),
)


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_live_pid_ignores_bare_exit_0_from_command(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oa, "WAIT_FOR_EVERY", 0.01)
    log, pidfile = tmp_path / "run.log", tmp_path / "pid"
    run = subprocess.Popen(["sleep", "30"])
    try:
        pidfile.write_text(f"{run.pid}\n")
        log.write_text(f"run {run.pid}\nexit 0\n")
        rc = oa.main(["wait-for", "--log", str(log), "--pid", str(pidfile), "--budget", "0.05"])
        assert rc == 6
        assert capsys.readouterr().out == "still running\nexit 0\n"
    finally:
        run.kill()
        run.wait()


def test_live_pid_ends_on_matching_loop_exit_0_and_3(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oa, "WAIT_FOR_EVERY", 0.01)
    log, pidfile = tmp_path / "run.log", tmp_path / "pid"
    run = subprocess.Popen(["sleep", "30"])
    try:
        pidfile.write_text(f"{run.pid}\n")
        argv = ["wait-for", "--log", str(log), "--pid", str(pidfile), "--budget", "30"]

        log.write_text(f"run {run.pid}\nexit 0\n3 passed\nloop-exit {run.pid} 0\n")
        assert oa.main(argv) == 0
        assert capsys.readouterr().out == "exit 0\n3 passed\n"

        log.write_text(f"run {run.pid}\nexit 0\nFAILED test_x\nloop-exit {run.pid} 3\n")
        assert oa.main(argv) == 3
        out = capsys.readouterr().out.splitlines()
        assert out == ["exit 3", "exit 0", "FAILED test_x"]
    finally:
        run.kill()
        run.wait()


def test_other_pid_loop_exit_is_ignored(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oa, "WAIT_FOR_EVERY", 0.01)
    log, pidfile = tmp_path / "run.log", tmp_path / "pid"
    run = subprocess.Popen(["sleep", "30"])
    other_pid = run.pid + 1
    try:
        pidfile.write_text(f"{run.pid}\n")
        log.write_text(f"run {run.pid}\nloop-exit {other_pid} 0\n")
        rc = oa.main(["wait-for", "--log", str(log), "--pid", str(pidfile), "--budget", "0.05"])
        assert rc == 6
        assert capsys.readouterr().out.startswith("still running\n")
    finally:
        run.kill()
        run.wait()

    # Once the pid is gone, another pid's loop-exit still does not count as an exit line.
    rc = oa.main(["wait-for", "--log", str(log), "--pid", str(pidfile), "--budget", "30"])
    assert rc == 1
    assert capsys.readouterr().out.startswith("gone: ")


def test_gone_pid_accepts_legacy_final_bare_exit_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oa, "WAIT_FOR_EVERY", 0.01)
    dead = _dead_pid()
    log, pidfile = tmp_path / "run.log", tmp_path / "pid"
    pidfile.write_text(f"{dead}\n")
    argv = ["wait-for", "--log", str(log), "--pid", str(pidfile), "--budget", "30"]

    log.write_text(f"run {dead}\n4 passed\nexit 0\n")
    assert oa.main(argv) == 0
    assert capsys.readouterr().out == "exit 0\n4 passed\n"

    log.write_text(f"run {dead}\nFAILED\nexit 3\n")
    assert oa.main(argv) == 3
    assert capsys.readouterr().out == "exit 3\nFAILED\n"

    # A bare `exit 0` printed earlier (not the final line) must not count when the pid died without exiting cleanly.
    log.write_text(f"run {dead}\nexit 0\nstill working before crash\n")
    assert oa.main(argv) == 1
    assert capsys.readouterr().out.startswith("gone: ")


def test_job_py_writes_loop_exit_and_wait_for_reads_real_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(oa, "WAIT_FOR_EVERY", 0.02)
    rec = tmp_path / "job.json"
    log = tmp_path / "job.log"
    pidfile = tmp_path / "job.pid"
    started = subprocess.run(
        [
            sys.executable,
            str(JOB_PY),
            "start",
            "--record",
            str(rec),
            "--log",
            str(log),
            "--pid-file",
            str(pidfile),
            "--",
            "sh",
            "-c",
            "echo 'exit 0'; sleep 0.2; echo 'real failure'; exit 3",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert started.returncode == 0
    rc = oa.main(["wait-for", "--log", str(log), "--pid", str(pidfile), "--budget", "30"])
    assert rc == 3
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "exit 3"
    assert "real failure" in out

    # Wait briefly for record flush and verify the log ends with `loop-exit <guardian_pid> 3`.
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        data = json.loads(rec.read_text(encoding="utf-8"))
        if data.get("status") == "exited":
            break
        time.sleep(0.05)
    gpid = data["guardian_pid"]
    non_blank = [
        line.strip() for line in log.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    assert non_blank[-1] == f"loop-exit {gpid} 3"


def test_log_only_wait_for_reads_loop_exit_without_pid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """wait-for --log (without --pid) reads `loop-exit <pid> <n>` and prefers it over a bare `exit`."""
    monkeypatch.setattr(oa, "WAIT_FOR_EVERY", 0.01)
    log = tmp_path / "run.log"
    argv = ["wait-for", "--log", str(log), "--budget", "0.05"]

    log.write_text("run 12345\n4 passed\nloop-exit 12345 0\n")
    assert oa.main(argv) == 0
    assert capsys.readouterr().out == "exit 0\n4 passed\n"

    log.write_text("run 12345\nexit 0\nFAILED test_x\nloop-exit 12345 3\n")
    assert oa.main(argv) == 3
    assert capsys.readouterr().out.splitlines() == [
        "exit 3",
        "run 12345",
        "exit 0",
        "FAILED test_x",
    ]


def test_job_py_precedes_loop_exit_with_newline_when_output_lacks_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Output without a trailing newline never concatenates with `loop-exit <pid> <n>`."""
    monkeypatch.setattr(oa, "WAIT_FOR_EVERY", 0.02)
    rec = tmp_path / "job.json"
    log = tmp_path / "job.log"
    pidfile = tmp_path / "job.pid"
    started = subprocess.run(
        [
            sys.executable,
            str(JOB_PY),
            "start",
            "--record",
            str(rec),
            "--log",
            str(log),
            "--pid-file",
            str(pidfile),
            "--",
            "sh",
            "-c",
            "printf abc; exit 0",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert started.returncode == 0
    rc = oa.main(["wait-for", "--log", str(log), "--pid", str(pidfile), "--budget", "30"])
    assert rc == 0
    assert capsys.readouterr().out == "exit 0\nabc\n"

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        data = json.loads(rec.read_text(encoding="utf-8"))
        if data.get("status") == "exited":
            break
        time.sleep(0.05)
    gpid = data["guardian_pid"]
    assert f"abc\nloop-exit {gpid} 0\n" in log.read_text(encoding="utf-8")


def test_no_pack_copy_writes_legacy_exit_recipe() -> None:
    """Every tracked copy of the detached recipe in the pack writes `loop-exit <pid> <n>`, never `echo "exit $?"`."""
    offenders: list[str] = []
    skip_dirs = {
        ".agents",
        ".claude",
        "tests",
        "acceptance",
        "changelog.d",
    }
    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z"],
        capture_output=True,
        check=True,
    ).stdout
    for raw in tracked.split(b"\0"):
        if not raw:
            continue
        rel = Path(raw.decode("utf-8", errors="surrogateescape"))
        if rel.suffix not in {".py", ".md", ".sh"} or rel.name == "CHANGELOG.md":
            continue
        if any(part in skip_dirs for part in rel.parts):
            continue
        path = REPO / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(pat.search(line) for pat in LEGACY_RECIPE_PATTERNS):
                offenders.append(f"{rel}:{lineno}: {line.strip()}")
    assert not offenders, "Legacy detached exit recipe found:\n" + "\n".join(offenders)
