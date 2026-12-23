"""#5010 acceptance: the local backend hands a stub CLI its brief, collects its report, leaves no process behind once
closed, never launches a harness outside `harnesses:`, and never runs one in a mode that skips its approvals."""

from __future__ import annotations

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
echo "${CLAUDECODE:-}|${CODEX_THREAD_ID:-}" > "$STUB_LOG/markers"
pwd > "$STUB_LOG/cwd"
report=$(printf '%s\\n' "$brief" | sed -n 's/^report: //p')
case "${STUB:-report}" in
  report) echo done > "$report" ;;
  empty) : > "$report" ;;
  question) echo 'which one?' > "$report.question" ;;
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
    for name in ("CODEX_THREAD_ID", "STUB", "LOOP_NOTIFY", "AGENT_HOST_MD"):
        monkeypatch.delenv(name, raising=False)
    w.allow("harnesses: [claude, codex]\n")
    yield w
    for meta in (w.home / backend.STATE).glob("*/agent.json"):
        backend.close(meta.parent.name, 0.1)


def agent_id(capsys: pytest.CaptureFixture[str]) -> str:
    found = re.search(r"^id (\S+)$", capsys.readouterr().out, re.MULTILINE)
    assert found
    return found[1]


@pytest.mark.parametrize("harness", ["claude", "codex"])
def test_the_brief_reaches_the_cli_and_its_report_is_collected(world, capsys, harness) -> None:
    assert world.start(harness) == 0
    agent = agent_id(capsys)
    assert backend.main(["wait", agent]) == 0
    assert f"report {world.report} (CLI exit 0)" in capsys.readouterr().out
    assert (world.log / "stdin").read_text() == world.brief.read_text()
    assert (world.log / "cwd").read_text().strip() == str(world.repo)
    assert (world.log / "markers").read_text().strip() == "|"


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


def test_close_leaves_no_process_even_one_that_ignores_term(world, capsys, monkeypatch) -> None:
    monkeypatch.setenv("STUB", "hang")
    assert world.start() == 0
    agent = agent_id(capsys)
    child = world.log / "child"
    while not (child.is_file() and child.read_text().strip()):
        backend.time.sleep(0.02)
    pid = int(child.read_text())
    assert backend.main(["wait", agent, "--timeout", "0"]) == 4
    assert backend.main(["list"]) == 0
    assert f"{agent} running codex {world.repo} {world.report}" in capsys.readouterr().out
    assert backend.main(["close", agent, "--timeout", "0.2"]) == 0
    stat_file = Path(f"/proc/{pid}/stat")
    if stat_file.parent.parent.is_dir():  # a zombie awaiting its reaper is dead
        assert not stat_file.is_file() or stat_file.read_text().rsplit(")", 1)[1].split()[0] == "Z"
    else:
        assert subprocess.run(["kill", "-0", str(pid)], check=False).returncode != 0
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
    assert not (world.home / backend.STATE).exists()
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
    assert backend.main(["close", agent, "--timeout", "0.2"]) == 1
    assert "was not stopped" in capsys.readouterr().err
    backend.main(["list"])
    assert f"{agent} running" in capsys.readouterr().out
    host.unlink()


def test_a_job_record_that_cannot_be_read_is_an_error_not_an_ended_run(world, capsys) -> None:
    assert world.start() == 0
    agent = agent_id(capsys)
    assert backend.main(["wait", agent]) == 0
    record = world.home / backend.STATE / agent / "job.json"
    kept = record.read_text()
    record.write_text("")
    assert backend.main(["wait", agent]) == 1
    assert "invalid record" in capsys.readouterr().err
    record.write_text(kept)
