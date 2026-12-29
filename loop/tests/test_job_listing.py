"""#5010: a failed process listing is never read as "no process left", and a job started inside a job is stopped
with it. The `ps` route, macOS's, is forced here by hiding /proc from the module."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_job import GATEKEEPER_JOB_SCRIPT, load_job_module, run_job, wait_for_file

job = load_job_module()

PS_GONE = None  # no `ps` on PATH at all
PS_FAILS = "#!/bin/sh\necho 'ps: operation not permitted' >&2\nexit 1\n"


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


def block(argv: list[bytes], env: list[bytes], path: bytes = b"/bin/x") -> bytes:
    """A KERN_PROCARGS2 block as macOS lays it out: the path and its NULs, at least one, fill a multiple of 8."""
    head = struct.pack("i", len(argv)) + path + b"\0" * (8 - len(path) % 8)
    return head + b"".join(e + b"\0" for e in [*argv, *env, b"", b"apple=1"])


def macos(monkeypatch: pytest.MonkeyPatch) -> None:
    """The macOS route: /proc hidden from the module. Where the host has no sysctl to answer, its blocks are built
    from /proc."""
    real = Path("/proc/self").is_dir()
    no_proc(monkeypatch)
    if not real:
        return

    def procargs(pid: int) -> bytes | None:
        try:
            argv, env = (
                Path(f"/proc/{pid}/{name}").read_bytes() for name in ("cmdline", "environ")
            )
        except OSError:
            return None
        return block(argv.split(b"\0")[:-1], env.split(b"\0")[:-1])

    monkeypatch.setattr(job, "_procargs", procargs)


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


@pytest.mark.parametrize("route", ["proc", "macos"])
def test_a_job_is_found_by_an_ancestors_id(tmp_path: Path, monkeypatch, route) -> None:
    ids = {"mine": "job-a,job-x,job-b", "longer": "job-xy", "other": "ajob-x,job-a"}
    # macOS's `ps` hides the environment of a system binary such as /bin/sleep
    command = [sys.executable, "-c", "import time; time.sleep(60)"]
    procs = {
        name: subprocess.Popen(command, env={**os.environ, job.ANCESTORS_ENV: value})
        for name, value in ids.items()
    }
    try:
        if route == "macos":
            macos(monkeypatch)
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
    macos(monkeypatch)
    assert job.main(["stop", "--record", str(outer), "--timeout", "3"]) == 0
    monkeypatch.undo()
    until(
        lambda: not alive(inner["pid"]) and not alive(inner["guardian_pid"]), "the nested job ends"
    )


# the guardian, telling each poll of its leader ("p") and of its group ("w"), and starting only once the member is up
POLLED = """
import sys, time
sys.path.insert(0, sys.argv[1])
import job
member, polls = job.Path(sys.argv[2]), job.Path(sys.argv[3])
def told(letter, real):
    def call(*args, **kwargs):
        with polls.open("a") as out:
            out.write(letter)
        return real(*args, **kwargs)
    return call
real_popen = job.subprocess.Popen
def popen(*args, **kwargs):
    proc = real_popen(*args, **kwargs)
    while not (member.is_file() and member.read_text().strip()):
        time.sleep(0.02)
    proc.poll = told("p", proc.poll)
    job.subprocess.Popen = real_popen
    return proc
job.subprocess.Popen = popen
job.wait_for_group_exit = told("w", job.wait_for_group_exit)
sys.exit(job.main(sys.argv[4:]))
"""


@pytest.mark.parametrize("leader", ["waits", "has ended"])
def test_a_nested_guardian_stops_its_group_on_term_and_not_before(tmp_path: Path, leader) -> None:
    pid_file, record, polls = tmp_path / "member", tmp_path / "job.json", tmp_path / "polls"
    polls.touch()  # read below, maybe before the guardian's first poll writes it
    end = "wait" if leader == "waits" else "exit 0"
    # the member ignores TERM and, once the leader ends, only the group ties it to the job
    script = f"(trap '' TERM; exec sleep 60) & echo $! > {pid_file}; {end}"
    read, write = os.pipe()
    args = ["_guard", "--record", str(record), "--job-id", "job-inner", "--ready-fd", str(write)]
    helpers = [str(GATEKEEPER_JOB_SCRIPT.parent), str(pid_file), str(polls)]
    guardian = subprocess.Popen(
        [sys.executable, "-c", POLLED, *helpers, *args, "--", "sh", "-c", script],
        env={**os.environ, job.ANCESTORS_ENV: "job-outer"},
        pass_fds=(write,),
        start_new_session=True,
    )
    os.close(write)
    data: dict = {}
    try:
        assert os.read(read, 64)
        data = json.loads(record.read_text())
        member = int(wait_for_file(pid_file))
        if leader == "has ended":
            until(lambda: json.loads(record.read_text())["exit_code"] == 0, "the leader is reaped")
        counted = "p" if leader == "waits" else "w"
        # a second poll: what the first one did with no stop request is done
        until(
            lambda: (
                polls.read_text().count(counted) >= 2
                or json.loads(record.read_text())["status"] == "exited"
            ),
            "the guardian polls twice",
        )
        assert alive(member), "a poll with no stop request stopped the job"
        guardian.send_signal(signal.SIGTERM)
        until(lambda: not alive(member), "the member ends")
        until(lambda: json.loads(record.read_text())["status"] == "exited", "the record closes")
    finally:
        os.close(read)
        with contextlib.suppress(KeyError, OSError):
            os.killpg(data["pgid"], signal.SIGKILL)
        guardian.kill()
        guardian.wait()


def test_a_term_to_a_top_level_guardian_leaves_its_job_running(started, tmp_path: Path) -> None:
    env = dict(os.environ)
    env.pop(job.ANCESTORS_ENV, None)
    env.pop(job.JOB_ID_ENV, None)
    record = started("sleep 60", env=env)
    data = json.loads(record.read_text())
    os.kill(data["guardian_pid"], signal.SIGTERM)
    with pytest.raises(
        AssertionError, match="timed out"
    ):  # a guardian that stops it does so at once
        until(lambda: not alive(data["pid"]), "the job is stopped", timeout=0.5)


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


ID = b"AGENT_JOB_ID=job-x"


@pytest.mark.parametrize(
    "argv, env, mine",
    [
        ([b"worker"], [b"HOME=/h", ID], True),
        ([b"worker"], [b"AGENT_JOB_ANCESTORS=job-a,job-x"], True),
        ([b"worker", b"", b""], [ID], True),
        ([b"worker", ID], [b"HOME=/h"], False),
        ([b"worker", b"", ID], [b"HOME=/h"], False),
        ([b"worker"], [b"MESSAGE=checking " + ID + b" now"], False),
        ([b"worker"], [b"MESSAGE=x AGENT_JOB_ANCESTORS=job-x"], False),
        ([b"worker"], [ID + b"y"], False),
        ([b"worker"], [b"MESSAGE=x AGENT_JOB_ANCESTORS=job-a,job-x"], False),
    ],
    ids=[
        "env",
        "ancestor",
        "empty-args",
        "argv",
        "argv-after-empty",
        "in-a-value",
        "ancestor-in-a-value",
        "longer",
        "ancestor-list-in-a-value",
    ],
)
def test_only_a_whole_environment_entry_names_the_job(argv, env, mine) -> None:
    assert job._carries(job._environment(block(argv, env)), "job-x") is mine


@pytest.mark.parametrize(
    "cut",
    [
        b"",
        b"\x01\x00",
        struct.pack("i", 1) + b"/bin/x",
        struct.pack("i", -1) + b"/bin/x\0\0x\0" + ID + b"\0",
        struct.pack("i", 3) + b"/bin/x\0\0a\0" + ID + b"\0",
        struct.pack("i", 1) + b"/bin/x\0\0a\0" + ID,
    ],
    ids=["nothing", "half-a-count", "no-path-end", "negative", "short-of-argc", "entry-cut"],
)
def test_a_block_cut_short_names_no_job(cut) -> None:
    assert not job._carries(job._environment(cut), "job-x")


@pytest.mark.parametrize("length", [1, 6, 7, 8, 9, 15, 16])
@pytest.mark.parametrize(
    "argv", [[b""], [b"", b"x"], [b"w"]], ids=["empty", "empty-then-x", "named"]
)
def test_an_empty_first_argument_is_not_taken_for_padding(length, argv) -> None:
    assert job._environment(block(argv, [ID, b"A=1"], b"/" * length)) == [ID, b"A=1"]


def test_a_layout_that_is_not_the_known_one_is_read_as_before() -> None:
    """One NUL after the path, then the arguments: not padded to 8, so 8 bytes on is past the first entry's start."""
    odd = struct.pack("i", 2) + b"x\0" + b"abc\0d\0" + ID + b"\0"
    assert job._environment(odd) == [ID]


def test_the_entries_end_at_the_empty_one() -> None:
    assert job._environment(block([b"w"], [b"A=1"])) == [b"A=1"]


@pytest.mark.parametrize("answers", [(0, 0), (-1, 0), (0, -1)], ids=["read", "no-size", "no-block"])
def test_the_block_is_asked_of_sysctl_for_that_pid(monkeypatch, answers) -> None:
    import ctypes

    raw, asked = block([b"w"], [ID]), []

    class Libc:
        def sysctl(self, mib, n, old, size, new, newlen):
            asked.append((list(mib), n))
            if old is None:
                size._obj.value = (
                    len(raw) + 64
                )  # the size asked for is a bound, the read says how much
                return answers[0]
            ctypes.memmove(old, raw, len(raw))
            size._obj.value = len(raw)
            return answers[1]

    monkeypatch.setattr(ctypes, "CDLL", lambda *_, **__: Libc())
    assert job._procargs(4242) == (raw if answers == (0, 0) else None)
    assert asked[0] == ([1, 49, 4242], 3)


def test_a_pid_whose_block_cannot_be_read_is_skipped(monkeypatch) -> None:
    no_proc(monkeypatch)
    listed = [job.ProcInfo(pid, 1, pid, "S", "w") for pid in (7, 8)]
    monkeypatch.setattr(job, "_procargs", lambda pid: None if pid == 7 else block([b"w"], [ID]))
    assert job.pids_with_job_id("job-x", listed) == {8}


def group_of(*pids: int, leader_pid: int = 500) -> list:
    return [job.ProcInfo(pid, 1, leader_pid, "S", "w") for pid in pids]


def watched(monkeypatch, *listings: list, held: tuple[bool, ...] = (False,)) -> dict:
    """A job's record, with `listings` answered in turn (the last one again) and the kernel saying `held` likewise."""
    answers, asked = list(listings), list(held)
    monkeypatch.setattr(
        job, "list_processes", lambda: answers.pop(0) if len(answers) > 1 else answers[0]
    )
    monkeypatch.setattr(job, "group_alive", lambda _: asked.pop(0) if len(asked) > 1 else asked[0])
    monkeypatch.setattr(job, "pids_with_job_id", lambda *_: set())
    return job.make_record(
        500, ["x"], job_id="job-x", guardian_pid=os.getpid(), leader_start_id="old"
    )


def test_a_group_seen_empty_is_not_taken_for_the_jobs_after(monkeypatch) -> None:
    record = watched(monkeypatch, [], group_of(7))
    assert job.inspect_job_processes(record)[1] == "absent"
    found, status, *_ = job.inspect_job_processes(
        record
    )  # the number reused, by a group with no leader
    assert (found, status) == ([], "absent")


def test_a_leaderless_group_never_seen_empty_is_still_the_jobs(monkeypatch) -> None:
    """Its members hide their environment; the live guardian is what ties them to the job."""
    record = watched(monkeypatch, group_of(7))
    for _ in range(2):
        found, status, *_ = job.inspect_job_processes(record)
        assert ([p.pid for p in found], status) == ([7], "owned")


def test_any_reader_notes_a_group_the_kernel_holds_none_of(monkeypatch) -> None:
    record = watched(monkeypatch, [])
    record["guardian_pid"] = os.getpid() + 1
    job.inspect_job_processes(record)
    assert record[job.GROUP_EMPTIED]


def test_a_scan_that_misses_the_members_is_listed_again(monkeypatch) -> None:
    """One forks its replacement and exits while /proc is read: neither shows, and the kernel holds the group."""
    record = watched(monkeypatch, [], group_of(8), held=(True,))
    found, status, *_ = job.inspect_job_processes(record)
    assert ([p.pid for p in found], status) == ([8], "owned")
    assert job.GROUP_EMPTIED not in record


def test_a_wait_does_not_end_on_one_scan_that_misses_the_members(monkeypatch) -> None:
    record = watched(monkeypatch, [], group_of(8), held=(True,))
    assert not job.wait_for_group_exit(record, deadline=time.monotonic())


def test_a_group_of_zombies_ends_a_wait_and_is_not_noted(monkeypatch) -> None:
    """The kernel holds it, no listing shows a live member: listed a few times, never without end."""
    record = watched(monkeypatch, [], held=(True,))
    scans: list[int] = []
    monkeypatch.setattr(job, "list_processes", lambda: scans.append(1) or [])
    assert job.wait_for_group_exit(record, deadline=time.monotonic() + 5)
    assert len(scans) == 1 + job.GROUP_RELISTS
    assert job.GROUP_EMPTIED not in record


def test_an_emptied_group_is_not_listed_again(monkeypatch) -> None:
    record = watched(monkeypatch, [], held=(True,)) | {job.GROUP_EMPTIED: True}
    scans: list[int] = []
    monkeypatch.setattr(job, "list_processes", lambda: scans.append(1) or [])
    job.inspect_job_processes(record)
    assert len(scans) == 1


@pytest.mark.parametrize("seen_by", ["the guardian, between TERM and KILL", "this stop, at first"])
def test_a_stop_under_way_leaves_a_group_that_emptied_alone(
    tmp_path: Path, monkeypatch, seen_by
) -> None:
    """The job's detached process 8 ignores TERM; its group 500 empties and an unrelated leaderless one takes it."""
    path = tmp_path / "job.json"
    record = job.make_record(
        500, ["x"], job_id="job-x", guardian_pid=4000, guardian_pgid=4000, leader_start_id="old"
    )
    path.write_text(json.dumps(record))
    guardian = job.ProcInfo(4000, 1, 4000, "S", "_guard job-x")
    own, member = job.ProcInfo(8, 4000, 8, "S", "w"), job.ProcInfo(7, 1, 500, "S", "w")
    unrelated = job.ProcInfo(71111, 1, 500, "S", "other")
    first_seen = seen_by.startswith("this")
    sent: list[tuple] = []
    dead: set[int] = set()

    def listing() -> list:
        if not sent:
            return [guardian, own] if first_seen else [guardian, own, member]
        return [p for p in (guardian, own, unrelated) if p.pid not in dead]

    def send(kind: str):
        def call(target: int, sig: int) -> None:
            if not sig:
                return
            sent.append((kind, target, sig))
            if sig == signal.SIGKILL and kind == "pid":
                dead.add(target)
            if not first_seen and sig == signal.SIGTERM:  # the guardian, meanwhile
                path.write_text(json.dumps({**record, job.GROUP_EMPTIED: True}))

        return call

    monkeypatch.setattr(job, "list_processes", listing)
    monkeypatch.setattr(job, "group_alive", lambda _: bool(sent) or not first_seen)
    monkeypatch.setattr(job, "pids_with_job_id", lambda *_: {8})
    monkeypatch.setattr(job.os, "killpg", send("group"))
    monkeypatch.setattr(job.os, "kill", send("pid"))
    monkeypatch.setattr(job, "GUARDIAN_WAIT_SECONDS", 0)
    assert job.main(["stop", "--record", str(path), "--timeout", "0.05"]) == 0
    killed = {(kind, target) for kind, target, sig in sent if sig == signal.SIGKILL}
    assert killed == {("pid", 8)}
    assert ("pid", 71111, signal.SIGTERM) not in sent


@pytest.mark.parametrize(
    "saved",
    [
        None,
        "{",
        "[]",
        '{"job_id": "job-y", "group_emptied": true}',
        '{"job_id": "job-x"}',
    ],
    ids=["missing", "unreadable", "not-an-object", "another-jobs", "not-noted"],
)
def test_only_the_same_jobs_note_is_taken_from_the_file(tmp_path: Path, saved) -> None:
    if saved is not None:
        (tmp_path / "job.json").write_text(saved)
    record = {"job_id": "job-x"}
    job.take_note(record, tmp_path / "job.json")
    assert record == {"job_id": "job-x"}
    record[job.GROUP_EMPTIED] = True  # and one held is kept
    job.take_note(record, tmp_path / "job.json")
    assert record[job.GROUP_EMPTIED]


def test_the_guardian_saves_that_its_group_emptied_while_a_descendant_keeps_it(
    started, tmp_path: Path
) -> None:
    pid_file = tmp_path / "away"
    away = "import os,time; os.setsid(); open(os.environ['F'],'w').write(str(os.getpid())); time.sleep(60)"
    top = {k: v for k, v in os.environ.items() if k not in (job.JOB_ID_ENV, job.ANCESTORS_ENV)}
    record = started(
        f'F={pid_file} {sys.executable} -c "{away}" >/dev/null 2>&1 & while [ ! -s {pid_file} ]; do sleep 0.02; done',
        env=top,  # a top-level guardian, inside a gate too
    )
    pid = int(wait_for_file(pid_file))
    try:
        until(lambda: json.loads(record.read_text()).get(job.GROUP_EMPTIED), "the record notes it")
        assert json.loads(record.read_text())["status"] == "running"
    finally:
        os.kill(pid, signal.SIGKILL)


def dead_listing(*_, **__):
    raise job.ListingError("ps refused")


def signals(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    sent: list[tuple] = []
    monkeypatch.setattr(job.os, "killpg", lambda *a: sent.append(("group", *a)))
    monkeypatch.setattr(job.os, "kill", lambda *a: sent.append(("pid", *a)))
    return sent


RECORD = {
    "pgid": 999999,
    "pid": 999999,
    "guardian_pgid": 998888,
    "status": "running",
    "job_id": "j",
}


@pytest.mark.parametrize("kill_only", [True, False])
def test_a_stop_that_cannot_list_signals_nothing_and_does_not_say_none_is_left(
    monkeypatch, kill_only
) -> None:
    sent = signals(monkeypatch)
    monkeypatch.setattr(job, "inspect_job_processes", dead_listing)
    with pytest.raises(job.ListingError):
        job.stop_job_processes(RECORD, kill_only=kill_only)
    assert sent == []


@pytest.mark.parametrize("kill_only, answered", [(True, 1), (False, 1), (False, 2)])
def test_a_later_inspection_that_fails_is_raised_with_no_further_signal(
    monkeypatch, kill_only, answered
) -> None:
    proc = job.ProcInfo(pid=999999, ppid=1, pgid=999999, stat="S", command="x")
    sent = signals(monkeypatch)
    counts: list[int] = []

    def inspect(*_, **__):
        if len(counts) >= answered:
            raise job.ListingError("ps refused")
        counts.append(len(sent))
        return [proc], "owned", False, {proc.pid: proc}

    monkeypatch.setattr(job, "inspect_job_processes", inspect)
    with pytest.raises(job.ListingError):
        job.stop_job_processes(RECORD, kill_only=kill_only, timeout=0.01 if answered == 2 else 5)
    # only what followed an inspection that answered: TERM, or KILL where that is all
    assert {s[2] for s in sent} == {signal.SIGKILL if kill_only else signal.SIGTERM}


GUARDIAN = """
import sys
sys.path.insert(0, sys.argv[1])
import job
def refused(*_, **__):
    raise job.ListingError("ps refused")
job.inspect_job_processes = refused
sys.exit(job.main(sys.argv[2:]))
"""


@pytest.mark.parametrize("leader", ["unreaped", "reaped"])
def test_a_nested_guardian_that_cannot_list_kills_only_its_own_unreaped_childs_group(
    tmp_path: Path, leader
) -> None:
    pid_file, record = tmp_path / "member", tmp_path / "job.json"
    end = "wait" if leader == "unreaped" else "exit 0"
    script = f"(trap '' TERM; exec sleep 60) & echo $! > {pid_file}; {end}"
    read, write = os.pipe()
    args = ["_guard", "--record", str(record), "--job-id", "job-inner", "--ready-fd", str(write)]
    guardian = subprocess.Popen(
        [sys.executable, "-c", GUARDIAN, str(GATEKEEPER_JOB_SCRIPT.parent), *args]
        + ["--", "sh", "-c", script],
        env={**os.environ, job.ANCESTORS_ENV: "job-outer"},
        pass_fds=(write,),
        start_new_session=True,
    )
    os.close(write)
    data: dict = {}
    try:
        assert os.read(read, 64)
        member = int(wait_for_file(pid_file))
        data = json.loads(record.read_text())
        if leader == "reaped":
            until(lambda: json.loads(record.read_text())["exit_code"] == 0, "the leader is reaped")
        guardian.send_signal(signal.SIGTERM)
        if leader == "unreaped":
            until(lambda: not alive(member), "the group is killed")
        else:
            with pytest.raises(AssertionError, match="timed out"):
                until(lambda: not alive(member), "the group is signalled", timeout=0.5)
            assert json.loads(record.read_text())["status"] == "running"
            assert guardian.poll() is None
    finally:
        os.close(read)
        with contextlib.suppress(KeyError, OSError):
            os.killpg(data["pgid"], signal.SIGKILL)
        guardian.kill()
        guardian.wait()


linux = pytest.mark.skipif(
    not Path("/proc/self/task").is_dir(), reason="only Linux has /proc tasks"
)

# its main thread ends while another runs on, so /proc and `ps` call the process a zombie
HEADLESS = (
    "import ctypes,os,sys,threading,time\n"
    "threading.Thread(target=time.sleep,args=(60,)).start()\n"
    "open(sys.argv[1],'w').write(str(os.getpid()))\n"
    "ctypes.CDLL(None).pthread_exit(None)\n"
)


def state_of(pid: int) -> str:
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]


@pytest.fixture
def headless(tmp_path: Path):
    """A live process whose main thread has ended, in a group of its own, carrying job-h's id."""
    ready = tmp_path / "ready"
    proc = subprocess.Popen(
        [sys.executable, "-c", HEADLESS, str(ready)],
        env={**os.environ, job.JOB_ID_ENV: "job-h"},
        start_new_session=True,
    )
    until(lambda: ready.is_file() and state_of(proc.pid) == "Z", "the main thread ends")
    yield proc
    proc.kill()
    proc.wait()


@linux
def test_a_process_whose_main_thread_ended_is_listed_with_its_command_and_id(headless) -> None:
    [found] = [p for p in job.list_processes() if p.pid == headless.pid]
    assert "pthread_exit" in found.command
    assert headless.pid in job.pids_with_job_id("job-h")


@linux
def test_it_holds_a_wait_on_its_group(headless) -> None:
    record = {"pid": headless.pid, "pgid": headless.pid, "job_id": "job-h", "status": "running"}
    assert not job.wait_for_group_exit(record, deadline=time.monotonic() + 0.2)


@linux
def test_a_stop_ends_one_that_a_finished_job_left(started, tmp_path: Path) -> None:
    ready, code = tmp_path / "ready", tmp_path / "headless.py"
    code.write_text(HEADLESS)
    record = started(
        f"{sys.executable} {code} {ready} & while [ ! -s {ready} ]; do sleep 0.02; done"
    )
    pid = int(wait_for_file(ready))
    until(lambda: json.loads(record.read_text())["exit_code"] == 0, "the leader ends")
    until(lambda: state_of(pid) == "Z", "the main thread ends")
    assert job.main(["status", "--record", str(record)]) == 0
    assert job.main(["stop", "--record", str(record), "--timeout", "2"]) == 0
    until(
        lambda: not Path(f"/proc/{pid}/task").is_dir() or state_of_all(pid) <= {"Z", "X"}, "it ends"
    )


def state_of_all(pid: int) -> set[str]:
    states = set()
    for task in Path(f"/proc/{pid}/task").glob("*/stat"):
        with contextlib.suppress(OSError):
            states.add(task.read_text().rsplit(")", 1)[1].split()[0])
    return states


@linux
def test_an_unreaped_zombie_is_not_listed_and_hangs_no_wait() -> None:
    zombie = subprocess.Popen(["true"], start_new_session=True)
    try:
        until(lambda: state_of(zombie.pid) == "Z", "it ends")
        assert zombie.pid not in {p.pid for p in job.list_processes()}
        record = {"pid": zombie.pid, "pgid": zombie.pid, "job_id": "job-h", "status": "running"}
        assert job.wait_for_group_exit(record, deadline=time.monotonic() + 5)
    finally:
        zombie.wait()


def process_stat(state: str, threads: int) -> str:
    """Process 7's `stat` up to its thread count, field 20."""
    return f"7 (w) {state} 1 7 " + "0 " * 14 + str(threads)


def proc_tree(
    root: Path, state: str, tasks: dict[str, str | None], environ: bytes | None = b""
) -> None:
    """A /proc of one process, 7, in ``state``, with ``tasks`` (name: state, None for one gone meanwhile)."""
    process = root / "7"
    (process / "task").mkdir(parents=True)
    (process / "stat").write_text(process_stat(state, len(tasks)))
    (process / "cmdline").write_bytes(b"")
    if environ is not None:
        (process / "environ").write_bytes(environ)
    for name, task_state in tasks.items():
        task = process / "task" / name
        task.mkdir()
        (task / "cmdline").write_bytes(b"worker\0-x\0")
        (task / "environ").write_bytes(b"AGENT_JOB_ID=job-h\0")
        if task_state is not None:
            (task / "stat").write_text(f"{name} (w) {task_state} 1 7 0")


@pytest.mark.parametrize(
    "state, tasks, listed",
    [
        ("Z", {"7": "Z", "8": "S"}, True),
        ("Z", {"7": "Z", "8": "R"}, True),
        ("Z", {"7": "Z"}, False),
        ("Z", {"7": "Z", "8": "X", "9": "x"}, False),
        ("Z", {"7": "Z", "8": None}, False),
        ("Z", {}, False),
        ("X", {"8": "S"}, False),
    ],
    ids=["sleeping", "running", "only-itself", "dead-tasks", "task-gone", "no-tasks", "dead"],
)
def test_a_zombie_leader_is_listed_only_while_a_task_of_it_lives(
    tmp_path: Path, state, tasks, listed
) -> None:
    proc_tree(tmp_path, state, tasks)
    found = job._list_processes_proc(tmp_path)
    assert [(p.pid, p.command) for p in found] == ([(7, "worker -x")] if listed else [])


@pytest.mark.parametrize("environ", [b"", None], ids=["empty", "unreadable"])
def test_a_zombie_leaders_environment_is_read_from_a_live_task(
    tmp_path: Path, monkeypatch, environ
) -> None:
    proc_tree(tmp_path, "Z", {"7": "Z", "8": "S"}, environ)
    if environ is None:  # as the kernel answers: ESRCH, not an empty file
        real = Path.read_bytes

        def read_bytes(path: Path) -> bytes:
            if path == tmp_path / "7/environ":
                raise ProcessLookupError(3, "No such process")
            return real(path)

        monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert job._proc_environ(tmp_path / "7") == b"AGENT_JOB_ID=job-h\0"


def test_another_users_environment_is_not_looked_for_in_its_tasks(
    tmp_path: Path, monkeypatch
) -> None:
    proc_tree(tmp_path, "S", {"7": "S"})
    assert job._proc_environ(tmp_path / "7") == b""


@pytest.mark.parametrize(
    "published", ["during the first listing", "right before KILL", "after the first KILL"]
)
def test_a_stop_reads_the_note_again_before_each_signal(
    tmp_path: Path, monkeypatch, published
) -> None:
    """From the listing the guardian's note is published in, the group's number holds an unrelated process."""
    path = tmp_path / "job.json"
    record = job.make_record(
        500, ["x"], job_id="job-x", guardian_pid=4000, guardian_pgid=4000, leader_start_id="old"
    )
    path.write_text(json.dumps(record))
    guardian = job.ProcInfo(4000, 1, 4000, "S", "_guard job-x")
    own, member = job.ProcInfo(8, 4000, 8, "S", "w"), job.ProcInfo(7, 1, 500, "S", "w")
    unrelated = job.ProcInfo(71111, 1, 500, "S", "other")
    sent: list[tuple] = []
    at: list[int] = []  # how many signals had gone out when the note was published
    listings: list[int] = []

    def kills() -> int:
        return sum(kind == "pid" and sig == signal.SIGKILL for kind, _, sig in sent)

    def listing() -> list:
        listings.append(1)
        due = {
            "during the first listing": True,
            "right before KILL": len(listings) == 2,
            "after the first KILL": kills() > 0,
        }[published]
        if due and not at:
            at.append(len(sent))
            path.write_text(json.dumps({**record, job.GROUP_EMPTIED: True}))
        if not at:
            return [guardian, own, member]
        return [guardian, unrelated] + ([own] if kills() < 2 else [])

    def send(kind: str):
        def call(target: int, sig: int) -> None:
            if sig:
                sent.append((kind, target, int(sig)))

        return call

    monkeypatch.setattr(job, "list_processes", listing)
    monkeypatch.setattr(job, "group_alive", lambda _: True)
    monkeypatch.setattr(job, "pids_with_job_id", lambda *_: {8})
    monkeypatch.setattr(job.os, "killpg", send("group"))
    monkeypatch.setattr(job.os, "kill", send("pid"))
    monkeypatch.setattr(job, "GUARDIAN_WAIT_SECONDS", 0)
    assert job.main(["stop", "--record", str(path), "--timeout", "0"]) == 0
    reused = {("group", 500), ("pid", 71111), ("pid", 7)}
    assert at and not [s for s in sent[at[0] :] if s[:2] in reused]
    assert kills() == 2


def refusing(monkeypatch: pytest.MonkeyPatch, **answers: type[OSError]) -> None:
    """``read_bytes`` raising ``answers`` for the environ of the process ("leader") and of its task 8 ("task")."""
    real = Path.read_bytes

    def read_bytes(path: Path) -> bytes:
        of = {("7", "environ"): "leader", ("8", "environ"): "task"}.get(
            (path.parent.name, path.name)
        )
        if of in answers:
            raise answers[of](13, "refused")
        return real(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)


@pytest.mark.parametrize(
    "answers, found",
    [
        ({"leader": PermissionError}, b"AGENT_JOB_ID=job-h\0"),
        ({"leader": PermissionError, "task": PermissionError}, b""),
    ],
    ids=["task-readable", "task-refused"],
)
def test_a_zombie_leaders_environment_refused_to_this_user_is_asked_of_a_task(
    tmp_path: Path, monkeypatch, answers, found
) -> None:
    """An unprivileged reader gets EACCES, not ESRCH, for a leader without its main thread."""
    proc_tree(tmp_path, "Z", {"7": "Z", "8": "S"})
    refusing(monkeypatch, **answers)
    assert job._proc_environ(tmp_path / "7") == found


def test_a_live_process_of_another_user_is_not_looked_for_in_its_tasks(
    tmp_path: Path, monkeypatch
) -> None:
    proc_tree(tmp_path, "S", {"7": "S", "8": "S"})
    refusing(monkeypatch, leader=PermissionError)
    assert job._proc_environ(tmp_path / "7") == b""


def test_a_task_gone_before_a_live_one_leaves_the_process_listed(
    tmp_path: Path, monkeypatch
) -> None:
    proc_tree(tmp_path, "Z", {"7": "Z", "8": None, "9": "S"})
    task = tmp_path / "7/task"
    real = Path.iterdir
    monkeypatch.setattr(
        Path, "iterdir", lambda p: iter([task / n for n in "789"]) if p == task else real(p)
    )
    assert [p.pid for p in job._list_processes_proc(tmp_path)] == [7]


def test_a_removed_task_directory_lists_nothing_for_it_and_the_scan_goes_on(tmp_path: Path) -> None:
    proc_tree(tmp_path, "Z", {})
    (tmp_path / "7/task").rmdir()
    (tmp_path / "8").mkdir()
    (tmp_path / "8/stat").write_text("8 (other) S 1 8 0")
    assert [p.pid for p in job._list_processes_proc(tmp_path)] == [8]


def test_a_stops_own_first_listing_reads_the_note(tmp_path: Path, monkeypatch) -> None:
    """A caller with a record path and no listing of its own: the note published meanwhile is read before TERM."""
    path = tmp_path / "job.json"
    record = job.make_record(500, ["x"], job_id="job-x", guardian_pid=4000, leader_start_id="old")
    path.write_text(json.dumps(record))
    guardian = job.ProcInfo(4000, 1, 4000, "S", "_guard job-x")
    sent: list[tuple] = []

    def listing() -> list:
        path.write_text(json.dumps({**record, job.GROUP_EMPTIED: True}))
        return [guardian, job.ProcInfo(71111, 1, 500, "S", "other")]

    monkeypatch.setattr(job, "list_processes", listing)
    monkeypatch.setattr(job, "group_alive", lambda _: True)
    monkeypatch.setattr(job, "pids_with_job_id", lambda *_: set())
    monkeypatch.setattr(job.os, "killpg", lambda *a: sent.append(a))
    monkeypatch.setattr(job.os, "kill", lambda *a: a[1] and sent.append(a))
    assert job.stop_job_processes(record, timeout=0, record_path=path) == []
    assert sent == []


# a gate check, run as an unprivileged user, that leaves a child in a session of its own with its main thread ended
UNPRIVILEGED = """
import contextlib, os, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import gatekeeper as g
python = sys.argv[2]
if os.getuid() == 0:
    try:
        os.setgroups([]); os.setgid(65534); os.setuid(65534)
        subprocess.run([python, "-c", ""], check=True, cwd="/")
    except OSError as exc:
        print(f"skip: no unprivileged run here: {exc}")
        sys.exit()
worker = '''
import ctypes, threading, time
threading.Thread(target=time.sleep, args=(20,)).start()
ctypes.CDLL(None).pthread_exit(None)
'''
leader = '''
import subprocess, sys, time
from pathlib import Path
child = subprocess.Popen([sys.executable, "-c", sys.argv[1]], start_new_session=True)
Path("pid.new").write_text(str(child.pid))
Path("pid.new").rename("pid")  # at once, so it can be ended however the check goes
while Path(f"/proc/{child.pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z":
    time.sleep(0.02)
Path("headless").touch()
'''
with tempfile.TemporaryDirectory() as d:
    os.environ["HOME"] = d
    env = {"HOME": d, "PATH": "/usr/bin:/bin"}
    pid_file = Path(d) / "pid"
    try:
        code, _ = g.run_check([python, "-c", leader, worker], cwd=d, env=env, budget=3)
        if not (Path(d) / "headless").exists():
            print(f"code {code}: the child had not ended its main thread within the budget (a slow runner?)")
        else:
            child = int(pid_file.read_text())
            print(f"code {code} alive {g.job_helper._live_task(Path('/proc', str(child))) is not None}")
    finally:
        if pid_file.exists():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(pid_file.read_text()), 9)
"""


@linux
def test_an_unprivileged_gate_check_does_not_pass_over_a_detached_child_without_its_main_thread() -> (
    None
):
    """Real processes and a budget: only an unprivileged reader is refused such a leader's environ."""
    python = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable
    done = subprocess.run(
        [sys.executable, "-c", UNPRIVILEGED, str(GATEKEEPER_JOB_SCRIPT.parent), python],
        capture_output=True,
        text=True,
        check=False,
        timeout=50,
    )
    if done.stdout.startswith("skip: "):
        pytest.skip(done.stdout.removeprefix("skip: ").strip())
    assert done.stdout.strip() == "code 124 alive False", done.stderr


def two_tasks_in_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gone: set[str]) -> None:
    """A headless process whose tasks 8 then 9 both run by their stat, each name in ``gone`` (task/file) ending
    before that file is read."""
    proc_tree(tmp_path, "Z", {"7": "Z", "8": "S", "9": "S"})
    task, listed, read = tmp_path / "7/task", Path.iterdir, Path.read_bytes
    monkeypatch.setattr(
        Path, "iterdir", lambda p: iter([task / n for n in "789"]) if p == task else listed(p)
    )

    def read_bytes(path: Path) -> bytes:
        if f"{path.parent.name}/{path.name}" in gone:
            raise ProcessLookupError(3, "ended")
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)


@pytest.mark.parametrize(
    "gone, found",
    [({"8/environ"}, b"AGENT_JOB_ID=job-h\0"), ({"8/environ", "9/environ"}, b"")],
    ids=["the-next-one-answers", "none-left"],
)
def test_an_environment_is_asked_of_each_running_task_in_turn(
    tmp_path: Path, monkeypatch, gone, found
) -> None:
    two_tasks_in_order(tmp_path, monkeypatch, gone)
    assert job._proc_environ(tmp_path / "7") == found


@pytest.mark.parametrize(
    "gone, command", [({"8/cmdline"}, "worker -x"), ({"8/cmdline", "9/cmdline"}, "w")]
)
def test_a_command_line_is_asked_of_each_running_task_in_turn(
    tmp_path: Path, monkeypatch, gone, command
) -> None:
    two_tasks_in_order(tmp_path, monkeypatch, gone)
    [found] = job._list_processes_proc(tmp_path)
    assert found.command == command


def test_a_task_that_reads_empty_as_it_ends_leaves_the_environment_to_the_next(
    tmp_path: Path, monkeypatch
) -> None:
    two_tasks_in_order(tmp_path, monkeypatch, set())
    (tmp_path / "7/task/8/environ").write_bytes(b"")
    assert job._proc_environ(tmp_path / "7") == b"AGENT_JOB_ID=job-h\0"


def replacing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ends: str, last: int | None
) -> list[int]:
    """A headless process whose one running thread is replaced during a scan: thread 8, then 9 and so on, each
    ending as ``ends`` says and starting the next one, which only a later listing shows. Thread ``last`` stays, and
    later listings show it; None: none stays. Returns the running thread of each listing.
    "before the listing reaches it": the listing shows only the main thread. "after its memory is gone": the thread's
    `stat` still says it runs, and its environment and command line are refused."""
    proc_tree(tmp_path, "Z", {"7": "Z"})
    (tmp_path / "7/stat").write_text(process_stat("Z", 2))  # and the running one
    task, listed, read = tmp_path / "7/task", Path.iterdir, Path.read_bytes
    listings: list[int] = []

    def iterdir(path: Path):
        if path != task:
            return listed(path)
        tid = 8 + len(listings) if last is None else min(8 + len(listings), last)
        listings.append(tid)
        assert len(listings) < 50, "the scan does not end"
        thread = task / str(tid)
        thread.mkdir(exist_ok=True)
        (thread / "cmdline").write_bytes(b"worker\0-x\0")
        (thread / "environ").write_bytes(b"AGENT_JOB_ID=job-h\0")
        if tid == last or ends != "before its stat":
            (thread / "stat").write_text(f"{tid} (w) S 1 7 0")
            (thread / "statm").write_text("600 300 200 1 0 90 0")
        if tid != last and ends == "before the listing reaches it":
            return iter([task / "7"])
        return iter([task / "7", thread])

    def read_bytes(path: Path) -> bytes:
        if path.parent.parent == task and path.parent.name != str(last):
            if ends == "after its memory is gone":
                (path.parent / "statm").write_text("0 0 0 0 0 0 0")
            else:
                (path.parent / "stat").unlink(missing_ok=True)
            raise ProcessLookupError(3, "ended")
        return read(path)

    monkeypatch.setattr(Path, "iterdir", iterdir)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return listings


ENDS = pytest.mark.parametrize(
    "ends",
    [
        "before the listing reaches it",
        "before its stat",
        "before it is read",
        "after its memory is gone",
    ],
)


@ENDS
def test_a_thread_replaced_during_the_scan_still_names_its_job(
    tmp_path: Path, monkeypatch, ends
) -> None:
    listings = replacing(tmp_path, monkeypatch, ends, last=9)
    assert job._proc_environ(tmp_path / "7") == b"AGENT_JOB_ID=job-h\0"
    assert listings == [8, 9]


@ENDS
def test_a_scan_of_a_process_that_never_stops_replacing_threads_ends(
    tmp_path: Path, monkeypatch, ends
) -> None:
    listings = replacing(tmp_path, monkeypatch, ends, last=None)
    assert job._proc_environ(tmp_path / "7") == b""
    assert len(listings) == 1 + job.TASK_RELISTS


@pytest.mark.parametrize("ends", ["before the listing reaches it", "before its stat"])
def test_a_process_whose_replaced_thread_is_not_seen_is_still_listed(
    tmp_path: Path, monkeypatch, ends
) -> None:
    replacing(tmp_path, monkeypatch, ends, last=9)
    [found] = job._list_processes_proc(tmp_path)
    assert (found.pid, found.command) == (7, "worker -x")


@pytest.mark.parametrize(
    "tasks", [{"7": "Z"}, {"7": "Z", "8": "S"}], ids=["only-the-main-thread", "a-running-refusal"]
)
def test_threads_are_listed_once_where_none_ended(tmp_path: Path, monkeypatch, tasks) -> None:
    proc_tree(tmp_path, "Z", tasks)
    task, listed, read = tmp_path / "7/task", Path.iterdir, Path.read_bytes
    listings: list[int] = []

    def iterdir(path: Path):
        if path == task:
            listings.append(1)
        return listed(path)

    def read_bytes(path: Path) -> bytes:
        if path.parent.parent == task:
            raise PermissionError(13, "refused")
        return read(path)

    monkeypatch.setattr(Path, "iterdir", iterdir)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert job._proc_environ(tmp_path / "7") == b""
    assert len(listings) == 1
