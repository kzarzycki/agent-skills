"""#4288, through real `apm install`s: the release with the dispatcher replaces the entry per guard an older one wrote, and
from then on an install that changes a guard changes what the hook answers while settings.json stays byte for byte."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_consumer_e2e import SLUG, _isolated_env, _run

ROOT = Path(__file__).resolve().parents[2]
CALL = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})


def per_guard(guard: str) -> dict:
    """An entry as the releases before #4288 wrote it."""
    script = f'"${{CLAUDE_PLUGIN_ROOT}}/hooks/{guard}"'
    command = f"[ -f {script} ] || exit 0; python3 {script}"
    return {"matcher": "Bash", "hooks": [{"type": "command", "command": command, "timeout": 10}]}


@pytest.mark.slow
@pytest.mark.timeout(300)
@pytest.mark.needs_tool("apm")
def test_an_install_updates_a_guard_without_touching_the_registration(tmp_path: Path) -> None:
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    for package in ("guards", "guards-hooks"):
        shutil.copytree(
            ROOT / package, source / package, ignore=shutil.ignore_patterns("__pycache__", "tests")
        )
    hooks = source / "guards-hooks" / "hooks"
    now = {name: (hooks / name).read_text() for name in ("hooks-claude.json", "dispatch.py")}
    _run(["git", "init", "-q"], cwd=source, env=env)
    url = f"url.{source.as_uri()}.insteadOf"
    _run(["git", "config", "--global", url, f"https://github.com/{SLUG}.git"], cwd=source, env=env)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    settings = consumer / ".claude" / "settings.json"

    def release(version: str) -> list[str]:
        """Tag the source as `version` and install it; the commands registered after that."""
        for package in ("guards", "guards-hooks"):
            manifest = source / package / "apm.yml"
            data = yaml.safe_load(manifest.read_text())
            data["version"] = version
            for item in data["dependencies"]["apm"]:
                item["ref"] = f"guards-v{version}"
            manifest.write_text(yaml.safe_dump(data, sort_keys=False))
        _run(["git", "add", "-A"], cwd=source, env=env)
        _run(["git", "commit", "-q", "-m", version], cwd=source, env=env)
        for package in ("guards", "guards-hooks"):
            _run(["git", "tag", f"{package}-v{version}"], cwd=source, env=env)
        dependency = {"git": f"{SLUG}/guards-hooks", "ref": f"guards-hooks-v{version}"}
        manifest = {"name": "consumer", "version": "1.0.0", "targets": ["claude"]}
        manifest["dependencies"] = {"apm": [dependency], "mcp": []}
        (consumer / "apm.yml").write_text(yaml.safe_dump(manifest, sort_keys=False))
        _run(["apm", "install"], cwd=consumer, env=env)
        entries = json.loads(settings.read_text())["hooks"]["PreToolUse"]
        return [hook["command"] for entry in entries for hook in entry["hooks"]]

    def answer(command: str) -> tuple[int, str]:
        done = subprocess.run(
            ["sh", "-c", command],
            input=CALL,
            env={"PATH": env["PATH"], "CLAUDE_PROJECT_DIR": str(consumer)},
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stderr

    (hooks / "dispatch.py").unlink()
    old = [per_guard("secret_env_guard.py"), per_guard("approve_guard.py")]
    (hooks / "hooks-claude.json").write_text(json.dumps({"hooks": {"PreToolUse": old}}))
    assert len(release("9.0.0")) == 2

    for name, text in now.items():
        (hooks / name).write_text(text)
    commands = release("9.1.0")
    assert [c.split("/hooks/")[-1] for c in commands] == [
        'dispatch.py" PreToolUse Bash',
        'dispatch.py" PreToolUse Read',
    ]
    assert answer(commands[0]) == (0, "")

    registration = settings.read_bytes()
    edited = "import sys\nprint('updated', file=sys.stderr)\nsys.exit(2)\n"
    (hooks / "secret_env_guard.py").write_text(edited)
    release("9.2.0")
    assert settings.read_bytes() == registration
    assert answer(commands[0]) == (2, "updated\n")
