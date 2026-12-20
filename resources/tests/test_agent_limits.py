"""agent-limits and oom-rerun: slice launch, shown limits, a missing user systemd, one rerun after an OOM kill."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1]
SCRIPTS = PACKAGE / "skills" / "agent-limits" / "scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


al = load("agent_limits")
oom = load("oom_rerun")

MEMINFO = "MemTotal:       16777216 kB\nMemFree: 1 kB\nSwapTotal:      {swap} kB\n"


def script(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def fake_bin(tmp_path: Path) -> Path:
    """A PATH holding a fake systemd-run that records its arguments and a systemctl that works."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script(bin_dir / "systemd-run", f'printf "%s\\n" "$@" > {tmp_path}/args')
    script(bin_dir / "systemctl", f'printf "%s\\n" "$@" >> {tmp_path}/ctl\nexit 0')
    return bin_dir


def launch(env_path: str, *args: str, **env: str) -> subprocess.CompletedProcess:
    base = {"PATH": env_path, **env}
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "agent_limits.py"), *args],
        env=base, capture_output=True, text=True, check=False,
    )  # fmt: skip


def slice_args(tmp_path: Path) -> list[str]:
    """The arguments the fake systemctl got for set-property, which sets the slice's own limits."""
    words = (tmp_path / "ctl").read_text().split()
    return words[words.index("set-property") :]


def test_slice(fake_bin: Path, tmp_path: Path) -> None:
    if os.uname().sysname != "Linux":
        pytest.skip("the Linux backend")
    done = launch(f"{fake_bin}:/usr/bin:/bin", "echo", "hi")
    assert done.returncode == 0, done.stderr
    args = (tmp_path / "args").read_text().split()
    assert "--slice=agents.slice" in args and "--scope" in args and "--user" in args
    assert args[args.index("--") + 1 :] == ["echo", "hi"]
    # the limits sit on agents.slice, never on the one scope, so agents share one cap
    assert not [a for a in args if a.startswith(("Memory", "CPU"))]
    assert slice_args(tmp_path) == [
        "set-property", "--runtime", "agents.slice", "MemoryHigh=70%", "MemoryMax=80%", "CPUWeight=50",
    ]  # fmt: skip


def test_slice_with_overrides(fake_bin: Path, tmp_path: Path) -> None:
    if os.uname().sysname != "Linux":
        pytest.skip("the Linux backend")
    launch(
        f"{fake_bin}:/usr/bin:/bin", "true",
        AGENT_LIMITS_MEMORY_HIGH="4G", AGENT_LIMITS_MEMORY_MAX="6G",
    )  # fmt: skip
    args = slice_args(tmp_path)
    assert "MemoryHigh=4G" in args and "MemoryMax=6G" in args


def test_slice_that_cannot_be_set_runs_nothing(fake_bin: Path, tmp_path: Path) -> None:
    if os.uname().sysname != "Linux":
        pytest.skip("the Linux backend")
    script(
        fake_bin / "systemctl",
        'case "$2" in show-environment) exit 0;; esac\necho "denied" >&2\nexit 1',
    )
    done = launch(f"{fake_bin}:/usr/bin:/bin", "true")
    assert done.returncode == 3 and not (tmp_path / "args").exists()
    assert done.stderr.strip() == "agent-limits: cannot set limits on agents.slice: denied"


def test_unreadable_meminfo_is_one_line(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(al, "MEMINFO", str(tmp_path / "absent"))
    with pytest.raises(al.Missing, match="cannot read MemTotal"):
        al.show("Linux", {})
    bad = tmp_path / "bad"
    bad.write_text("MemTotal: lots kB\n")
    monkeypatch.setattr(al, "MEMINFO", str(bad))
    with pytest.raises(al.Missing, match="cannot read MemTotal"):
        al.show("Linux", {})


def test_slice_command_line_on_macos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    script(tmp_path / "taskpolicy", "exit 0")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert al.command_line("Darwin", {}, ["claude"]) == ["taskpolicy", "-b", "claude"]


def show_with(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, swap: int, env: dict[str, str]
) -> str:
    info = tmp_path / "meminfo"
    info.write_text(MEMINFO.format(swap=swap))
    monkeypatch.setattr(al, "MEMINFO", str(info))
    return al.show("Linux", env)


def test_show_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    out = show_with(monkeypatch, tmp_path, 1024, {})
    assert "MemoryHigh=70% of RAM (11.2G)" in out
    assert "MemoryMax=80% of RAM (12.8G)" in out
    assert "no swap" not in out


def test_show_override_and_no_swap(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    out = show_with(monkeypatch, tmp_path, 0, {"AGENT_LIMITS_MEMORY_MAX": "6G"})
    assert "MemoryMax=6G" in out and "MemoryHigh=70%" in out
    assert "no swap" in out


def test_show_runs_nothing(fake_bin: Path, tmp_path: Path) -> None:
    if os.uname().sysname != "Linux":
        pytest.skip("the Linux backend")
    done = launch(f"{fake_bin}:/usr/bin:/bin", "--show")
    assert done.returncode == 0 and "MemoryMax=80%" in done.stdout
    assert not (tmp_path / "args").exists()


def test_missing_systemd_run(tmp_path: Path) -> None:
    if os.uname().sysname != "Linux":
        pytest.skip("the Linux backend")
    empty = tmp_path / "empty"
    empty.mkdir()
    done = launch(str(empty), "true")
    assert done.returncode != 0
    assert done.stderr.strip() == "agent-limits: systemd-run not found on PATH"


def test_missing_user_session(fake_bin: Path) -> None:
    if os.uname().sysname != "Linux":
        pytest.skip("the Linux backend")
    script(fake_bin / "systemctl", "exit 1")
    done = launch(f"{fake_bin}:/usr/bin:/bin", "true")
    assert done.returncode != 0
    assert len(done.stderr.strip().splitlines()) == 1 and "no user systemd" in done.stderr


def test_missing_taskpolicy(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(al.Missing, match="taskpolicy"):
        al.command_line("Darwin", {}, ["true"])


def test_no_command_is_a_usage_error() -> None:
    assert al.main([]) == 2


def events(path: Path, count: int) -> None:
    path.write_text(f"low 0\nhigh 5\nmax 1\noom {count}\noom_kill {count}\n")


def counted(
    tmp_path: Path, first_exit: int, bump: bool, tmp_events: Path
) -> tuple[int, list[str], str]:
    """Run `oom-rerun` on a command that exits `first_exit` once, then 0; the first run raises oom_kill when `bump`."""
    log = tmp_path / "runs"
    work = tmp_path / "work.sh"
    bump_line = f"printf 'oom_kill 1\\n' > {tmp_events}" if bump else ":"
    script(
        work,
        f"echo run >> {log}\nif [ $(wc -l < {log}) -eq 1 ]; then {bump_line}; exit {first_exit}; fi\nexit 0",
    )
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "oom_rerun.py"), str(work)],
        env={**os.environ, "OOM_RERUN_MEMORY_EVENTS": str(tmp_events)},
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    return done.returncode, log.read_text().split(), done.stderr


def test_oom_reruns_once_and_says_so(tmp_path: Path) -> None:
    ev = tmp_path / "memory.events"
    events(ev, 0)
    code, runs, err = counted(tmp_path, 137, True, ev)
    assert (code, len(runs)) == (0, 2)
    assert re.search(
        r"^oom-rerun: killed by the OOM killer \(oom_kill 0 -> 1\); rerunning once",
        err,
        re.MULTILINE,
    )


def test_oom_reruns_only_once(tmp_path: Path) -> None:
    ev = tmp_path / "memory.events"
    events(ev, 0)
    work = tmp_path / "always.sh"
    log = tmp_path / "runs"
    script(work, f"echo run >> {log}\nprintf 'oom_kill %s\\n' $(wc -l < {log}) > {ev}\nexit 137")
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "oom_rerun.py"), str(work)],
        env={**os.environ, "OOM_RERUN_MEMORY_EVENTS": str(ev)}, capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 137 and len(log.read_text().split()) == 2


def test_oom_never_reruns_another_failure(tmp_path: Path) -> None:
    ev = tmp_path / "memory.events"
    events(ev, 0)
    code, runs, err = counted(tmp_path, 1, True, ev)  # a count rose, but the exit is not a kill
    assert (code, len(runs), err) == (1, 1, "")


def test_oom_without_a_count_rise_never_reruns(tmp_path: Path) -> None:
    ev = tmp_path / "memory.events"
    events(ev, 0)
    code, runs, err = counted(tmp_path, 137, False, ev)  # exit 137, but the slice killed nothing
    assert (code, len(runs), err) == (137, 1, "")


def test_oom_without_memory_events_never_reruns(tmp_path: Path) -> None:
    code, runs, err = counted(tmp_path, 137, False, tmp_path / "absent")
    assert (code, len(runs), err) == (137, 1, "")


def test_oom_events_path_is_the_users_agents_slice() -> None:
    path = oom.events_path({}, 1000)
    assert path.endswith("user-1000.slice/user@1000.service/agents.slice/memory.events")


def test_a_repo_without_the_opt_in_is_unchanged() -> None:
    """Nothing in the pack calls the launcher or depends on this package, and importing a script runs nothing."""
    manifest = json.loads((PACKAGE / ".claude-plugin" / "plugin.json").read_text())
    assert "dependencies" not in manifest
    repository = PACKAGE.parent
    others = [
        p for p in repository.glob("*/.claude-plugin/plugin.json") if p.parent.parent != PACKAGE
    ]
    for other in others:
        assert "resources" not in json.loads(other.read_text()).get("dependencies", [])
    assert not [
        p
        for p in repository.glob("*/apm.yml")
        if "kzarzycki/agent-skills/resources" in p.read_text()
    ]


def test_a_signal_death_exits_as_the_shell_reports_it(tmp_path: Path) -> None:
    work = tmp_path / "die.sh"
    script(work, "kill -9 $$")
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "oom_rerun.py"), str(work)],
        env={**os.environ, "OOM_RERUN_MEMORY_EVENTS": str(tmp_path / "absent")},
        check=False,
    )
    assert done.returncode == 137


def test_show_prints_what_the_slice_holds(fake_bin: Path) -> None:
    if os.uname().sysname != "Linux":
        pytest.skip("the Linux backend")
    script(
        fake_bin / "systemctl",
        'case "$2" in show) printf "MemoryHigh=100\\nMemoryMax=200\\nCPUWeight=50\\n";; esac',
    )
    done = launch(f"{fake_bin}:/usr/bin:/bin", "--show")
    assert "agents.slice now: MemoryHigh=100 MemoryMax=200 CPUWeight=50" in done.stdout
