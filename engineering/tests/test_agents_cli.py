"""#5011 acceptance: agents.py makes one choice and one brief whichever backend runs the agent, starts no process for the
lead's own harness, and needs no `omnigent` package. Stub CLIs stand in for the vendors', a fake server for Omnigent's."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_local_backend import gone
from test_omnigent_agent import FakeOmnigent

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "agents/skills/orchestrating-agents"

sys.path.insert(0, str(SKILL / "scripts"))
try:
    import agents
finally:
    sys.path.remove(str(SKILL / "scripts"))

CODEX_M, CODEX_M2, CLAUDE_M = "gpt-6.1-sol", "gpt-6.1-terra", "claude-opus-5-5"  # the fake's
SESSION = "01a2af06-7a92-7783-a19e-683aef1058e7"
# records each run's argv, then writes the report its brief names, or does what $STUB says
STUB = """#!/bin/sh
brief=$(cat)
n=$(ls "$STUB_LOG" | wc -l)
printf '%s\\n' "$(basename "$0")" "$@" > "$STUB_LOG/argv-$n"
printf '%s\\n' "$brief" > "$STUB_LOG/../stdin"
[ -n "${STUB_NO_ID:-}" ] || echo "session id: $STUB_SESSION"
report=$(printf '%s\\n' "$brief" | sed -n 's/^Write your \\(final \\)*report to \\([^ ,]*\\).*/\\2/p')
case "${STUB:-report}" in
  report) echo "run $n" > "$report" ;;
  question) echo 'which?' > "$report.question" ;;
  hang) exec sleep 60 ;;
  leftover) sleep 60 & echo $! > "$STUB_LOG/../child"; echo "run $n" > "$report" ;;
esac
"""


class World:
    def __init__(self, tmp: Path) -> None:
        self.tmp, self.home, self.repo, self.log = tmp, tmp / "home", tmp / "repo", tmp / "log"
        self.report = self.repo / "tmp/report.md"
        self.fake = FakeOmnigent()
        self.fake.harnesses.update({"claude-cloud": "acp:claude-cloud", "codex": "codex-native"})

    def config(self, text: str) -> None:
        (self.home / ".agents/loop.local.yml").write_text(text)

    def start(self, *argv: str, role: str = "verifier") -> int:
        words = ["start", "--role", role, "--workspace", str(self.repo), *argv]
        return agents.main([*words, str(self.tmp / "task.md"), str(self.report)])

    def launches(self) -> list[list[str]]:
        found = sorted(self.log.glob("argv-*"), key=lambda path: int(path.name[5:]))
        return [path.read_text().splitlines() for path in found]

    def brief(self) -> str:
        return agents.beside(self.report, ".agent-brief.md").read_text()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    w = World(tmp_path)
    bin_dir = tmp_path / "bin"
    for folder in (bin_dir, w.home / ".agents", w.log):
        folder.mkdir(parents=True)
    for name in ("claude", "codex"):
        (bin_dir / name).write_text(STUB)
        (bin_dir / name).chmod(stat.S_IRWXU)
    subprocess.run(["git", "init", "-q", str(w.repo)], check=True)
    (tmp_path / "task.md").write_text("review the parser\n- Budget: 40 tool calls\n")
    for name, value in (
        ("PATH", f"{bin_dir}:/usr/bin:/bin"),
        ("HOME", str(w.home)),
        ("XDG_CACHE_HOME", str(tmp_path / "cache")),
        ("STUB_LOG", str(w.log)),
        ("STUB_SESSION", SESSION),
        ("CLAUDECODE", "1"),
    ):
        monkeypatch.setenv(name, value)
    for name in (
        "CODEX_THREAD_ID", "ANTIGRAVITY_AGENT", "CLAUDE_CODE_REMOTE", "OMNIGENT", "HERDR_ENV", "STUB",
        "STUB_NO_ID", "LOOP_NOTIFY", "AGENT_HOST_MD", "OMNIGENT_PERMISSION_MODE", "OMNIGENT_SESSION_ID",
        "CLAUDE_EFFORT", "CLAUDE_CODE_EFFORT_LEVEL",
    ):  # fmt: skip
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(w.repo)
    yield w
    for meta in (w.home / agents.local_backend.STATE).glob("*/agent.json"):
        with contextlib.suppress(agents.local_backend.Refused):
            agents.local_backend.close(meta.parent.name, 0.1)


@pytest.fixture
def omnigent(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    driver = agents.driver()
    monkeypatch.setattr(driver, "Omnigent", lambda *_a: world.fake)
    monkeypatch.setattr(driver, "_CONFIGS", {})
    monkeypatch.setattr(driver, "COLD_START_SECONDS", 0.0)
    monkeypatch.setattr(driver, "wait_for_room", lambda *_a, **_k: None)
    monkeypatch.setattr(world.fake, "models", lambda *_a: world.fake.listed)
    monkeypatch.setattr(driver, "refuse_unpinned", lambda *_a: None)  # no cloud environment here
    monkeypatch.setattr(driver, "cloud_target", lambda *_a, **_k: {})
    (world.home / ".codex").mkdir()  # a verifier's signature needs an effort
    (world.home / ".codex/config.toml").write_text('model_reasoning_effort = "high"\n')
    (world.home / ".claude").mkdir()
    (world.home / ".claude/settings.json").write_text('{"effortLevel": "high"}')
    return world


def agent_id(out: str) -> str:
    found = re.search(r"^id (\S+)$", out, re.MULTILINE)
    assert found, out
    return found[1]


# --- the same choice and brief on both backends (acceptance 1) ---

CODEX_FIRST = f"""
harnesses: [codex, claude]
agents:
  verifier:
    harness: codex
    model: {CODEX_M}
    fallback: [{{harness: claude, model: {CLAUDE_M}}}]
  worker: {{harness: codex, model: {CODEX_M2}}}
"""
CASES = {
    "the config's harness and model": (CODEX_FIRST, "verifier", []),
    "another role's entry": (CODEX_FIRST, "worker", []),
    "a flag's harness on its own entry": (CODEX_FIRST, "verifier", ["--harness", "claude"]),
    "a flag's model": (CODEX_FIRST, "verifier", ["--model", CODEX_M2]),
    "the list alone, no model": ("harnesses: [codex, claude]\n", "verifier", []),
    "no list: the harness in use": ("cloud: {}\n", "worker", []),
    "a fallback, its first harness not allowed": (
        CODEX_FIRST.replace("[codex, claude]", "[claude]"), "verifier", [],
    ),
    "a cloud mode": (
        f"harnesses: [claude]\nagents: {{verifier: {{harness: claude-cloud, model: {CLAUDE_M}, effort: high}}}}\n",
        "verifier", [],
    ),
    "the author's own family": (CODEX_FIRST, "verifier", ["--author", "codex/m/high"]),
}  # fmt: skip


@pytest.mark.parametrize("case", CASES)
def test_one_config_gives_the_same_harness_model_and_brief_on_both_backends(
    omnigent: World, capsys, case: str
) -> None:
    text, role, flags = CASES[case]
    world, seen = omnigent, []
    for backend in ("native", "omnigent"):
        shutil.rmtree(world.report.parent, ignore_errors=True)
        world.config(f"backend: {backend}\n{text}")
        assert world.start(*flags, role=role) == 0, capsys.readouterr().err
        out = capsys.readouterr().out
        assert out.startswith(f"backend {'local' if backend == 'native' else backend}\n")
        if (
            backend == "native" and "\nid " in out
        ):  # its CLI ends before the next start takes its report
            assert agents.main(["wait", agent_id(out)]) == 0
            assert agents.main(["close", agent_id(out)]) == 0
            capsys.readouterr()
        record = agents.beside(world.report, ".harnesses")
        seen.append(
            (
                re.search(r"^harness .*(\n(Harnesses: .*))?", out, re.MULTILINE)[0],  # type: ignore[index]
                world.brief(),
                record.read_text() if record.exists() else None,
            )
        )
    assert seen[0] == seen[1]
    # and what each backend ran is that choice: nothing chooses again below it
    harness, model = re.match(
        r"harness (\w+).*?model (the harness default|[\w.-]+)", seen[0][0]
    ).groups()  # type: ignore[union-attr]
    [(sid, override)] = world.fake.overrides.items()
    assert override == (None if model == "the harness default" else model)
    assert harness in world.fake.titles or sid  # one session, no second start
    if harness == "claude":
        assert world.launches() == []
    else:
        [argv] = world.launches()
        assert argv[0] == harness
        assert ("-m" in argv) == (override is not None) and (override is None or override in argv)


def test_a_start_says_what_this_machine_changes_and_whose_family_verifies(
    world: World, capsys
) -> None:
    world.config("harnesses: [claude]\nagents: {verifier: {harness: claude-cloud}}\n")
    assert world.start("--author", "claude/m/high") == 0
    out = capsys.readouterr().out
    assert "harness claude cloud (from machine)" in out and "; same family as the author\n" in out
    assert "claude-cloud: no cloud session without Omnigent; claude runs here\n" in out
    agents.beside(world.report, ".agent-brief.md").unlink()
    assert world.start("--author", "codex/m/high", "--harness", "claude") == 0
    out = capsys.readouterr().out
    assert "same family" not in out and "no cloud session" not in out


def test_the_brief_holds_the_role_line_the_paths_and_the_task(world: World) -> None:
    world.config("harnesses: [claude]\n")
    assert world.start() == 0
    brief = world.brief()
    # beside the module in use, which another test may have loaded from a different checkout (vendoring's stage copy)
    pack = Path(agents.choice.__file__).resolve().parents[4]
    role = pack / "loop/skills/engineering-loop/verifier.md"
    assert f"Your role file is {role}; read it first." in brief
    assert f"final report to {world.report}, once" in brief
    assert f"question to {world.report}.question" in brief
    assert brief.endswith("\nreview the parser\n- Budget: 40 tool calls\n")


# --- the lead's own harness without Omnigent (acceptance 2) ---


@pytest.mark.parametrize("role", ["worker", "verifier", "helper"])
@pytest.mark.parametrize("model", [CLAUDE_M, ""])
def test_an_own_harness_start_prints_the_brief_and_model_and_starts_no_process(
    world: World, capsys, monkeypatch, role: str, model: str
) -> None:
    named = f"agents: {{model: {model}}}\n" if model else ""
    world.config("harnesses: [claude]\n" + named)

    def none(*args: object, **_kw: object) -> None:
        raise AssertionError(f"started {args}")

    monkeypatch.setattr(agents.local_backend, "job", none)
    assert world.start(role=role) == 0
    out = capsys.readouterr().out
    assert f"\nbrief {world.report}.agent-brief.md\nmodel {model or 'the harness default'}\n" in out
    assert world.brief()
    assert world.launches() == [] and not (world.home / agents.local_backend.STATE).exists()


def test_an_own_agy_is_a_native_subagent_and_another_ones_agy_is_not_offered(
    world: World, capsys, monkeypatch
) -> None:
    world.config("harnesses: [agy, claude]\n")
    assert world.start("--harness", "agy") == 1
    assert "the local backend runs claude and codex" in capsys.readouterr().err
    assert world.start() == 0  # skipped for the next candidate
    assert "Harnesses: agy=available (skipped: the local backend" in capsys.readouterr().out
    agents.beside(world.report, ".agent-brief.md").unlink()
    monkeypatch.delenv("CLAUDECODE")
    monkeypatch.setenv("ANTIGRAVITY_AGENT", "1")
    assert world.start("--harness", "agy") == 0
    assert "native subagent" in capsys.readouterr().out


@pytest.mark.parametrize("role", ["worker", "helper", "lead"])
def test_a_committed_cloud_pool_does_not_stop_a_lead_without_omnigent(
    world: World, capsys, role: str
) -> None:
    world.config("harnesses: [claude, agy]\ncloud: {pools: {agy-cloud: {soft_cap: 2}}}\n")
    assert world.start(role=role) == 0, capsys.readouterr().err
    out = capsys.readouterr().out
    assert "harness claude (from default)" in out and "native subagent" in out


def test_on_omnigent_a_pool_that_is_down_is_refused_never_swapped_for_the_harness_in_use(
    omnigent: World, capsys
) -> None:
    omnigent.config(
        "backend: omnigent\nharnesses: [claude, agy]\ncloud: {pools: {agy-cloud: {soft_cap: 2}}}\n"
    )
    assert omnigent.start(role="worker") == 1  # the fake server has no such agent registered
    assert "no eligible cloud pool is available: agy-cloud" in capsys.readouterr().err
    assert not omnigent.fake.titles


def test_a_start_says_which_flags_a_fallback_left_behind(world: World, capsys) -> None:
    (world.tmp / "bin/codex").unlink()
    world.config(
        "harnesses: [claude, codex]\nagents:\n  worker: {harness: codex, fallback: [{harness: claude}]}\n"
    )
    assert world.start("--model", CODEX_M, role="worker") == 0
    out = capsys.readouterr().out
    assert f"\ndropped --model {CODEX_M}, given for codex\n" in out
    assert "\nmodel the harness default\n" in out


# --- a colleague without the omnigent package (acceptance 3) ---


@pytest.fixture
def alone(world: World) -> Path:
    """The `agents` package as an install without `omnigent` or `loop` lays it out, with the one it depends on; its
    agents.py."""
    skill = world.tmp / "install/skills/orchestrating-agents"
    for folder in (SKILL, ROOT / "gatekeeper/skills/gatekeeper"):
        ignored = shutil.ignore_patterns("__pycache__")
        shutil.copytree(folder, skill.parent / folder.name, ignore=ignored)
    return skill / "scripts/agents.py"


def run(script: Path, *argv: object) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(script), *map(str, argv)]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def test_an_install_without_omnigent_gives_a_claude_lead_a_codex_verifier(
    world: World, alone: Path
) -> None:
    world.config("harnesses: [codex, claude]\n")
    task = world.tmp / "task.md"
    started = run(alone, "start", "--role", "verifier", task, world.report)
    assert started.returncode == 0, started.stderr
    assert started.stdout.startswith(
        "backend local\nharness codex (from default), model the harness"
    )
    agent = agent_id(started.stdout)
    waited = run(alone, "wait", agent)
    assert (waited.returncode, waited.stdout) == (0, f"report {world.report} (CLI exit 0)\n")
    assert f"{agent} ended codex" in run(alone, "list").stdout
    assert run(alone, "close", agent).returncode == 0
    assert run(alone, "list").stdout == ""
    own = run(alone, "start", "--role", "worker", task, world.repo / "tmp/own.md")
    assert own.returncode == 0 and "native subagent" in own.stdout, own.stderr


def test_an_install_without_omnigent_says_what_backend_omnigent_needs(
    world: World, alone: Path
) -> None:
    world.config("backend: omnigent\nharnesses: [claude]\n")
    refused = run(alone, "start", "--role", "worker", world.tmp / "task.md", world.report)
    assert refused.returncode == 1
    assert "needs the `omnigent-agents` skill" in refused.stderr
    assert not world.report.parent.exists()


# --- which backend ---


@pytest.mark.parametrize(
    ("config", "env", "name"),
    [
        ("", "", "local"),
        ("", "OMNIGENT", "omnigent"),
        ("backend: native\n", "OMNIGENT", "local"),
        ("backend: omnigent\n", "HERDR_ENV", "omnigent"),
    ],
)
def test_the_configs_backend_beats_the_sessions_which_beats_local(
    world: World, monkeypatch, config: str, env: str, name: str
) -> None:
    world.config(config or "cloud: {}\n")
    if env:
        monkeypatch.setenv(env, "1")
    assert agents.backend_name(agents.load(world.repo)) == name


def test_herdr_refuses_naming_its_file(world: World, capsys, monkeypatch) -> None:
    world.config("harnesses: [claude]\n")
    monkeypatch.setenv("HERDR_ENV", "1")
    assert world.start() == 1
    assert "backends/herdr-link.md" in capsys.readouterr().err
    assert (SKILL / "backends/herdr-link.md").is_file()


# --- refusals before anything is written ---


def test_no_start_goes_outside_the_list_whatever_asks_for_it(world: World, capsys) -> None:
    world.config("harnesses: [claude]\nagents: {verifier: {harness: codex}}\n")
    for flags in ([], ["--harness", "codex"]):
        assert world.start(*flags) == 1
        assert "add `codex` there to allow it" in capsys.readouterr().err
    assert world.launches() == [] and not world.report.parent.exists()


@pytest.mark.parametrize("left", ["report.md", "report.md.question"])
def test_an_earlier_report_or_question_is_never_taken_for_this_agents(
    world: World, capsys, left: str
) -> None:
    world.config("harnesses: [claude]\n")
    world.report.parent.mkdir()
    (world.report.parent / left).write_text("old\n")
    assert world.start() == 1
    assert f"{left} is already there" in capsys.readouterr().err
    assert not agents.beside(world.report, ".agent-brief.md").exists()


def test_a_role_nobody_ships_and_a_folder_outside_git_are_refused(world: World, capsys) -> None:
    world.config("harnesses: [claude]\n")
    assert world.start(role="verifer") == 1
    assert "--role verifer: no role file, nor one of lead," in capsys.readouterr().err
    assert world.start("--workspace", str(world.log)) == 1
    assert "not inside a git checkout" in capsys.readouterr().err


def test_a_config_that_does_not_parse_and_a_missing_cli_are_refused(world: World, capsys) -> None:
    world.config("harnesses: [codex\n")
    assert world.start() == 1
    assert "loop config:" in capsys.readouterr().err
    (world.tmp / "bin/codex").unlink()
    world.config("harnesses: [codex, claude]\n")
    if not shutil.which("codex"):
        assert world.start("--harness", "codex") == 1
        assert "no codex CLI on this machine" in capsys.readouterr().err


# --- a message ---

UNSAFE = ("dangerously", "bypass", "danger-full-access")


def codex_agent(world: World, capsys, *flags: str) -> str:
    world.config("harnesses: [codex, claude]\n")
    assert world.start(*flags) == 0, capsys.readouterr().err
    agent = agent_id(capsys.readouterr().out)
    assert agents.main(["wait", agent]) == 0
    capsys.readouterr()
    return agent


@pytest.mark.parametrize("harness", ["codex", "claude"])
def test_a_message_resumes_the_conversation_under_the_flags_it_started_with(
    world: World, capsys, monkeypatch, harness: str
) -> None:
    if harness == "claude":
        monkeypatch.delenv("CLAUDECODE")
        monkeypatch.setenv("CODEX_THREAD_ID", "1")
    world.report = world.tmp / "reports/r.md"  # outside the workspace, so a folder is added
    flags = ["--harness", harness, "--model", "m1", "--effort", "high"]
    agent = codex_agent(world, capsys, *flags)
    assert world.report.read_text() == "run 0\n"
    assert agents.main(["message", agent, "now check the lexer"]) == 0
    assert agents.main(["wait", agent]) == 0
    assert f"report {world.report}" in capsys.readouterr().out
    assert world.report.read_text() == "run 1\n"
    assert (world.report.parent / "r.md.1").read_text() == "run 0\n"
    said = (world.tmp / "stdin").read_text()
    assert said.startswith("now check the lexer\n") and f"report to {world.report} again" in said
    first, second = world.launches()
    if harness == "codex":
        assert second == [*first[:-1], "resume", SESSION, "-"]
        assert "model_reasoning_effort=high" in second
    else:
        at = first.index("--session-id")
        assert second == [*first[:at], "--resume", *first[at + 1 :]]
        assert second[second.index("--effort") + 1] == "high"
    assert not [word for word in [*first, *second] for bad in UNSAFE if bad in word]
    # a second one too: Codex's id is kept, though its first log has moved
    monkeypatch.setenv("STUB_NO_ID", "1")
    assert agents.main(["message", agent, "and the printer"]) == 0
    assert agents.main(["wait", agent]) == 0
    assert agents.main(["message", agent, "and the docs"]) == 0
    assert agents.main(["wait", agent]) == 0
    assert len(world.launches()) == 4 and world.launches()[3] == second


def test_a_message_after_the_list_dropped_the_harness_is_refused_and_changes_nothing(
    world: World, capsys
) -> None:
    agent = codex_agent(world, capsys)
    world.config("harnesses: [claude]\n")
    assert agents.main(["message", agent, "go on then"]) == 1
    assert "harness codex is not allowed" in capsys.readouterr().err
    assert world.report.read_text() == "run 0\n" and len(world.launches()) == 1


def test_a_running_agent_reads_no_message_and_an_answer_clears_its_question(
    world: World, capsys, monkeypatch
) -> None:
    monkeypatch.setenv("STUB", "question")
    world.config("harnesses: [codex]\n")
    assert world.start() == 0
    agent = agent_id(capsys.readouterr().out)
    assert agents.main(["wait", agent]) == 3
    monkeypatch.setenv("STUB", "hang")
    assert agents.main(["message", agent, "the second one"]) == 0
    capsys.readouterr()
    assert agents.main(["wait", agent, "--timeout", "0"]) == 4
    assert agents.main(["message", agent, "hurry up please"]) == 1
    assert "still running" in capsys.readouterr().err
    assert len(world.launches()) <= 2
    assert not Path(f"{world.report}.question").exists()


def test_a_message_stops_what_the_last_turn_left_running(world: World, capsys, monkeypatch) -> None:
    """The new turn's job record replaces the last one's, so what that one started would be in none."""
    monkeypatch.setenv("STUB", "leftover")
    agent = codex_agent(world, capsys)
    child = int((world.tmp / "child").read_text())
    assert not gone(child)
    monkeypatch.setenv("STUB", "report")
    host = world.home / ".agents/host.md"
    host.write_text("Protected: codex\n")  # job.py may not stop it, so the message changes nothing
    assert agents.main(["message", agent, "go on then"]) == 1
    assert "its last turn was not stopped" in capsys.readouterr().err
    assert not gone(child)
    assert world.report.read_text() == "run 0\n" and len(world.launches()) == 1
    host.unlink()
    assert agents.main(["message", agent, "go on then"]) == 0
    assert gone(child)
    assert agents.main(["wait", agent]) == 0


def test_an_agent_whose_job_record_cannot_be_read_takes_no_message(world: World, capsys) -> None:
    agent = codex_agent(world, capsys)
    record = agents.local_backend.agent_dir(agent) / "job.json"
    end = time.monotonic() + 10
    while json.loads(record.read_text())["status"] != "exited":  # job.py's last write, after `wait`
        assert time.monotonic() < end, "job.py never closed the record"
        time.sleep(0.02)
    kept = record.read_text()
    record.write_text("{")
    assert agents.main(["message", agent, "go on then"]) == 1
    assert "its record can't be read, so it can't be resumed" in capsys.readouterr().err
    record.write_text(kept)


def test_a_log_that_names_no_conversation_is_no_guess(world: World, capsys, monkeypatch) -> None:
    monkeypatch.setenv("STUB_NO_ID", "1")
    agent = codex_agent(world, capsys)
    assert agents.main(["message", agent, "go on then"]) == 1
    assert "names no conversation to resume" in capsys.readouterr().err
    assert world.report.read_text() == "run 0\n"


def test_a_resume_job_py_refuses_puts_the_last_turn_back(world: World, capsys) -> None:
    agent = codex_agent(world, capsys)
    host = world.home / ".agents/host.md"
    host.write_text("Protected: resume\n")
    assert agents.main(["message", agent, "go on then"]) == 1
    assert "did not resume" in capsys.readouterr().err
    host.unlink()
    assert world.report.read_text() == "run 0\n"
    assert agents.main(["wait", agent]) == 0
    assert agents.main(["message", agent, "go on then"]) == 0
    assert (world.report.parent / "report.md.1").exists()  # the refused message was no turn


def test_a_native_subagents_wait_message_and_close_name_the_harnesss_own_tools(
    world: World, capsys
) -> None:
    # an id is a name, never a path to someone's record
    record = {"report": "r.md", "workspace": str(world.repo), "harness": "claude"}
    (world.home / ".agents/x.json").write_text(json.dumps(record))
    (world.home / agents.SESSIONS).mkdir()
    for argv in (["wait", "x"], ["message", "x", "go on"], ["close", "x"], ["close", "../x"]):
        assert agents.main(argv) == 1
        assert "with that harness's tools" in capsys.readouterr().err


# --- Omnigent's sessions ---


def session(world: World, capsys, *flags: str, role: str = "worker") -> str:
    world.config("backend: omnigent\nharnesses: [codex, claude]\n")
    assert world.start(*flags, role=role) == 0, capsys.readouterr().err
    return agent_id(capsys.readouterr().out)


def test_an_omnigent_agents_operations_go_to_the_driver_with_its_report(
    omnigent: World, capsys, monkeypatch
) -> None:
    sid = session(omnigent, capsys, role="verifier")
    ran: list[list[str]] = []
    monkeypatch.setattr(agents.driver(), "main", lambda argv: ran.append(argv) or 0)
    report = str(omnigent.report)
    assert agents.main(["wait", sid, "--timeout", "5"]) == 0
    assert agents.main(["message", sid, "go on then"]) == 0
    assert agents.main(["list"]) == 0
    assert ran == [
        ["wait", sid, report, "--verdict", "--timeout", "5.0"],
        ["send", sid, "go on then", report, "--unarchive"],
        ["status", sid],
    ]


def test_a_message_to_a_session_whose_harness_left_the_list_is_refused(
    omnigent: World, capsys, monkeypatch
) -> None:
    sid = session(omnigent, capsys, "--harness", "codex")
    monkeypatch.setattr(agents.driver(), "main", lambda argv: pytest.fail(f"ran {argv}"))
    omnigent.config("backend: omnigent\nharnesses: [claude]\n")
    assert agents.main(["message", sid, "go on then"]) == 1
    assert "harness codex is not allowed" in capsys.readouterr().err


def test_close_stops_a_running_session_and_forgets_only_a_finished_one(
    omnigent: World, capsys, monkeypatch
) -> None:
    sid = session(omnigent, capsys)
    fake, driver = omnigent.fake, agents.driver()
    kept = omnigent.home / agents.SESSIONS / f"{sid}.json"
    ran: list[list[str]] = []
    monkeypatch.setattr(driver, "main", lambda argv: ran.append(argv) or 0)
    state = {"status": "running", "archived": False}
    monkeypatch.setattr(fake, "info", lambda _sid: state)
    monkeypatch.setattr(fake, "interrupt", lambda sid: fake.interrupted.append(sid), raising=False)
    assert agents.main(["close", sid]) == 1  # the driver kept it: it is still listed here
    assert fake.interrupted == [sid] and kept.exists()
    state.update(status="idle", archived=True)
    assert agents.main(["close", sid]) == 0
    assert ran == [["reap", sid, "--force"]] * 2 and fake.interrupted == [sid]
    assert not kept.exists()


def test_a_session_that_does_not_start_leaves_no_report_and_no_record(
    omnigent: World, capsys, monkeypatch
) -> None:
    omnigent.config("backend: omnigent\nharnesses: [claude]\nagents: {model: no-such-model}\n")
    assert omnigent.start(role="worker") == 1
    assert "the session did not start" in capsys.readouterr().err
    assert not omnigent.report.exists()
    assert not list((omnigent.home / agents.SESSIONS).glob("*.json"))


def test_a_server_that_cannot_be_asked_is_one_line_and_exit_1(
    omnigent: World, capsys, monkeypatch
) -> None:
    driver = agents.driver()

    def down(*_a: object) -> None:
        raise driver.Fail("the server is down")

    monkeypatch.setattr(driver, "Omnigent", down)
    omnigent.config("backend: omnigent\nharnesses: [claude]\n")
    assert omnigent.start(role="worker") == 1
    assert capsys.readouterr().err == "agents: the server is down\n"


def test_only_a_cloud_worker_reports_on_its_pr(omnigent: World, capsys, monkeypatch) -> None:
    ran: list[list[str]] = []

    def main(argv: list[str]) -> int:
        ran.append(argv)
        print(f"s{len(ran)}")
        return 0

    monkeypatch.setattr(agents.driver(), "main", main)
    for role, harness, on_pr, waits in (
        ("worker", "claude", False, False),
        ("worker", "claude-cloud", True, True),
        ("verifier", "claude", True, False),
    ):
        shutil.rmtree(omnigent.report.parent, ignore_errors=True)
        ran.clear()
        sid = session(omnigent, capsys, "--harness", harness, "--pr", "7", role=role)
        assert ("--pr" in ran[0]) == on_pr, (role, harness)
        chosen = ran[0][ran[0].index("--chosen") + 1]  # so the driver chooses nothing
        assert chosen.startswith("Harnesses: ") if role == "verifier" else chosen == ""
        assert agents.main(["wait", sid]) == 0
        assert ("--pr" in ran[1]) == waits, (role, harness)


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_the_driver_takes_the_choice_as_given_a_model_left_out_included(
    omnigent: World, capsys, role: str
) -> None:
    """The config's model is another harness's, so none is chosen, and the driver doesn't fill it in from the config."""
    omnigent.config(
        "backend: omnigent\nharnesses: [codex, claude]\n"
        f"agents: {{{role}: {{harness: claude, model: {CLAUDE_M}, effort: low}}}}\n"
    )
    assert omnigent.start("--harness", "codex", role=role) == 0, capsys.readouterr().err
    assert "harness codex (from flag), model the harness default" in capsys.readouterr().out
    assert list(omnigent.fake.overrides.values()) == [None]
    assert list(omnigent.fake.efforts.values()) == [None]


def test_an_author_never_makes_a_verifier_of_a_role_that_has_no_file(
    omnigent: World, capsys, monkeypatch
) -> None:
    """Without the loop installed a role has no file, and the driver's own default for `--author` (#948) stays out."""
    for module in (agents.choice, agents.driver()):
        monkeypatch.setattr(module, "resolve_role", lambda role: role)
    omnigent.config("backend: omnigent\nharnesses: [codex, claude]\n")
    assert omnigent.start("--harness", "codex", "--author", "claude", role="worker") == 0
    assert "a verifier, role file" not in capsys.readouterr().err and omnigent.fake.efforts


def test_the_scripts_hold_no_model_id_and_no_way_past_an_approval() -> None:
    for name in ("agents.py", "choice.py", "local_backend.py"):
        source = (SKILL / "scripts" / name).read_text()
        assert not re.search(r"\b(gpt-\d|claude-(opus|sonnet|haiku)|gemini-\d)", source), name
        assert not [bad for bad in UNSAFE if bad in source], name


def test_the_records_of_what_was_started_name_no_secret(omnigent: World, capsys) -> None:
    sid = session(omnigent, capsys)
    kept = json.loads((omnigent.home / agents.SESSIONS / f"{sid}.json").read_text())
    assert set(kept) == {"report", "workspace", "harness", "verdict", "pr"}
    assert os.environ["STUB_SESSION"] not in json.dumps(kept)
