"""#4288: `dispatch.py` is the one hook command Claude Code registers, and it runs the guards on disk on every call, so
a guard an install changes acts in a session that is already running. The oracle is each guard run on its own, as the
registration ran it before."""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / "guards-hooks" / "hooks"
CLOUD_HOOKS = ROOT / "cloud-run-hooks" / "hooks"
pytestmark = pytest.mark.slow  # each test starts the hook as Claude Code does


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def table(dispatcher: Path) -> dict[tuple[str, str], tuple[tuple[str, int], ...]]:
    """The dispatcher's GUARDS, read as the literal it is."""
    for node in ast.parse(dispatcher.read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "GUARDS":
            return ast.literal_eval(node.value)
    raise AssertionError("no GUARDS")


def install(project: Path) -> Path:
    """The files an `apm install` leaves in a project's `.claude/`; returns guards-hooks' deployed hooks folder."""
    ignore = shutil.ignore_patterns("__pycache__", "hooks-claude.json")
    claude = project / ".claude"
    for source in (HOOKS, CLOUD_HOOKS):
        shutil.copytree(source, claude / "hooks" / source.parent.name / "hooks", ignore=ignore)
    for skill in ("guards/skills/guards", "cloud-run/skills/cloud-run"):
        shutil.copytree(ROOT / skill, claude / "skills" / Path(skill).name, ignore=ignore)
    return claude / "hooks" / "guards-hooks" / "hooks"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A gated repository with the hooks installed and committed."""
    root = tmp_path / "project"
    root.mkdir()
    git("init", "-q", "-b", "main", cwd=root)
    git("config", "user.email", "test@example.invalid", cwd=root)
    git("config", "user.name", "Test", cwd=root)
    (root / ".gatekeeper.yml").write_text("spec:\n  auto: true\n")
    (root / "big.py").write_text("x = 1\n" * 3000)
    install(root)
    git("add", ".", cwd=root)
    git("commit", "-q", "-m", "project", cwd=root)
    return root


def environment(project: Path, **extra: str) -> dict[str, str]:
    dropped = ("AGENT_ROLE", "CLAUDE_CODE_REMOTE")
    env = {k: v for k, v in os.environ.items() if k not in dropped}
    return {**env, "CLAUDE_PROJECT_DIR": str(project), "HOME": str(project.parent), **extra}


def call(cwd: Path, tool: str = "Bash", **tool_input: str) -> str:
    return json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)})


def registered(package: Path, project: Path, payload: str, tool: str = "Bash", **env: str):
    """Run the package's registered command for `tool`, its plugin root rewritten as apm rewrites it."""
    config = json.loads((package / "hooks" / "hooks-claude.json").read_text())
    (command,) = [
        hook["command"].replace(
            "${CLAUDE_PLUGIN_ROOT}", f"${{CLAUDE_PROJECT_DIR}}/.claude/hooks/{package.name}"
        )
        for entry in config["hooks"]["PreToolUse"]
        if re.fullmatch(entry["matcher"], tool)
        for hook in entry["hooks"]
    ]
    return subprocess.run(
        ["sh", "-c", command],
        input=payload,
        env=environment(project, **env),
        capture_output=True,
        text=True,
        check=False,
    )


def dispatch(hooks: Path, *args: str, payload: str = "{}"):
    return subprocess.run(
        [sys.executable, str(hooks / "dispatch.py"), *(args or ("PreToolUse", "Bash"))],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def stubs(tmp_path: Path):
    """The dispatcher beside guards of the test's own: `stubs(name=source, ...)` writes each and names it in GUARDS."""
    hooks = tmp_path / "hooks"
    hooks.mkdir()

    def write(limit: int = 10, **sources: str | None) -> Path:
        guards = tuple((f"{name}.py", limit) for name in sources)
        text = (HOOKS / "dispatch.py").read_text()
        start, end = text.index("GUARDS = {"), text.index("# --- the same")
        named = f"GUARDS = {{('PreToolUse', 'Bash'): {guards!r}}}\n"
        (hooks / "dispatch.py").write_text(text[:start] + named + text[end:])
        for name, source in sources.items():
            if source is not None:
                (hooks / f"{name}.py").write_text("import json, os, sys, time\n" + source)
        return hooks

    return write


BLOCK = "print('blocked', file=sys.stderr); sys.exit(2)"
ALLOW = "sys.exit(0)"


def decision(value: str) -> str:
    answer = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": value}}
    return f"print({json.dumps(answer)!r})"


HOME_PATH = "/" + "home/kowalski/dev/x"  # in two parts, so the leak guard passes this file
# (tool, tool input, the session's extra environment): what each guard refuses, and calls all allow
CALLS = {
    "allowed": ("Bash", {"command": "git status"}, {}),
    "secret": ("Bash", {"command": "printenv"}, {}),
    "poll loop": ("Bash", {"command": "until grep ok log; do sleep 5; done"}, {}),
    "approval": ("Bash", {"command": "gatekeeper.py approve spec 1"}, {"AGENT_ROLE": "worker"}),
    "leak": ("Bash", {"command": f"gh issue create --title x --body 'see {HOME_PATH}'"}, {}),
    "two at once": ("Bash", {"command": "printenv; sleep 60"}, {}),
    "small read": ("Read", {"file_path": "big.py", "limit": "5"}, {}),
    "mega read": ("Read", {"file_path": "big.py"}, {}),
    "mega read_file": ("read_file", {"path": "big.py"}, {}),
}


@pytest.mark.parametrize("name", CALLS)
def test_the_registered_command_answers_as_the_guards_do_one_by_one(
    project: Path, name: str
) -> None:
    tool, tool_input, extra = CALLS[name]
    payload = call(project, tool, **tool_input)
    hooks = project / ".claude/hooks/guards-hooks/hooks"
    matcher = "Bash" if tool == "Bash" else "Read"
    alone = [
        subprocess.run(
            [sys.executable, str(hooks / guard)],
            input=payload,
            env=environment(project, **extra),
            capture_output=True,
            text=True,
            check=False,
        )
        for guard, _ in table(hooks / "dispatch.py")["PreToolUse", matcher]
    ]
    together = registered(HOOKS.parent, project, payload, tool, **extra)
    assert together.returncode == max(done.returncode for done in alone)
    assert together.stderr == "".join(done.stderr for done in alone)
    assert together.stdout == ""
    refusals = {"allowed": 0, "small read": 0, "two at once": 2}.get(name, 1)
    assert [done.returncode for done in alone].count(2) == refusals


def test_the_cloud_run_command_answers_as_its_guard_does(project: Path) -> None:
    (project / ".claude/claude-cloud-environment.json").write_text("{}")
    payload = call(project, command="mise run test")
    hooks = project / ".claude/hooks/cloud-run-hooks/hooks"
    alone = subprocess.run(
        [sys.executable, str(hooks / "cloud_run_guard.py")],
        input=payload,
        env=environment(project),
        capture_output=True,
        text=True,
        check=False,
    )
    together = registered(CLOUD_HOOKS.parent, project, payload)
    assert alone.returncode == 2 and "claude_cloud.py run" in alone.stderr
    assert (together.returncode, together.stderr) == (alone.returncode, alone.stderr)
    assert registered(CLOUD_HOOKS.parent, project, call(project, command="ls")).returncode == 0


def test_a_guard_edited_on_disk_acts_on_the_next_call_with_the_registration_untouched(
    project: Path,
) -> None:
    hooks = project / ".claude/hooks/guards-hooks/hooks"
    payload = call(project, command="printenv")
    assert registered(HOOKS.parent, project, payload).returncode == 2
    guard = hooks / "secret_env_guard.py"
    guard.write_text("")  # an update that allows
    assert registered(HOOKS.parent, project, payload).returncode == 0
    guard.write_text("import sys\nprint('edited', file=sys.stderr)\nsys.exit(2)\n")
    done = registered(HOOKS.parent, project, call(project, command="ls"))
    assert (done.returncode, done.stderr) == (2, "edited\n")


def test_a_guard_an_update_adds_acts_on_the_next_call(project: Path) -> None:
    hooks = project / ".claude/hooks/guards-hooks/hooks"
    assert registered(HOOKS.parent, project, call(project, command="ls")).returncode == 0
    (hooks / "new_guard.py").write_text("import sys\nprint('new', file=sys.stderr)\nsys.exit(2)\n")
    dispatcher = hooks / "dispatch.py"
    named = '("poll_loop_guard.py", 10),'
    text = dispatcher.read_text()
    assert named in text
    dispatcher.write_text(text.replace(named, f'{named} ("new_guard.py", 10),'))
    done = registered(HOOKS.parent, project, call(project, command="ls"))
    assert (done.returncode, done.stderr) == (2, "new\n")


@pytest.mark.parametrize("installed", ["in the worktree", "in the main checkout"])
def test_every_guard_acts_from_a_linked_worktree(
    project: Path, tmp_path: Path, installed: str
) -> None:
    """The worktree holds its own committed `.claude/`, or the session's project is the main checkout and the call's
    `cwd` is the worktree."""
    worktree = tmp_path / "linked"
    git("worktree", "add", "-q", "-b", "feature", str(worktree), cwd=project)
    assert (worktree / ".git").is_file()
    home = worktree if installed == "in the worktree" else project
    for name, (tool, tool_input, extra) in CALLS.items():
        done = registered(HOOKS.parent, home, call(worktree, tool, **tool_input), tool, **extra)
        expected = 0 if name in ("allowed", "small read") else 2
        assert done.returncode == expected, (name, done.stderr)
        assert "missing" not in done.stderr and "no guards skill" not in done.stderr


def test_a_missing_guard_is_named_and_turns_no_other_off(stubs) -> None:
    done = dispatch(stubs(gone=None, blocks=BLOCK))
    assert done.returncode == 2
    assert done.stderr == ("guards-hooks: hooks/gone.py is missing, so its guard is off\nblocked\n")
    assert dispatch(stubs(gone=None)).returncode == 0


def test_a_guard_removed_while_the_call_runs_is_a_missing_one(stubs) -> None:
    """python exits 2 for a script it can't open, which would block the call."""
    done = dispatch(stubs(vanishes="os.remove(__file__); sys.exit(2)"))
    assert done.returncode == 0 and "vanishes.py is missing" in done.stderr


def test_a_crash_is_reported_and_neither_blocks_nor_hides_a_block(stubs) -> None:
    crashed = dispatch(stubs(crashes="raise RuntimeError('boom')", allows=ALLOW))
    assert crashed.returncode == 1 and "boom" in crashed.stderr
    both = dispatch(stubs(crashes="raise RuntimeError('boom')", blocks=BLOCK))
    assert both.returncode == 2 and "boom" in both.stderr and "blocked" in both.stderr


def test_a_guard_over_its_time_limit_is_named_and_turns_no_other_off(stubs) -> None:
    start = time.monotonic()
    done = dispatch(stubs(1, hangs="time.sleep(60)", blocks=BLOCK))
    assert time.monotonic() - start < 20
    assert done.returncode == 2
    assert "hooks/hangs.py ran over 1s" in done.stderr and "blocked" in done.stderr


def test_a_json_answer_is_passed_on_and_the_strictest_of_several_wins(stubs) -> None:
    def decided(**sources: str) -> tuple[int, str]:
        done = dispatch(stubs(**sources))
        out = json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"]
        return done.returncode, out

    allow, ask, deny = map(decision, ("allow", "ask", "deny"))
    assert decided(a=ALLOW, b=ask) == (0, "ask")
    assert decided(a=allow, b=deny, c=ask) == (0, "deny")
    assert decided(a=allow, b=ask) == (0, "ask")
    # a crash's exit 1 would make Claude Code ignore the deny
    assert decided(a="sys.exit(1)", b=deny) == (0, "deny")
    assert dispatch(stubs(a=deny, b=BLOCK)).returncode == 2


def test_every_guard_gets_the_whole_call_on_stdin(stubs) -> None:
    echo = "print(len(sys.stdin.read()), file=sys.stderr)"
    done = dispatch(stubs(a=echo, b=ALLOW, c=echo), payload="x" * 300_000)
    assert (done.returncode, done.stderr) == (0, "300000\n300000\n")


def test_an_event_with_no_guards_is_allowed(stubs) -> None:
    done = dispatch(stubs(a=BLOCK), "PreToolUse", "Write")
    assert done.returncode == 0 and "no guards for PreToolUse Write" in done.stderr


@pytest.mark.parametrize("hooks", [HOOKS, CLOUD_HOOKS], ids=lambda hooks: hooks.parent.name)
def test_the_registration_and_the_guard_table_cover_each_other(hooks: Path) -> None:
    guards = table(hooks / "dispatch.py")
    config = json.loads((hooks / "hooks-claude.json").read_text())
    assert set(config["hooks"]) <= {"PreToolUse", "PostToolUse"}
    entries = [
        (event, e["matcher"], h)
        for event, rows in config["hooks"].items()
        for e in rows
        for h in e["hooks"]
    ]
    named = [tuple(hook["command"].split()[-2:]) for _, _, hook in entries]
    assert sorted(named) == sorted(guards)
    for (event, matcher, hook), key in zip(entries, named, strict=True):
        assert key[0] == event
        assert key[1] in matcher.split("|")
        # Claude Code drops the whole answer of a command that outlives its timeout
        assert hook["timeout"] > max(limit for _, limit in guards[key])
    # every guard shipped is run, and every guard named is shipped
    shipped = {path.name for path in hooks.glob("*.py")} - {"dispatch.py"}
    assert {guard for row in guards.values() for guard, _ in row} == shipped


def test_both_packages_ship_the_same_dispatcher() -> None:
    ours, clouds = ((h / "dispatch.py").read_text() for h in (HOOKS, CLOUD_HOOKS))
    mark = "# --- the same in every hooks package from here on ---"
    assert ours.split(mark)[1] == clouds.split(mark)[1]
    assert ours.split("\nPACKAGE = ")[0] == clouds.split("\nPACKAGE = ")[0]


def test_the_dispatcher_runs_on_the_oldest_python_and_the_standard_library_alone() -> None:
    tree = ast.parse((HOOKS / "dispatch.py").read_text(), feature_version=(3, 9))
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert {name.split(".")[0] for name in names} <= set(sys.stdlib_module_names)
