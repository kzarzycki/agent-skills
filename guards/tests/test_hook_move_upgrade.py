"""One `apm install` across a hook move leaves Bash working (#2773).

A release that moves its hooks to another package leaves, after one install, the new entries beside the old ones in
`.claude/settings.json`, whose scripts the same install deleted. The fixture is the pack before such a move (its
hooks in `gatekeeper-hooks`, wired with the pack's fail-open commands) and after it (the hooks in `guards-hooks`, which
depends on the `guards` skill that carries the push guards' scripts, #4756). Every hook command the consumer then holds, stale or new,
must let a Bash call through, and the new ones run their scripts, so none is off."""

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
from engineering.tests.test_two_target_install import (
    CLOUD_HOOKS_PACKAGE,
    GUARDS_PACKAGE,
    HOOKS_PACKAGE,
    _apm,
)

CLOUD_RUN_PACKAGE = (
    REPOSITORY / "cloud-run"
)  # #4758: the cloud-run package and its hooks, not yet in the old pack

pytestmark = pytest.mark.slow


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

    # before the move (9.0.0): the hooks are the `gatekeeper-hooks` package, which loop and engineering pull in, and
    # no `guards` skill exists
    old = source / "gatekeeper-hooks"
    shutil.move(source / "guards-hooks", old)
    shutil.rmtree(source / "guards", ignore_errors=True)
    for later in ("cloud-run-hooks", "cloud-run"):  # #4758: these packages come with the move too
        shutil.rmtree(source / later, ignore_errors=True)
        for package in ("loop", "omnigent"):
            _set_version(source / package / "apm.yml", "9.0.0", drop=later)
        _set_version(engineering / "apm.yml", "9.0.0", drop=later)
    data = yaml.safe_load((old / "apm.yml").read_text())
    data["name"] = "gatekeeper-hooks"
    data["dependencies"]["apm"] = []
    (old / "apm.yml").write_text(yaml.safe_dump(data, sort_keys=False))
    _set_version(old / "apm.yml", "9.0.0")
    hooks_json = old / "hooks" / "hooks-claude.json"
    hooks_json.write_text(hooks_json.read_text().replace("guards-hooks:", "gatekeeper-hooks:"))
    _set_version(source / "loop" / "apm.yml", "9.0.0", rename=("guards-hooks", "gatekeeper-hooks"))
    _set_version(engineering / "apm.yml", "9.0.0", rename=("guards-hooks", "gatekeeper-hooks"))
    _repin_all(source, "9.0.0")
    _run(["git", "init", "-q"], cwd=source, env=env)
    _run(["git", "add", "."], cwd=source, env=env)
    _run(["git", "commit", "-q", "-m", "before the move"], cwd=source, env=env)
    _tag_new(source, env)

    # after the move (9.1.0): `guards-hooks` and the `guards` skill it depends on, loop and engineering name the hooks,
    # every sibling pin advances together
    shutil.rmtree(old)
    for package in (HOOKS_PACKAGE, CLOUD_HOOKS_PACKAGE, CLOUD_RUN_PACKAGE, GUARDS_PACKAGE):
        shutil.copytree(
            package, source / package.name, ignore=shutil.ignore_patterns("__pycache__", "tests")
        )
    shutil.copy(REPOSITORY / "loop" / "apm.yml", source / "loop" / "apm.yml")
    shutil.copy(REPOSITORY / "omnigent" / "apm.yml", source / "omnigent" / "apm.yml")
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

    settings = json.loads((consumer / ".claude" / "settings.json").read_text())
    commands = [h["command"] for e in settings["hooks"]["PreToolUse"] for h in e["hooks"]]
    new = [c for c in commands if "/.claude/hooks/guards-hooks/" in c]
    assert len(new) == 2  # the dispatcher, on Bash and on Read (#4288)
    assert not (
        consumer / ".claude" / "hooks" / "gatekeeper-hooks" / "hooks" / "heavy_run_guard.py"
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
        if command in new:  # the new guards run their scripts, so none is off
            assert result.stderr == "", f"{command}\n{result.stderr}"
