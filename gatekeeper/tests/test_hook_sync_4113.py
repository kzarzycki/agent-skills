"""hook_sync.py: one run after `apm install` rewrites or drops every hook entry whose pack script the install moved or
removed, in `.claude/settings.json`, `.claude/apm-hooks.json` and `.pre-commit-config.yaml`, so no Bash call is refused
by a missing script and no one edits an entry by hand (#4113). The tree is a consumer's after one install across both
cases: a pruned hook (`.claude/hooks/engineering/hooks/heavy_run_guard.py`, wired bare, which exits 2) and the
`engineering-hooks` -> `guards` rename (the install wrote the new entries beside the old ones)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[1] / "skills/gatekeeper/scripts/hook_sync.py"
GUARDS = ("heavy_run_guard.py", "secret_env_guard.py", "push_merge_guard.py", "hold_guard.py")
NEW = ".claude/hooks/guards-hooks/hooks"
OLD = ".claude/hooks/engineering-hooks/hooks"
PRUNED = ".claude/hooks/engineering/hooks/heavy_run_guard.py"
BASH_CALL = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})


def fail_open(path: str, package: str) -> str:
    """A hook command as the pack wires it: skip a missing script with a warning, else run it."""
    return (
        f'f="${{CLAUDE_PROJECT_DIR}}/{path}"; [ -f "$f" ] || {{ echo "{package}: $f is missing, hook skipped" >&2;'
        ' exit 0; }; exec python3 "$f"'
    )


def group(commands: list[str], source: str | None = None) -> dict:
    found: dict = {
        "matcher": "Bash",
        "hooks": [{"type": "command", "command": c} for c in commands],
    }
    if source:
        found["_apm_source"] = source
    return found


OWN_HOOK = "python3 tools/own_hook.py"  # the project's own, outside the pack's trees
HOME_HOOK = "python3 ~/.claude/hooks/mine/guard.py"  # the user's, under their home
RENAMED = [fail_open(f"{OLD}/{g}", "engineering-hooks") for g in GUARDS]
CURRENT = [fail_open(f"{NEW}/{g}", "guards-hooks") for g in GUARDS]

PRE_COMMIT = f"""\
repos:
  - repo: local
    hooks:
      - id: push_merge_guard
        name: push_merge_guard
        entry: python3 {OLD}/push_merge_guard.py --git-pre-push
        language: system
        stages: [pre-push]
      - id: hold_guard
        name: hold_guard
        entry: python3 {OLD}/hold_guard.py --git-pre-push
        language: system
        stages: [pre-push]
      - id: pruned_guard
        name: pruned_guard
        entry: python3 .claude/hooks/engineering/hooks/gone_guard.py --git-pre-push
        language: system
        stages: [pre-push]
      - id: own
        name: own
        entry: python3 tools/own_hook.py
        language: system
"""


def consumer(tmp_path: Path, *, beside: bool = True) -> Path:
    """The tree after one install: the new package's scripts on disk, the old ones deleted, their entries kept.
    `beside` is whether the install also wrote the new package's entries."""
    root = tmp_path / "consumer"
    (root / NEW).mkdir(parents=True)
    for name in GUARDS:
        (root / NEW / name).write_text("import sys\nsys.exit(0)\n")
    (root / "tools").mkdir()
    (root / "tools/own_hook.py").write_text("import sys\nsys.exit(0)\n")
    settings = [group([f'python3 "$CLAUDE_PROJECT_DIR"/{PRUNED}', *RENAMED, OWN_HOOK, HOME_HOOK])]
    apm = [group([f'python3 "$CLAUDE_PROJECT_DIR"/{PRUNED}'], "kzarzycki/agent-skills/engineering")]
    apm.append(group(RENAMED, "kzarzycki/agent-skills/engineering-hooks"))
    if beside:
        settings.append(group(CURRENT))
        apm.append(group(CURRENT, "kzarzycki/agent-skills/guards-hooks"))
    (root / ".claude/settings.json").write_text(
        json.dumps({"permissions": {"allow": []}, "hooks": {"PreToolUse": settings}}, indent=2)
        + "\n"
    )
    (root / ".claude/apm-hooks.json").write_text(json.dumps({"PreToolUse": apm}, indent=2) + "\n")
    (root / ".pre-commit-config.yaml").write_text(PRE_COMMIT)
    return root


def sync(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def commands(path: Path, nested: bool) -> list[str]:
    data = json.loads(path.read_text())
    events = data["hooks"] if nested else data
    return [h["command"] for groups in events.values() for g in groups for h in g["hooks"]]


def pack_commands(root: Path) -> list[str]:
    return [
        c
        for c in commands(root / ".claude/settings.json", True)
        if ".claude/hooks/" in c and "~" not in c
    ]


@pytest.mark.parametrize("beside", [True, False])
def test_one_run_leaves_every_pack_hook_runnable_and_each_guard_wired_once(
    tmp_path: Path, beside: bool
) -> None:
    root = consumer(tmp_path, beside=beside)
    done = sync(root)
    assert done.returncode == 0, done.stderr
    for name, nested in ((".claude/settings.json", True), (".claude/apm-hooks.json", False)):
        found = commands(root / name, nested)
        assert not any(OLD in c or PRUNED in c for c in found), (name, found)
        for guard in GUARDS:
            assert sum(f"{NEW}/{guard}" in c for c in found) == 1, (name, guard, found)
    # every pack command lets a Bash call through, as Claude Code runs it from the project
    for command in pack_commands(root):
        ran = subprocess.run(
            ["bash", "-c", command],
            input=BASH_CALL,
            capture_output=True,
            text=True,
            cwd=root,
            env={"CLAUDE_PROJECT_DIR": str(root), "PATH": "/usr/bin:/bin"},
            check=False,
        )
        assert ran.returncode == 0 and "missing" not in ran.stderr, (command, ran.stderr)


def test_the_projects_own_and_the_users_hooks_and_other_settings_stay(tmp_path: Path) -> None:
    root = consumer(tmp_path)
    assert sync(root).returncode == 0
    settings = json.loads((root / ".claude/settings.json").read_text())
    assert settings["permissions"] == {"allow": []}
    found = commands(root / ".claude/settings.json", True)
    assert OWN_HOOK in found and HOME_HOOK in found


def test_a_renamed_entry_names_the_package_that_runs_it(tmp_path: Path) -> None:
    root = consumer(tmp_path, beside=False)
    assert sync(root).returncode == 0
    assert fail_open(f"{NEW}/hold_guard.py", "guards-hooks") in pack_commands(root)


def test_pre_commit_paths_are_rewritten_and_a_pruned_hook_is_removed(tmp_path: Path) -> None:
    root = consumer(tmp_path)
    done = sync(root)
    assert done.returncode == 0, done.stderr
    config = yaml.safe_load((root / ".pre-commit-config.yaml").read_text())
    hooks = {h["id"]: h["entry"] for h in config["repos"][0]["hooks"]}
    assert hooks == {
        "push_merge_guard": f"python3 {NEW}/push_merge_guard.py --git-pre-push",
        "hold_guard": f"python3 {NEW}/hold_guard.py --git-pre-push",
        "own": "python3 tools/own_hook.py",
    }


def test_a_second_run_changes_nothing_and_check_says_whether_a_run_is_due(tmp_path: Path) -> None:
    root = consumer(tmp_path)
    due = sync(root, "--check")
    assert due.returncode == 1 and "would: " in due.stdout
    assert (
        ".claude/hooks/engineering-hooks" in (root / ".claude/settings.json").read_text()
    )  # --check wrote nothing
    assert sync(root).returncode == 0
    files = [
        root / ".claude/settings.json",
        root / ".claude/apm-hooks.json",
        root / ".pre-commit-config.yaml",
    ]
    before = [f.read_text() for f in files]
    again = sync(root)
    assert again.returncode == 0 and again.stdout == ""
    assert [f.read_text() for f in files] == before
    assert sync(root, "--check").returncode == 0


def test_a_tree_with_nothing_stale_is_not_written(tmp_path: Path) -> None:
    root = consumer(tmp_path)
    (root / ".claude/settings.json").write_text(
        json.dumps({"hooks": {"PreToolUse": [group(CURRENT)]}})
        + "\n"  # one line: a rewrite would reformat it
    )
    text = (root / ".claude/settings.json").read_text()
    (root / ".pre-commit-config.yaml").unlink()
    (root / ".claude/apm-hooks.json").unlink()
    done = sync(root)
    assert done.returncode == 0 and done.stdout == ""
    assert (root / ".claude/settings.json").read_text() == text


def test_a_script_two_packages_ship_is_named_and_left(tmp_path: Path) -> None:
    root = consumer(tmp_path, beside=False)
    (root / ".claude/hooks/other-hooks/hooks").mkdir(parents=True)
    (root / ".claude/hooks/other-hooks/hooks/hold_guard.py").write_text("")
    done = sync(root)
    assert done.returncode == 1
    assert f"{OLD}/hold_guard.py is missing" in done.stderr and "other-hooks" in done.stderr
    assert any(f"{OLD}/hold_guard.py" in c for c in pack_commands(root))


OWN_ONLY = """\
repos:
  - repo: local
    hooks:
      - id: own
        name: own
        # replaced .claude/hooks/engineering/hooks/heavy_run_guard.py
        entry: python3 tools/own_hook.py  # was .claude/hooks/engineering/hooks/heavy_run_guard.py
        language: system
      # - id: old_guard
      #   entry: python3 .claude/hooks/engineering/hooks/heavy_run_guard.py
      # - id: renamed_guard
      #   entry: python3 .claude/hooks/engineering-hooks/hooks/hold_guard.py
"""


def test_pre_commit_comments_naming_a_missing_path_change_nothing(tmp_path: Path) -> None:
    """A comment is no hook: one naming a pruned or renamed path leaves the file as it is (verifier F1, pass 1)."""
    root = consumer(tmp_path)
    (root / ".pre-commit-config.yaml").write_text(OWN_ONLY)
    done = sync(root)
    assert done.returncode == 0, done.stderr
    assert (root / ".pre-commit-config.yaml").read_text() == OWN_ONLY
    assert ".pre-commit-config.yaml" not in done.stdout


def test_a_pruned_path_outside_a_hook_item_is_named_and_nothing_is_removed(tmp_path: Path) -> None:
    root = consumer(tmp_path)
    text = "repos:\n  - repo: .claude/hooks/engineering/hooks/gone\n    rev: v1\n    hooks:\n      - id: x\n"
    (root / ".pre-commit-config.yaml").write_text(text)
    done = sync(root)
    assert done.returncode == 1 and "outside a hook item" in done.stderr
    assert (root / ".pre-commit-config.yaml").read_text() == text


def test_removing_the_last_hook_keeps_the_repo_and_the_comments_after_it(tmp_path: Path) -> None:
    root = consumer(tmp_path)
    (root / ".pre-commit-config.yaml").write_text(
        "repos:\n  - repo: local\n    hooks:\n      - id: gone\n"
        "        entry: python3 .claude/hooks/engineering/hooks/gone_guard.py\n"
        "      # a note about the next repo\n  - repo: other\n    hooks:\n      - id: y\n"
    )
    assert sync(root).returncode == 0
    text = (root / ".pre-commit-config.yaml").read_text()
    config = yaml.safe_load(text)
    assert config["repos"] == [
        {"repo": "local", "hooks": []},
        {"repo": "other", "hooks": [{"id": "y"}]},
    ]
    assert "# a note about the next repo" in text


@pytest.mark.parametrize("named", [True, False])
def test_a_stale_guard_entry_the_new_packages_dispatcher_runs_is_dropped(
    tmp_path: Path, named: bool
) -> None:
    """#4288: the new package registers only `dispatch.py`. A stale entry of a guard it runs is a duplicate; a guard it
    does not name still needs its own entry, so that one is rewritten as before."""
    root = consumer(tmp_path, beside=False)
    guards = GUARDS if named else GUARDS[:-1]
    (root / NEW / "dispatch.py").write_text(f"GUARDS = {json.dumps(guards)}\n")
    dispatch = fail_open(f"{NEW}/dispatch.py", "guards-hooks") + " PreToolUse Bash"
    for name, nested in ((".claude/settings.json", True), (".claude/apm-hooks.json", False)):
        data = json.loads((root / name).read_text())
        (data["hooks"] if nested else data)["PreToolUse"].append(group([dispatch]))
        (root / name).write_text(json.dumps(data))
    done = sync(root)
    assert done.returncode == 0, done.stderr
    kept = [] if named else [fail_open(f"{NEW}/{GUARDS[-1]}", "guards-hooks")]
    assert sorted(pack_commands(root)) == sorted([*kept, dispatch])
