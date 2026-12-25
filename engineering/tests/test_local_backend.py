"""#5010 acceptance: the local backend hands a stub CLI its brief, collects its report, leaves no process behind once
closed, never launches a harness outside `harnesses:`, and never runs one in a mode that skips its approvals."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "engineering/skills/orchestrating-agents/scripts"


def _load():
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location("local_backend", SCRIPTS / "local_backend.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


backend = _load()

# records its argv, stdin and lead markers, then does what $STUB says to the report its brief names
STUB = """#!/bin/sh
brief=$(cat)
printf '%s\\n' "$@" > "$STUB_LOG/argv"
printf '%s\\n' "$brief" > "$STUB_LOG/stdin"
echo "${CLAUDECODE:-}|${CODEX_THREAD_ID:-}|${ANTIGRAVITY_AGENT:-}" > "$STUB_LOG/markers"
pwd > "$STUB_LOG/cwd"
report=$(printf '%s\\n' "$brief" | sed -n 's/^report: //p')
case "${STUB:-report}" in
  report) echo done > "$report" ;;
  empty) : > "$report" ;;
  question) echo 'which one?' > "$report.question" ;;
  leftover) sh -c 'echo $$ > "$STUB_LOG/child"; exec sleep 60' & echo done > "$report" ;;
  crash) echo boom; exit 7 ;;
  hang) sh -c 'trap "" TERM; echo $$ > "$STUB_LOG/child"; while :; do sleep 0.1; done' & wait ;;
esac
"""


class World:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.repo, self.log, self.home = tmp / "repo", tmp / "log", tmp / "home"
        self.report = self.repo / "tmp/report.md"
        self.brief = tmp / "brief.md"

    def start(self, harness: str = "codex", *extra: str) -> int:
        self.brief.write_text(f"do X\nreport: {self.report}\n")
        argv = ["start", harness, str(self.brief), str(self.report), "--workspace", str(self.repo)]
        return backend.main([*argv, *extra])

    def allow(self, text: str) -> None:
        (self.home / ".agents").mkdir(parents=True, exist_ok=True)
        (self.home / ".agents/loop.local.yml").write_text(text)

    def argv(self) -> list[str]:
        return (self.log / "argv").read_text().splitlines()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    w = World(tmp_path)
    bin_dir = tmp_path / "bin"
    for folder in (bin_dir, w.log, w.home):
        folder.mkdir()
    for name in ("claude", "codex"):
        (bin_dir / name).write_text(STUB)
        (bin_dir / name).chmod(stat.S_IRWXU)
    subprocess.run(["git", "init", "-q", str(w.repo)], check=True)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(w.home))
    monkeypatch.setenv("STUB_LOG", str(w.log))
    monkeypatch.setenv("CLAUDECODE", "1")
    for name in ("CODEX_THREAD_ID", "ANTIGRAVITY_AGENT", "STUB", "LOOP_NOTIFY", "AGENT_HOST_MD"):
        monkeypatch.delenv(name, raising=False)
    w.allow("harnesses: [claude, codex]\n")
    yield w
    for meta in (w.home / backend.STATE).glob("*/agent.json"):
        with contextlib.suppress(backend.Refused):  # a test's own unreadable record of an ended run
            backend.close(meta.parent.name, 0.1)


def agent_id(capsys: pytest.CaptureFixture[str]) -> str:
    found = re.search(r"^id (\S+)$", capsys.readouterr().out, re.MULTILINE)
    assert found
    return found[1]


@pytest.mark.parametrize("harness", ["claude", "codex"])
def test_the_brief_reaches_the_cli_and_its_report_is_collected(
    world, capsys, monkeypatch, harness
) -> None:
    for marker in backend.LEAD_MARKERS:
        monkeypatch.setenv(marker, "1")
    assert world.start(harness) == 0
    agent = agent_id(capsys)
    assert backend.main(["wait", agent]) == 0
    assert f"report {world.report} (CLI exit 0)" in capsys.readouterr().out
    assert (world.log / "stdin").read_text() == world.brief.read_text()
    assert (world.log / "cwd").read_text().strip() == str(world.repo)
    assert (world.log / "markers").read_text().strip() == "||"


@pytest.mark.parametrize("behaviour, code", [("crash", 7), ("empty", 0)])
def test_an_exit_without_a_report_is_a_failure_that_names_the_log(
    world, capsys, monkeypatch, behaviour, code
) -> None:
    monkeypatch.setenv("STUB", behaviour)
    assert world.start() == 0
    agent = agent_id(capsys)
    assert backend.main(["wait", agent]) == 1
    err = capsys.readouterr().err
    assert f"exited {code} without writing {world.report}" in err
    assert str(world.home / backend.STATE / agent / "log") in err


def test_a_question_file_is_reported_as_one(world, capsys, monkeypatch) -> None:
    monkeypatch.setenv("STUB", "question")
    assert world.start() == 0
    assert backend.main(["wait", agent_id(capsys)]) == 3
    assert f"question {world.report}.question" in capsys.readouterr().out


def child_pid(world: World) -> int:
    """The pid the stub's child wrote, once it has."""
    child = world.log / "child"
    end = backend.time.monotonic() + 10
    while not (child.is_file() and child.read_text().strip()):
        assert backend.time.monotonic() < end, "the stub's child never wrote its pid"
        backend.time.sleep(0.02)
    return int(child.read_text())


def gone(pid: int) -> bool:
    stat_file = Path(f"/proc/{pid}/stat")
    if stat_file.parent.parent.is_dir():  # a zombie awaiting its reaper is dead
        return not stat_file.is_file() or stat_file.read_text().rsplit(")", 1)[1].split()[0] == "Z"
    return subprocess.run(["kill", "-0", str(pid)], check=False).returncode != 0


def test_close_leaves_no_process_even_one_that_ignores_term(world, capsys, monkeypatch) -> None:
    monkeypatch.setenv("STUB", "hang")
    assert world.start() == 0
    agent = agent_id(capsys)
    pid = child_pid(world)
    assert backend.main(["wait", agent, "--timeout", "0"]) == 4
    assert backend.main(["list"]) == 0
    assert f"{agent} running codex {world.repo} {world.report}" in capsys.readouterr().out
    assert backend.main(["close", agent, "--timeout", "0.2"]) == 0
    assert gone(pid)
    capsys.readouterr()
    assert backend.main(["list"]) == 0
    assert capsys.readouterr().out == ""


def test_the_script_as_a_lead_runs_it_goes_from_start_to_close(world) -> None:
    def run(*args: str) -> subprocess.CompletedProcess[str]:
        cmd = [sys.executable, str(SCRIPTS / "local_backend.py"), *args]
        return subprocess.run(cmd, capture_output=True, text=True, check=False)

    world.brief.write_text(f"do X\nreport: {world.report}\n")
    started = run(
        "start", "codex", str(world.brief), str(world.report), "--workspace", str(world.repo)
    )
    assert started.returncode == 0, started.stderr
    agent = started.stdout.split()[1]
    waited = run("wait", agent)
    assert (waited.returncode, waited.stdout) == (0, f"report {world.report} (CLI exit 0)\n")
    assert f"{agent} ended codex" in run("list").stdout
    assert run("close", agent).returncode == 0
    assert run("list").stdout == ""


def test_an_ended_agent_is_listed_until_closed(world, capsys) -> None:
    assert world.start() == 0
    agent = agent_id(capsys)
    assert backend.main(["wait", agent]) == 0
    capsys.readouterr()
    backend.main(["list"])
    assert f"{agent} ended codex" in capsys.readouterr().out
    assert backend.main(["close", agent]) == 0
    assert backend.main(["wait", agent]) == 1
    assert "no local agent" in capsys.readouterr().err


def refused(world: World, capsys: pytest.CaptureFixture[str], harness: str = "codex") -> str:
    assert world.start(harness) == 1
    assert not (world.log / "argv").exists()
    assert not list((world.home / backend.STATE).glob("*/"))
    return capsys.readouterr().err


def test_a_harness_outside_the_list_is_never_launched(world, capsys) -> None:
    world.allow("harnesses: [claude]\n")
    assert "harness codex is not allowed" in refused(world, capsys)


def test_the_workspaces_own_list_decides(world, capsys) -> None:
    (world.repo / ".agents").mkdir()
    (world.repo / ".agents/loop.local.yml").write_text("harnesses: [claude]\n")
    assert str(world.repo / ".agents/loop.local.yml") in refused(world, capsys)


def test_with_no_list_another_vendor_is_refused(world, capsys) -> None:
    (world.home / ".agents/loop.local.yml").unlink()
    assert "only the invoking harness (claude) is" in refused(world, capsys)


def test_with_no_list_and_an_unknown_invoker_nothing_starts(world, capsys, monkeypatch) -> None:
    (world.home / ".agents/loop.local.yml").unlink()
    monkeypatch.delenv("CLAUDECODE")
    assert "invoking harness can't be determined" in refused(world, capsys)


def test_a_config_that_does_not_parse_refuses(world, capsys) -> None:
    world.allow("harnesses: [codex\n")
    assert "loop config:" in refused(world, capsys)


def test_a_missing_config_reader_refuses(world, capsys, monkeypatch) -> None:
    def gone(skill: str) -> Path:
        sys.exit(f"needs the `{skill}` skill")

    monkeypatch.setattr(backend, "installed", gone)
    with pytest.raises(SystemExit, match="omnigent-agents"):
        world.start()
    assert not (world.log / "argv").exists()


@pytest.mark.parametrize("left", ["report.md", "report.md.question"])
def test_an_earlier_report_or_question_is_never_taken_for_this_agents(world, capsys, left) -> None:
    world.report.parent.mkdir(parents=True)
    (world.report.parent / left).write_text("old\n")
    assert "is already there" in refused(world, capsys)


def test_a_missing_brief_and_a_folder_outside_git_are_refused(world, capsys) -> None:
    argv = ["start", "codex", str(world.tmp / "none.md"), str(world.report)]
    assert backend.main([*argv, "--workspace", str(world.repo)]) == 1
    assert "no brief at" in capsys.readouterr().err
    assert backend.main([*argv, "--workspace", str(world.log)]) == 1
    assert "not inside a git checkout" in capsys.readouterr().err


def test_a_start_job_py_refuses_leaves_no_agent_listed(world, capsys) -> None:
    (world.home / ".agents/host.md").write_text("Protected: codex\n")
    assert world.start() == 1
    assert "did not start" in capsys.readouterr().err
    assert backend.main(["list"]) == 0
    assert capsys.readouterr().out == ""


SKIPS = ("dangerously", "bypass", "danger-full-access", "yolo")


@pytest.mark.parametrize("harness", ["claude", "codex"])
def test_the_printed_mode_and_flags_never_skip_approvals(world, capsys, harness) -> None:
    assert world.start(harness, "--model", "m1") == 0
    out = capsys.readouterr().out
    backend.main(["wait", re.search(r"^id (\S+)$", out, re.MULTILINE)[1]])  # type: ignore[index]
    argv = world.argv()
    assert not [w for w in [*argv, out] for skip in SKIPS if skip in w]
    assert "m1" in argv and "--add-dir" not in argv
    if harness == "claude":
        assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
        assert argv[argv.index("--permission-prompts") + 1] == "none"
        sandbox = json.loads(argv[argv.index("--settings") + 1])["sandbox"]
        assert sandbox == {
            "enabled": True,
            "failIfUnavailable": True,
            "autoAllowBashIfSandboxed": True,
            "allowUnsandboxedCommands": False,
        }
        assert "mode acceptEdits" in out
        # the developer's own exclusions still apply, so the mode claims no more than that
        assert "except your own sandbox.excludedCommands, which run outside it where" in out
    else:
        assert argv[argv.index("--sandbox") + 1] == "workspace-write"
        assert "approval_policy=never" in argv and "--ignore-rules" in argv
        assert "sandbox_workspace_write.network_access=false" in argv
        assert argv[-1] == "-"
        assert "mode sandbox workspace-write" in out


@pytest.mark.parametrize("harness", ["claude", "codex"])
def test_a_report_outside_the_workspace_has_its_folder_made_writable(
    world, capsys, harness
) -> None:
    world.report = world.tmp / "reports/r.md"
    assert world.start(harness) == 0
    assert backend.main(["wait", agent_id(capsys)]) == 0
    argv = world.argv()
    assert argv[argv.index("--add-dir") + 1] == str(world.report.parent)


def test_the_markers_kept_from_the_child_are_the_ones_that_name_an_invoker() -> None:
    """``from_env.py``'s, read from its source file, so neither package depends on the other for it."""
    path = ROOT / "omnigent/skills/omnigent-agents/scripts/from_env.py"
    spec = importlib.util.spec_from_file_location("local_backend_from_env", path)
    assert spec and spec.loader
    from_env = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(from_env)
    asked: list[str] = []

    class Unset(dict):
        def get(self, name, default=None):
            asked.append(name)
            return default

    assert from_env.invoking_harness(Unset()) == ""
    assert sorted(asked) == sorted(backend.LEAD_MARKERS)


def test_agy_is_not_offered(world, capsys) -> None:
    with pytest.raises(SystemExit):
        world.start("agy")
    with pytest.raises(backend.Refused, match="claude or codex"):
        backend.launch_command("agy")


def test_a_stop_job_py_refuses_keeps_the_agent_listed(world, capsys, monkeypatch) -> None:
    monkeypatch.setenv("STUB", "hang")
    assert world.start() == 0
    agent = agent_id(capsys)
    host = world.home / ".agents/host.md"
    host.write_text("Protected: codex\n")
    try:
        assert backend.main(["close", agent, "--timeout", "0.2"]) == 1
        assert "was not stopped" in capsys.readouterr().err
        backend.main(["list"])
        assert f"{agent} running" in capsys.readouterr().out
    finally:
        host.unlink()  # else the fixture can't stop the stub either


def test_a_job_record_that_cannot_be_read_is_an_error_not_an_ended_run(world, capsys) -> None:
    assert world.start() == 0
    agent = agent_id(capsys)
    assert backend.main(["wait", agent]) == 0
    record = closed_record(world, agent)
    kept = record.read_text()
    record.write_text("")
    assert backend.main(["wait", agent]) == 1
    assert "invalid record" in capsys.readouterr().err
    record.write_text(kept)


def guard(folder: Path, command: str) -> tuple[int, str]:
    """The pack's secret guard's verdict on the documented ``command``, run in the skill folder ``folder``."""
    hooks = [ROOT / "guards-hooks/hooks", ROOT / "guards/skills/guards/scripts"]
    code = (
        f"import sys; sys.path[:0] = {[str(h) for h in hooks]!r}; import secret_env_guard as g; "
        "sys.exit(g.main())"
    )
    call = {
        "tool_name": "Bash",
        "tool_input": {"command": f"python3 scripts/local_backend.py {command}"},
        "cwd": str(folder),
    }
    done = subprocess.run(
        [sys.executable, "-c", code],
        input=json.dumps(call),
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stderr


@pytest.mark.parametrize("command", ["start codex b.md r.md", "wait x", "list", "close x"])
def test_the_packs_secret_guard_allows_the_documented_commands(tmp_path: Path, command) -> None:
    assert guard(SCRIPTS.parent, command) == (0, "")
    # nor only because the guard passes any file that tests a value against None or takes a length: without those
    # phrases the script must still hold nothing that prints the whole environment
    source = (SCRIPTS / "local_backend.py").read_text()
    bare = re.sub(r"\bis (not )?None\b|\blen\(|[!=]= ?None\b", "x", source)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/local_backend.py").write_text(bare)
    assert guard(tmp_path, command) == (0, "")


def test_wait_returns_once_the_cli_ends_though_what_it_left_runs_on(
    world, capsys, monkeypatch
) -> None:
    monkeypatch.setenv("STUB", "leftover")
    assert world.start() == 0
    agent = agent_id(capsys)
    pid = child_pid(world)
    assert backend.main(["wait", agent, "--timeout", "20"]) == 0
    assert f"report {world.report} (CLI exit 0)" in capsys.readouterr().out
    assert not gone(pid)
    assert backend.main(["close", agent, "--timeout", "0.5"]) == 0
    assert gone(pid)


@pytest.mark.parametrize(
    "held, second",
    [
        ("report.md", "report.md"),
        ("report.md", "report.md.question"),
        ("report.md.question", "report.md"),
    ],
)
def test_a_report_path_is_one_open_agents(world, capsys, monkeypatch, held, second) -> None:
    monkeypatch.setenv("STUB", "hang")
    world.report = world.report.parent / held
    assert world.start() == 0
    first = agent_id(capsys)
    mine, world.report = world.report, world.report.parent / second
    assert world.start() == 1
    assert f"is {first}'s, which isn't closed" in capsys.readouterr().err
    assert [p.parent.name for p in (world.home / backend.STATE).glob("*/agent.json")] == [first]
    assert backend.main(["close", first, "--timeout", "0.2"]) == 0
    world.report = mine
    assert world.start() == 0


def test_the_claim_is_held_against_another_start(world) -> None:
    lock = world.home / backend.STATE / ".lock"
    with backend.claims(), open(lock) as other, pytest.raises(BlockingIOError):
        backend.fcntl.flock(other, backend.fcntl.LOCK_EX | backend.fcntl.LOCK_NB)


def closed_record(world: World, agent: str) -> Path:
    """The agent's job record once job.py has written it for the last time, which ``wait`` doesn't await."""
    record = world.home / backend.STATE / agent / "job.json"
    end = backend.time.monotonic() + 10
    while json.loads(record.read_text())["status"] != "exited":
        assert backend.time.monotonic() < end, "job.py never closed the record"
        backend.time.sleep(0.02)
    return record


def ended(world: World, capsys: pytest.CaptureFixture[str]) -> str:
    """An agent whose CLI wrote its report and ended."""
    assert world.start() == 0
    agent = agent_id(capsys)
    assert backend.main(["wait", agent]) == 0
    closed_record(world, agent)
    capsys.readouterr()
    return agent


def two_ended(world: World, capsys: pytest.CaptureFixture[str]) -> tuple[str, str]:
    first = ended(world, capsys)
    world.report = world.repo / "tmp/other.md"
    return first, ended(world, capsys)


@pytest.mark.parametrize(
    "content",
    [b"{", b"\xff\xfe", b"[]", b'{"harness": "codex"}'],
    ids=["cut", "bytes", "list", "part"],
)
def test_an_unreadable_agent_record_is_listed_as_one_and_close_removes_it(
    world, capsys, content
) -> None:
    bad, good = two_ended(world, capsys)
    (world.home / backend.STATE / bad / "agent.json").write_bytes(content)
    assert backend.main(["list"]) == 0
    out = capsys.readouterr().out
    assert f"{bad} unreadable: its record can't be read; `close` stops and removes it" in out
    assert f"{good} ended codex" in out
    assert backend.main(["close", bad]) == 0
    assert f"closed {bad}" in capsys.readouterr().out
    backend.main(["list"])
    assert bad not in capsys.readouterr().out


@pytest.mark.parametrize(
    "content",
    [b"", b"\xff\xfe", b'{"job_id": "j"}', b'{"command": []}'],
    ids=["cut", "bytes", "no-command", "no-id"],
)
def test_an_unreadable_job_record_is_listed_and_close_keeps_the_agent(
    world, capsys, content
) -> None:
    bad, good = two_ended(world, capsys)
    folder = world.home / backend.STATE / bad
    (folder / "job.json").write_bytes(content)
    assert backend.main(["list"]) == 0
    out = capsys.readouterr().out
    assert f"{bad} unreadable: its job record can't be read" in out and f"delete {folder}" in out
    assert f"{good} ended codex" in out
    assert backend.main(["close", bad]) == 1
    assert "was not stopped: its job record can't be read" in capsys.readouterr().err
    assert (folder / "agent.json").is_file()


def test_close_keeps_a_live_agent_and_its_claim_where_the_job_record_is_cut(
    world, capsys, monkeypatch
) -> None:
    monkeypatch.setenv("STUB", "hang")
    assert world.start() == 0
    agent = agent_id(capsys)
    pid = child_pid(world)
    folder = world.home / backend.STATE / agent
    record = folder / "job.json"
    saved = record.read_bytes()
    record.write_bytes(saved[: len(saved) // 2])
    try:
        assert backend.main(["close", agent]) == 1
        assert f"delete {folder}" in capsys.readouterr().err
        assert not gone(pid) and (folder / "agent.json").is_file()
        assert world.start() == 1
        assert f"is {agent}'s, which isn't closed" in capsys.readouterr().err
    finally:
        record.write_bytes(saved)  # else nothing can stop the stub


def test_waiting_on_an_unreadable_agent_record_says_to_close_it(world, capsys) -> None:
    agent = ended(world, capsys)
    (world.home / backend.STATE / agent / "agent.json").write_text("{")
    assert backend.main(["wait", agent]) == 1
    assert "can't be read: `close` it" in capsys.readouterr().err


def test_a_state_job_py_cannot_tell_is_listed_as_unknown_and_stays(
    world, capsys, monkeypatch
) -> None:
    agent = ended(world, capsys)

    def refuses(*args: str, **_: object) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(args, 2, "", "refused: can't list processes")

    with monkeypatch.context() as patched:
        patched.setattr(backend, "job", refuses)
        assert backend.main(["list"]) == 0
        assert (
            f"{agent} unknown ({agent}: refused: can't list processes)" in capsys.readouterr().out
        )
        assert backend.main(["close", agent]) == 1
    backend.main(["list"])
    assert f"{agent} ended" in capsys.readouterr().out


def test_an_agent_job_py_is_still_closing_is_listed_as_ended(world, capsys, monkeypatch) -> None:
    agent = ended(world, capsys)

    def draining(*args: str, **_: object) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(args, 0, '{"status": "draining"}', "")

    with monkeypatch.context() as patched:
        patched.setattr(backend, "job", draining)
        assert backend.main(["list"]) == 0
    assert f"{agent} ended codex" in capsys.readouterr().out


@pytest.mark.parametrize("also_the_job", [False, True], ids=["close", "by-hand"])
def test_an_agent_whose_record_cannot_be_read_refuses_every_start_and_names_the_way_out(
    world, capsys, monkeypatch, also_the_job
) -> None:
    monkeypatch.setenv("STUB", "hang")
    assert world.start() == 0
    agent = agent_id(capsys)
    pid = child_pid(world)
    folder = world.home / backend.STATE / agent
    record = folder / "job.json"
    saved = record.read_bytes()
    (folder / "agent.json").write_text("{")
    if also_the_job:
        record.write_bytes(b"")
    try:
        assert world.start() == 1
        err = capsys.readouterr().err
        assert f"`close {agent}`" in err and f"delete {folder}" in err
        assert not gone(pid)
    finally:
        record.write_bytes(saved)  # else nothing can stop the stub
    assert backend.main(["close", agent, "--timeout", "0.2"]) == 0
    assert world.start() == 0


def test_a_record_a_close_takes_while_a_start_reads_it_refuses_nothing(
    world, capsys, monkeypatch
) -> None:
    ended(world, capsys)

    def closed_meanwhile(agent: str) -> None:
        (world.home / backend.STATE / agent / "agent.json").unlink()

    world.report = world.repo / "tmp/other.md"
    with monkeypatch.context() as patched:
        patched.setattr(backend, "agent_record", closed_meanwhile)
        assert world.start() == 0


@pytest.mark.parametrize(
    "behaviour, left", [("report", "report.md"), ("question", "report.md.question")]
)
def test_a_report_published_and_closed_before_the_claim_lock_refuses_the_start(
    world, capsys, monkeypatch, behaviour, left
) -> None:
    monkeypatch.setenv("STUB", behaviour)
    assert world.start() == 0
    first = agent_id(capsys)
    real = backend.claims

    @contextlib.contextmanager
    def after_the_first_is_done():
        monkeypatch.setattr(backend, "claims", real)
        closed_record(world, first)
        assert backend.main(["close", first]) == 0
        with real():
            yield

    monkeypatch.setattr(backend, "claims", after_the_first_is_done)
    assert world.start() == 1
    assert f"{left} is already there" in capsys.readouterr().err
    assert not list((world.home / backend.STATE).glob("*/agent.json"))
