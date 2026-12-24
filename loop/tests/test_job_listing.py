"""#5010: a failed process listing is never read as "no process left", and a job started inside a job is stopped
with it. The `ps` route, macOS's, is forced here by hiding /proc from the module."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_job import GATEKEEPER_JOB_SCRIPT, load_job_module, run_job, wait_for_file

job = load_job_module()

PS_GONE = None  # no `ps` on PATH at all
PS_FAILS = "#!/bin/sh\necho 'ps: operation not permitted' >&2\nexit 1\n"
# procps takes `ps eww -axo`, macOS's spelling, only written its own way
PS_MACOS = f"""#!/bin/sh
[ "$1" = eww ] && exec {shutil.which("ps")} axeww -o pid=,command=
exec {shutil.which("ps")} "$@"
"""


def no_proc(monkeypatch: pytest.MonkeyPatch) -> None:
    real = Path.is_dir
    monkeypatch.setattr(Path, "is_dir", lambda p: not str(p).startswith("/proc") and real(p))


def broken_ps(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: str | None) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if script is not None:
        (bin_dir / "ps").write_text(script)
        (bin_dir / "ps").chmod(0o755)
    no_proc(monkeypatch)
    monkeypatch.setenv("PATH", str(bin_dir))


def macos_ps(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The `ps` route on this host: /proc hidden from the module, `ps` answering as macOS's does."""
    broken_ps(monkeypatch, tmp_path, PS_MACOS)


def alive(pid: int) -> bool:
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return not Path("/proc/self").exists()
    return text.rsplit(")", 1)[1].split()[0] != "Z"


def until(check, what: str, timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < end, f"timed out: {what}"
        time.sleep(0.02)


@pytest.fixture
def started(tmp_path: Path):
    """``run(script, env=...)`` starts `sh -c script` under job.py and returns its record path; all are killed after."""
    records: list[Path] = []
    host = tmp_path / "host.md"
    host.write_text("")

    def run(script: str, name: str = "job", env: dict[str, str] | None = None) -> Path:
        record = tmp_path / f"{name}.json"
        args = ("start", "--record", str(record), "--host-md", str(host))
        done = run_job(*args, "--", "sh", "-c", script, env=env)
        assert done.returncode == 0, done.stderr
        records.append(record)
        return record

    yield run
    for record in [*records, *tmp_path.glob("inner*.json")]:
        with contextlib.suppress(OSError, ValueError):
            data = json.loads(record.read_text())
            for key in ("pgid", "guardian_pgid"):
                with contextlib.suppress(OSError):
                    os.killpg(data[key], signal.SIGKILL)


def under(outer: str) -> dict[str, str]:
    """An environment as inside job ``outer``."""
    env = dict(os.environ)
    env.pop(job.ANCESTORS_ENV, None)
    env[job.JOB_ID_ENV] = outer
    return env


@pytest.mark.parametrize("script", [PS_GONE, PS_FAILS], ids=["no-ps", "ps-fails"])
@pytest.mark.parametrize("command", ["status", "stop"])
def test_status_and_stop_exit_2_and_keep_the_record_where_processes_cannot_be_listed(
    started, tmp_path: Path, monkeypatch, capsys, command, script
) -> None:
    record = started("sleep 60")
    before = record.read_bytes()
    pid = json.loads(before)["pid"]
    broken_ps(monkeypatch, tmp_path, script)
    assert job.main([command, "--record", str(record)]) == 2
    assert "can't list processes" in capsys.readouterr().err
    assert record.read_bytes() == before
    monkeypatch.undo()
    assert alive(pid)


@pytest.mark.parametrize("script", [PS_GONE, PS_FAILS], ids=["no-ps", "ps-fails"])
@pytest.mark.parametrize(
    "listing",
    [lambda: job.list_processes(), lambda: job.pids_with_job_id("job-x")],
    ids=["processes", "job-ids"],
)
def test_a_failed_listing_is_an_error(tmp_path: Path, monkeypatch, listing, script) -> None:
    broken_ps(monkeypatch, tmp_path, script)
    with pytest.raises(job.ListingError):
        listing()


@pytest.mark.parametrize("script", [PS_GONE, PS_FAILS], ids=["no-ps", "ps-fails"])
def test_a_start_time_ps_cannot_give_is_not_a_missing_process(
    tmp_path: Path, monkeypatch, script
) -> None:
    broken_ps(monkeypatch, tmp_path, script)
    with pytest.raises(job.ListingError):
        job._start_id(os.getpid())
    assert job.process_start_id(os.getpid()) is None  # the start of a job records none


def test_ps_saying_nothing_of_a_pid_is_no_error(tmp_path: Path, monkeypatch) -> None:
    broken_ps(monkeypatch, tmp_path, "#!/bin/sh\nexit 1\n")
    assert job._start_id(os.getpid()) is None


@pytest.mark.skipif(not Path("/proc").is_dir(), reason="only Linux has /proc")
@pytest.mark.parametrize("name", ["list_processes", "pids_with_job_id"])
def test_an_unreadable_proc_is_an_error(monkeypatch, name) -> None:
    def refused(_self):
        raise PermissionError("nope")

    monkeypatch.setattr(job.Path, "iterdir", refused)
    args = ("job-x",) if name == "pids_with_job_id" else ()
    with pytest.raises(job.ListingError):
        getattr(job, name)(*args)


def test_a_group_with_a_member_is_not_empty_because_the_listing_failed(
    tmp_path: Path, monkeypatch
) -> None:
    """What the guardian and the gatekeeper's runs wait on: only the kernel saying the group has no member ends it."""
    child = subprocess.Popen(["sleep", "60"], start_new_session=True)
    record = {"pid": child.pid, "pgid": child.pid, "status": "running", "job_id": "job-x"}
    broken_ps(monkeypatch, tmp_path, PS_FAILS)
    try:
        assert not job.wait_for_group_exit(record, deadline=time.monotonic() + 0.2)
    finally:
        child.kill()
        child.wait()
    assert job.wait_for_group_exit(record, deadline=time.monotonic() + 5)


def test_only_a_group_the_kernel_calls_empty_is(monkeypatch) -> None:
    assert job.group_alive(None) and job.group_alive(0)

    def forbidden(*_):
        raise PermissionError

    monkeypatch.setattr(job.os, "killpg", forbidden)
    assert job.group_alive(12345)


def test_a_nested_start_keeps_every_outer_id() -> None:
    once = job.nested_env({job.JOB_ID_ENV: "job-a", "X": "1"})
    assert once == {job.ANCESTORS_ENV: "job-a", "X": "1"}
    twice = job.nested_env({**once, job.JOB_ID_ENV: "job-b"})
    assert twice == {job.ANCESTORS_ENV: "job-a,job-b", "X": "1"}
    assert job.nested_env({"X": "1"}) == {"X": "1"}


@pytest.mark.parametrize("route", ["proc", "ps"])
def test_a_job_is_found_by_an_ancestors_id(tmp_path: Path, monkeypatch, route) -> None:
    ids = {"mine": "job-a,job-x,job-b", "longer": "job-xy", "other": "ajob-x,job-a"}
    # macOS's `ps` hides the environment of a system binary such as /bin/sleep
    command = [sys.executable, "-c", "import time; time.sleep(60)"]
    procs = {
        name: subprocess.Popen(command, env={**os.environ, job.ANCESTORS_ENV: value})
        for name, value in ids.items()
    }
    try:
        if route == "ps":
            macos_ps(monkeypatch, tmp_path)
        found = job.pids_with_job_id("job-x")
        assert {name for name, p in procs.items() if p.pid in found} == {"mine"}
    finally:
        for p in procs.values():
            p.kill()
            p.wait()


def inner_start(tmp_path: Path, command: str, name: str = "inner") -> str:
    """The shell words with which a job starts a job of its own."""
    args = [sys.executable, str(GATEKEEPER_JOB_SCRIPT), "start"]
    args += ["--record", str(tmp_path / f"{name}.json"), "--host-md", str(tmp_path / "host.md")]
    return " ".join([*args, "--", command])


def test_stopping_the_outer_job_stops_one_started_inside_it_without_a_subreaper(
    started, tmp_path: Path, monkeypatch
) -> None:
    """macOS: the nested guardian is reparented away, and `ps` may hide its command's environment."""
    outer = started(f"{inner_start(tmp_path, 'env -i sleep 60')}; exec sleep 60")
    until(lambda: (tmp_path / "inner.json").is_file(), "the nested job starts")
    inner = json.loads((tmp_path / "inner.json").read_text())
    record = json.loads(outer.read_text())
    # no subreaper, and no start ids, which were read from /proc and `ps` spells another way
    forced = {"subreaper": False, "leader_start_id": None, "guardian_start_id": None}
    outer.write_text(json.dumps({**record, **forced}))
    macos_ps(monkeypatch, tmp_path)
    assert job.main(["stop", "--record", str(outer), "--timeout", "3"]) == 0
    monkeypatch.undo()
    until(
        lambda: not alive(inner["pid"]) and not alive(inner["guardian_pid"]), "the nested job ends"
    )


@pytest.mark.parametrize("leader", ["waits", "has ended"])
def test_a_nested_guardian_stops_its_group_on_term(started, tmp_path: Path, leader) -> None:
    pid_file = tmp_path / "member"
    end = "wait" if leader == "waits" else "exit 0"
    # the member ignores TERM and, once the leader ends, only the group ties it to the job
    script = f"(trap '' TERM; exec sleep 60) & echo $! > {pid_file}; {end}"
    record = started(script, env=under("job-outer"))
    member = int(wait_for_file(pid_file))
    data = json.loads(record.read_text())
    if leader == "has ended":
        until(lambda: not alive(data["pid"]), "the leader ends")
    time.sleep(job.NESTED_STOP_GRACE + 0.5)
    assert alive(member)  # nothing stops it unasked
    os.kill(data["guardian_pid"], signal.SIGTERM)
    until(lambda: not alive(member), "the member ends")
    until(lambda: json.loads(record.read_text())["status"] == "exited", "the record closes")


def test_a_term_to_a_top_level_guardian_leaves_its_job_running(started, tmp_path: Path) -> None:
    env = dict(os.environ)
    env.pop(job.ANCESTORS_ENV, None)
    env.pop(job.JOB_ID_ENV, None)
    record = started("sleep 60", env=env)
    data = json.loads(record.read_text())
    os.kill(data["guardian_pid"], signal.SIGTERM)
    time.sleep(job.NESTED_STOP_GRACE + 0.5)
    assert alive(data["pid"])


def test_the_record_holds_the_commands_exit_code_while_what_it_started_runs_on(
    started, tmp_path: Path
) -> None:
    record = started("sleep 60 & exit 7")
    until(lambda: json.loads(record.read_text())["exit_code"] == 7, "the code is written")
    assert json.loads(record.read_text())["status"] == "running"


def test_a_record_that_is_not_utf8_is_no_record(tmp_path: Path) -> None:
    (tmp_path / "r.json").write_bytes(b"\xff\xfe")
    assert job.read_record(tmp_path / "r.json") is None


def test_a_gatekeeper_check_carries_the_outer_ids(tmp_path: Path) -> None:
    code = (
        "import sys, subprocess; sys.path.insert(0, sys.argv[1]); import gatekeeper as g; "
        "c, out = g.run_check(['sh', '-c', 'echo $AGENT_JOB_ANCESTORS'], stdout=subprocess.PIPE, text=True); "
        "print(out.strip())"
    )
    done = subprocess.run(
        [
            "uv",
            "run",
            "-q",
            "--with",
            "PyYAML",
            "python",
            "-c",
            code,
            str(GATEKEEPER_JOB_SCRIPT.parent),
        ],
        capture_output=True,
        text=True,
        check=False,
        env=under("job-outer"),
    )
    assert done.stdout.strip() == "job-outer", done.stderr


@pytest.mark.parametrize("check", ["guardian", "leader"])
def test_an_ownership_check_ps_cannot_answer_is_an_error_not_someone_elses_process(
    tmp_path: Path, monkeypatch, check
) -> None:
    """The listing answered, `ps -p` then didn't: "not this job's" would read a live job as gone."""
    child = subprocess.Popen(["sleep", "60"], start_new_session=True)
    proc = job.ProcInfo(pid=child.pid, ppid=1, pgid=child.pid, stat="S", command="_guard job-x")
    record = {"job_id": "job-x", "pid": child.pid, "pgid": child.pid, "status": "running"}
    record |= {"guardian_pid": child.pid, "guardian_start_id": "lstart:then"}
    record |= {"leader_start_id": "lstart:then"}
    broken_ps(monkeypatch, tmp_path, PS_FAILS)
    try:
        with pytest.raises(job.ListingError):
            if check == "guardian":
                job.is_guardian_owned(record, {child.pid: proc})
            else:
                job.pgid_ownership_status(record, [proc], set(), set())
    finally:
        child.kill()
        child.wait()
