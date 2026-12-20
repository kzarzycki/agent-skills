"""#4756: the guards read their settings from `.agents/guards.yml`, never `.agents/loop.yml`, and depend on nothing."""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest
import yaml

from guards.tests.test_push_guard_scope import (  # noqa: F401  (fixtures pytest finds by name)
    MERGE,
    OPEN_INTO_MAIN,
    bare_template,
    claude,
    forge,
    isolated_git,
    merged,
    merged_templates,
    pc,
    row,
    run_hook,
)

PACKAGE = Path(__file__).resolve().parents[1]
ROOT = PACKAGE.parent


def write(where: Path, name: str, text: str) -> None:
    (where / ".agents").mkdir(exist_ok=True)
    (where / ".agents" / name).write_text(text)


@pytest.mark.slow
def test_guards_yml_lists_a_branch_the_merge_guard_skips(merged, forge, tmp_path):  # noqa: F811
    env = {**forge.env, "HOME": str(tmp_path / "home")}
    forge.set(pulls=OPEN_INTO_MAIN)
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1  # an open PR into main: refused
    write(merged, "guards.yml", "ignore_branches: [pr]\n")
    forge.set(pulls=OPEN_INTO_MAIN)
    assert run_hook(MERGE, merged, row(merged), env=env) == (0, "")
    assert forge.asked() == ""  # a listed branch is never looked up
    assert claude("git push origin pr", merged, dict(env)) == (0, "")


@pytest.mark.slow
def test_guards_yml_local_layer_clears_the_list_and_loop_yml_is_never_read(merged, forge, tmp_path):  # noqa: F811
    env = {**forge.env, "HOME": str(tmp_path / "home")}
    write(
        merged, "loop.yml", "loop:\n  ignore_branches: [pr]\n"
    )  # where the key used to live: read by no guard
    write(merged, "loop.local.yml", "loop:\n  ignore_branches: [pr]\n")
    forge.set(pulls=OPEN_INTO_MAIN)
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1
    write(merged, "guards.yml", "ignore_branches: [pr]\n")
    forge.set(pulls=OPEN_INTO_MAIN)
    assert run_hook(MERGE, merged, row(merged), env=env) == (0, "")
    write(
        merged, "guards.local.yml", "ignore_branches: []\n"
    )  # this checkout clears the team's list
    forge.set(pulls=OPEN_INTO_MAIN)
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1


def test_guards_yml_is_unread_so_the_guard_stays_on(merged, forge, tmp_path):  # noqa: F811
    env = {**forge.env, "HOME": str(tmp_path / "home")}
    write(merged, "guards.yml", "ignore_branches: [pr\n")
    forge.set(pulls=OPEN_INTO_MAIN)
    assert run_hook(MERGE, merged, row(merged), env=env)[0] == 1


def test_the_guards_read_no_loop_yml_and_import_nothing_but_the_standard_library():
    for script in ("push_merge_guard.py", "hold_guard.py", "_guard_common.py"):
        source = (PACKAGE / "skills" / "guards" / "scripts" / script).read_text()
        assert "loop_layers" not in source and "loop.local.yml" not in source
        tree = ast.parse(source, feature_version=(3, 9))
        imported = {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        } | {
            node.module.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        assert imported - {"__future__", "_guard_common"} <= set(sys.stdlib_module_names), script


def test_the_guards_skill_depends_on_nothing_and_the_gatekeeper_ships_no_guard_script():
    manifest = yaml.safe_load((PACKAGE / "apm.yml").read_text())
    assert manifest["name"] == "guards" and manifest["dependencies"]["apm"] == []
    assert manifest["targets"] == [
        "claude",
        "codex",
        "antigravity",
    ]  # git's pre-push hook runs on any of them
    assert not (PACKAGE / "hooks").exists()  # a hook file would reach every target (#2683)
    scripts = ROOT / "gatekeeper" / "skills" / "gatekeeper" / "scripts"
    assert not [p.name for p in scripts.iterdir() if "_guard" in p.name]
    hooks = yaml.safe_load((ROOT / "guards-hooks" / "apm.yml").read_text())
    assert hooks["target"] == "claude"
    assert [d["git"] for d in hooks["dependencies"]["apm"]] == ["kzarzycki/agent-skills/guards"]
    wiring = json.loads((ROOT / "guards-hooks" / "hooks" / "hooks-claude.json").read_text())
    commands = [h["command"] for e in wiring["hooks"]["PreToolUse"] for h in e["hooks"]]
    assert all("gatekeeper" not in c for c in commands)
