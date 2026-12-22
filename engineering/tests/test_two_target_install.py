"""The pack installs into a project that targets both Claude and Codex on every apm a consumer runs, and its hooks
reach Claude only (#2683).

apm 0.36 removed hook filename routing: every hook file in a package reaches every target the package serves, and an
install is refused when Codex would newly activate `hooks/hooks-claude.json`. The hooks therefore live in
`guards-hooks`, whose `apm.yml` says `target: claude` and which depends on `gatekeeper`, whose push guards its
wrappers run (#4238); `engineering` and `loop` depend on it."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_consumer_e2e import (
    PACKAGE,
    _copy_package,
    _expected_skills,
    _installed_skills,
    _isolated_env,
    _publish,
    _run,
)

pytestmark = pytest.mark.slow

# the apm releases consumers pin (their mise.toml) and the newest one, which `uv tool install` resolves
APM_RELEASES = ["0.30.0", "0.33.0", "latest"]
HOOKS_PACKAGE = PACKAGE.parent / "guards-hooks"
CLOUD_HOOKS_PACKAGE = PACKAGE.parent / "cloud-run-hooks"
GUARDS_PACKAGE = PACKAGE.parent / "guards"
GUARDS_SKILL = GUARDS_PACKAGE / "skills" / "guards"


def _apm(tmp_path: Path, release: str) -> Path:
    """One apm release in a tool directory of its own. It is fetched with this machine's network, before the
    install's isolated environment cuts it off."""
    requirement = "apm-cli" if release == "latest" else f"apm-cli=={release}"
    tools, bin_dir = tmp_path / "uv-tools", tmp_path / "uv-bin"
    _run(
        ["uv", "tool", "install", requirement],
        cwd=tmp_path,
        env={**os.environ, "UV_TOOL_DIR": str(tools), "UV_TOOL_BIN_DIR": str(bin_dir)},
    )
    return bin_dir / "apm"


def test_the_hooks_package_serves_claude_only_and_engineering_depends_on_it() -> None:
    hooks = yaml.safe_load((HOOKS_PACKAGE / "apm.yml").read_text())
    assert hooks["target"] == "claude"
    assert (HOOKS_PACKAGE / "hooks" / "hooks-claude.json").is_file()
    assert not (
        HOOKS_PACKAGE / ".claude-plugin"
    ).exists()  # apm 0.39 would deploy a native plugin, no settings hooks
    engineering = yaml.safe_load((PACKAGE / "apm.yml").read_text())
    assert engineering["targets"] == ["claude", "codex", "antigravity"]
    # the hooks depend on the guards skill, which ships the push guards to every target and depends on nothing, never
    # the reverse (#4756)
    assert hooks["dependencies"]["apm"] == [
        {
            "git": "kzarzycki/agent-skills/guards",
            "ref": f"guards-v{engineering['version']}-dev",
            "skills": ["guards"],
        }
    ]
    guards = yaml.safe_load((GUARDS_PACKAGE / "apm.yml").read_text())
    assert guards["dependencies"]["apm"] == []
    assert guards["targets"] == ["claude", "codex", "antigravity"]
    assert not (GUARDS_PACKAGE / "hooks").exists(), "a hook file would reach every target"
    cloud_hooks = yaml.safe_load((CLOUD_HOOKS_PACKAGE / "apm.yml").read_text())
    assert (
        cloud_hooks["target"] == "claude"
    )  # #4758: the heavy-run hook, a hooks package of its own
    assert not (CLOUD_HOOKS_PACKAGE / ".claude-plugin").exists()
    assert [item["git"] for item in cloud_hooks["dependencies"]["apm"]] == [
        "kzarzycki/agent-skills/guards",
        "kzarzycki/agent-skills/cloud-run",
    ]
    for package in ("engineering", "loop"):
        manifest = yaml.safe_load((PACKAGE.parent / package / "apm.yml").read_text())
        for hooks in ("guards-hooks", "cloud-run-hooks"):
            assert {
                "git": f"kzarzycki/agent-skills/{hooks}",
                "ref": f"{hooks}-v{engineering['version']}-dev",  # the same release's tag (#2767)
            } in manifest["dependencies"]["apm"], (package, hooks)
    assert not (PACKAGE / "hooks").exists(), (
        "a hook file in engineering would reach Codex on apm 0.36+"
    )


@pytest.mark.needs_tool("uv")
@pytest.mark.parametrize("release", APM_RELEASES)
def test_engineering_installs_into_a_two_target_project(tmp_path: Path, release: str) -> None:
    apm = _apm(tmp_path, release)
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    _copy_package(source)
    for package in (HOOKS_PACKAGE, CLOUD_HOOKS_PACKAGE, GUARDS_PACKAGE):
        shutil.copytree(
            package,
            source / package.name,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "tests"),
        )
    _publish(tmp_path, env, source)
    version = yaml.safe_load((PACKAGE / "apm.yml").read_text())["version"]

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    (consumer / "apm.yml").write_text(
        yaml.safe_dump(
            {
                "name": "two-target-consumer",
                "version": "1.0.0",
                "targets": ["claude", "codex"],
                "dependencies": {
                    "apm": [{"git": "kzarzycki/agent-skills/engineering", "ref": f"^{version}"}],
                    "mcp": [],
                },
            },
            sort_keys=False,
        )
    )
    installed = _run([str(apm), "install"], cwd=consumer, env=env)
    assert "newly activate" not in installed.stdout + installed.stderr

    expected = _expected_skills()
    assert _installed_skills(consumer, ".agents") == expected  # Codex gets every skill
    # Claude gets each one loose too, never through a native plugin, which a live session caches (#4288)
    assert _installed_skills(consumer, ".claude") == expected
    settings = json.loads((consumer / ".claude" / "settings.json").read_text())
    assert not settings.get("enabledPlugins")
    assert not (consumer / ".agents" / "plugins").exists()
    commands = [h["command"] for e in settings["hooks"]["PreToolUse"] for h in e["hooks"]]
    # the dispatchers alone are registered (#4288), and apm deployed every guard they run beside them
    assert sorted(
        re.search(r"([\w-]+)/hooks/dispatch\.py\" (PreToolUse \w+)$", c).groups() for c in commands
    ) == [
        ("cloud-run-hooks", "PreToolUse Bash"),
        ("guards-hooks", "PreToolUse Bash"),
        ("guards-hooks", "PreToolUse Read"),
    ]
    for package in (HOOKS_PACKAGE, CLOUD_HOOKS_PACKAGE):
        deployed = consumer / ".claude" / "hooks" / package.name / "hooks"
        assert {p.name for p in (package / "hooks").glob("*.py")} <= {
            p.name for p in deployed.iterdir()
        }
    assert all(
        "/.claude/hooks/guards-hooks/" in c or "/.claude/hooks/cloud-run-hooks/" in c
        for c in commands
    )
    # each installed hook finds the guards skill APM deployed beside it, so none is off (#4756): a call it allows
    # says nothing, where a hook without the skill's _guard_common.py names that on stderr
    call = json.dumps(
        {"tool_name": "Bash", "cwd": str(consumer), "tool_input": {"command": "git push"}}
    )
    for command in commands:
        ran = subprocess.run(
            ["sh", "-c", command],
            env={"PATH": env["PATH"], "CLAUDE_PROJECT_DIR": str(consumer)},
            input=call,
            capture_output=True,
            text=True,
            check=False,
        )
        assert (ran.returncode, ran.stderr) == (0, ""), command
    # hooks reach .claude/ only: no hook file, script or manifest anywhere Codex reads. The guards skill's push
    # guards are no hooks: they are git's pre-push hook for any agent, so Codex gets them as part of the skill
    # (#4756)
    guards = consumer / ".agents" / "skills" / "guards" / "scripts"
    assert {"push_merge_guard.py", "hold_guard.py", "_guard_common.py"} <= {
        p.name for p in guards.iterdir()
    }
    assert leaked_hooks(consumer) == []


@pytest.mark.needs_tool("apm")
def test_engineering_installs_into_a_three_target_project(tmp_path: Path) -> None:
    """Claude, Codex and Antigravity at once (#4238, #4756): every agent gets the guards skill's push guards, git's
    pre-push hook for any agent, and only Claude gets guards-hooks' wrappers."""
    from engineering.tests.e2e.conformance import install_fixture

    consumer = install_fixture(tmp_path, ("claude", "codex", "antigravity")).consumer
    guards = consumer / ".agents" / "skills" / "guards" / "scripts"
    assert {"push_merge_guard.py", "hold_guard.py", "_guard_common.py"} <= {
        p.name for p in guards.iterdir()
    }
    wrappers = consumer / ".claude" / "hooks" / "guards-hooks" / "hooks"
    assert {
        "push_merge_guard.py",
        "hold_guard.py",
        "poll_loop_guard.py",
        "secret_env_guard.py",
    } <= {p.name for p in wrappers.iterdir()}
    cloud = consumer / ".claude" / "hooks" / "cloud-run-hooks" / "hooks"
    assert "cloud_run_guard.py" in {p.name for p in cloud.iterdir()}
    assert leaked_hooks(consumer) == []


def leaked_hooks(consumer: Path) -> list[Path]:
    """guards-hooks' files under a non-Claude target (#4495): a file under a `hooks/` directory, or one named as
    a guards-hooks file the guards skill doesn't ship itself (its push guards are the skill's, for any
    agent). A skill script merely named for hooks, such as the gatekeeper's `hook_sync.py`, is no leaked hook."""
    skill_scripts = {p.name for p in (GUARDS_SKILL / "scripts").iterdir()}
    hook_only = {
        p.name
        for hooks in (HOOKS_PACKAGE, CLOUD_HOOKS_PACKAGE)
        for p in (hooks / "hooks").iterdir()
    } - skill_scripts
    return [
        path
        for root in (".agents", ".codex", ".gemini", ".agent")
        if (consumer / root).exists()
        for path in (consumer / root).rglob("*")
        if path.is_file()
        and ("hooks" in path.relative_to(consumer / root).parts[:-1] or path.name in hook_only)
    ]


def test_leaked_hooks_flags_a_hook_wrapper_and_ignores_a_skill_script(tmp_path: Path) -> None:
    """#4495: a guards-hooks wrapper or any file under a `hooks/` directory in `.agents/` is a leak; the
    guards skill's push guards (and any skill script such as `hook_sync.py`) are not."""
    scripts = tmp_path / ".agents" / "skills" / "guards" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("hook_sync.py", "push_merge_guard.py", "hold_guard.py"):
        (scripts / name).write_text("")
    assert leaked_hooks(tmp_path) == []

    wrapper = tmp_path / ".agents" / "cloud_run_guard.py"
    shutil.copy(CLOUD_HOOKS_PACKAGE / "hooks" / "cloud_run_guard.py", wrapper)
    manifest = tmp_path / ".codex" / "hooks" / "anything.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}")
    assert sorted(leaked_hooks(tmp_path)) == sorted([wrapper, manifest])


@pytest.mark.needs_tool("apm")
def test_a_codex_only_project_gets_a_working_pre_push_guard(tmp_path: Path) -> None:
    """#4756: a project that installs for Codex alone still gets the push guards git's pre-push hook runs, as the
    `guards` skill's scripts, and no hook file at all."""
    from engineering.tests.e2e.conformance import install_fixture

    consumer = install_fixture(tmp_path, ("codex",)).consumer
    scripts = consumer / ".agents" / "skills" / "guards" / "scripts"
    assert {"push_merge_guard.py", "hold_guard.py", "_guard_common.py"} <= {
        p.name for p in scripts.iterdir()
    }
    assert not (consumer / ".claude").exists()
    assert leaked_hooks(consumer) == []
    for guard in (
        "push_merge_guard.py",
        "hold_guard.py",
    ):  # a push outside a gated repo is allowed, from git's hook
        ran = subprocess.run(
            [sys.executable, str(scripts / guard), "--git-pre-push"],
            cwd=consumer,
            input="",
            capture_output=True,
            text=True,
            check=False,
        )
        assert (ran.returncode, ran.stderr) == (0, ""), guard
