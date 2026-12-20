"""One `apm install` across a hook move leaves Bash working (#2773).

A release that moves its hooks to another package leaves, after one install, the new entries beside the old ones in
`.claude/settings.json`, whose scripts the same install deleted. The fixture is the pack before such a move (its
hooks in `engineering-hooks`, wired with the pack's fail-open commands) and after it (the hooks in
`gatekeeper-hooks`, which depends on `gatekeeper`, #4238). Every hook command the consumer then holds, stale or new,
must let a Bash call through, and the new ones find the gatekeeper skill they run."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_consumer_e2e import (
    PACKAGE,
    REPOSITORY,
    SLUG,
    _copy_package,
    _isolated_env,
    _run,
)
from engineering.tests.test_two_target_install import HOOKS_PACKAGE, _apm

pytestmark = pytest.mark.slow
GUARD_SCRIPTS = ("push_merge_guard.py", "hold_guard.py", "_guard_common.py")


def _tag_new(source: Path, env: dict[str, str]) -> None:
    """Tag each package's version not tagged yet as a release does: `-dev`, which a sibling ref names (#2767), and
    its stable promotion."""
    for manifest in source.glob("*/apm.yml"):
        release = f"{manifest.parent.name}-v{yaml.safe_load(manifest.read_text())['version']}"
        for tag in (f"{release}-dev", release):
            known = subprocess.run(
                ["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"],
                cwd=source,
                env=env,
                check=False,
            )
            if known.returncode:
                _run(["git", "tag", tag], cwd=source, env=env)


def _set_version(
    manifest: Path,
    version: str,
    *,
    drop: str | None = None,
    rename: tuple[str, str] | None = None,
    repin: dict[str, str] | None = None,
) -> None:
    data = yaml.safe_load(manifest.read_text())
    data["version"] = version
    deps = data["dependencies"]["apm"]
    if drop:
        deps = [d for d in deps if not d["git"].endswith(f"/{drop}")]
    if rename:
        deps = [
            {**d, "git": d["git"].replace(*rename), "ref": d["ref"].replace(*rename)}
            if d["git"].endswith(f"/{rename[0]}")
            else d
            for d in deps
        ]
    if repin:
        updated = []
        for d in deps:
            pkg = d["git"].rsplit("/", 1)[-1] if d["git"].startswith(f"{SLUG}/") else None
            if pkg and pkg in repin:
                updated.append({**d, "ref": f"{pkg}-v{repin[pkg]}-dev"})
            else:
                updated.append(d)
        deps = updated
    data["dependencies"]["apm"] = deps
    manifest.write_text(yaml.safe_dump(data, sort_keys=False))


def _repin_all(source: Path, version: str) -> None:
    """Bump every package under `source` to `version` and align all intra-repo sibling pins, as a release does."""
    siblings = {m.parent.name: version for m in source.glob("*/apm.yml")}
    for manifest in sorted(source.glob("*/apm.yml")):
        _set_version(manifest, version, repin=siblings)


@pytest.mark.needs_tool("uv")
@pytest.mark.parametrize("release", ["0.30.0", "latest"])
def test_one_install_across_the_hook_move_leaves_bash_working(tmp_path: Path, release: str) -> None:
    apm = _apm(tmp_path, release)
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    source.mkdir()
    engineering = _copy_package(source)

    # before the move (9.0.0): gatekeeper predates the shared push guards (none of the three scripts exist there yet),
    # engineering-hooks has no gatekeeper dependency, and loop pulls no hooks package
    gk_scripts = source / "gatekeeper" / "skills" / "gatekeeper" / "scripts"
    for name in GUARD_SCRIPTS:
        (gk_scripts / name).unlink()
    old = source / "engineering-hooks"
    shutil.move(source / "gatekeeper-hooks", old)
    _set_version(old / "apm.yml", "9.0.0", drop="gatekeeper")
    (old / "apm.yml").write_text(
        (old / "apm.yml").read_text().replace("name: gatekeeper-hooks", "name: engineering-hooks")
    )
    hooks_json = old / "hooks" / "hooks-claude.json"
    hooks_json.write_text(hooks_json.read_text().replace("gatekeeper-hooks:", "engineering-hooks:"))
    _set_version(source / "loop" / "apm.yml", "9.0.0", drop="gatekeeper-hooks")
    _set_version(
        engineering / "apm.yml",
        "9.0.0",
        rename=("gatekeeper-hooks", "engineering-hooks"),
    )
    _repin_all(source, "9.0.0")
    _run(["git", "init", "-q"], cwd=source, env=env)
    _run(["git", "add", "."], cwd=source, env=env)
    _run(["git", "commit", "-q", "-m", "before the move"], cwd=source, env=env)
    _tag_new(source, env)

    # after the move (9.1.0): gatekeeper ships the shared stdlib push guards, gatekeeper-hooks depends on gatekeeper,
    # loop restores its gatekeeper-hooks dependency, and every sibling pin advances together
    shutil.rmtree(old)
    shutil.rmtree(source / "gatekeeper")
    shutil.copytree(
        REPOSITORY / "gatekeeper",
        source / "gatekeeper",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copytree(
        HOOKS_PACKAGE, source / "gatekeeper-hooks", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copy(REPOSITORY / "loop" / "apm.yml", source / "loop" / "apm.yml")
    shutil.copy(PACKAGE / "apm.yml", engineering / "apm.yml")
    _repin_all(source, "9.1.0")
    _run(["git", "add", "."], cwd=source, env=env)
    _run(["git", "commit", "-q", "-m", "after the move"], cwd=source, env=env)
    _tag_new(source, env)
    origin = tmp_path / "agent-skills.git"
    _run(["git", "clone", "-q", "--bare", str(source), str(origin)], cwd=tmp_path, env=env)
    _run(
        [
            "git",
            "config",
            "--global",
            f"url.{origin.as_uri()}.insteadOf",
            f"https://github.com/{SLUG}.git",
        ],
        cwd=tmp_path,
        env=env,
    )

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    for version in ("9.0.0", "9.1.0"):  # an upgrade is one install of the new release
        (consumer / "apm.yml").write_text(
            yaml.safe_dump(
                {
                    "name": "upgrading-consumer",
                    "version": "1.0.0",
                    "targets": ["claude"],
                    "dependencies": {
                        "apm": [{"git": f"{SLUG}/engineering", "ref": f"engineering-v{version}"}],
                        "mcp": [],
                    },
                },
                sort_keys=False,
            )
        )
        _run([str(apm), "install"], cwd=consumer, env=env)
        installed_scripts = consumer / ".claude" / "skills" / "gatekeeper" / "scripts"
        if version == "9.0.0":
            for name in GUARD_SCRIPTS:
                assert not (installed_scripts / name).exists()
        else:
            for name in GUARD_SCRIPTS:
                assert (installed_scripts / name).exists()

    settings = json.loads((consumer / ".claude" / "settings.json").read_text())
    commands = [h["command"] for e in settings["hooks"]["PreToolUse"] for h in e["hooks"]]
    new = [c for c in commands if "/.claude/hooks/gatekeeper-hooks/" in c]
    assert len(new) == 5
    assert not (
        consumer / ".claude" / "hooks" / "engineering-hooks" / "hooks" / "heavy_run_guard.py"
    ).exists()
    call = json.dumps(
        {"tool_name": "Bash", "cwd": str(consumer), "tool_input": {"command": "git push"}}
    )
    for command in commands:  # a stale entry may be left; whatever is left lets the call through
        result = subprocess.run(
            ["sh", "-c", command],
            env={"PATH": env["PATH"], "CLAUDE_PROJECT_DIR": str(consumer)},
            input=call,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"{command}\n{result.stderr}"
        if command in new:  # the new guards found the gatekeeper skill, so none is off
            assert result.stderr == "", f"{command}\n{result.stderr}"
