"""#5284: ask.py and gatekeeper.py with the gatekeeper package alone, and the hook to a store adapter."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "gatekeeper"
SCRIPTS = Path("gatekeeper/skills/gatekeeper/scripts")


@pytest.fixture
def alone(tmp_path: Path) -> Path:
    """A copy of the gatekeeper package with no other package beside it, and a local-tracker checkout."""
    shutil.copytree(PACKAGE, tmp_path / "pack" / "gatekeeper")
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / ".gatekeeper.yml").write_text("tracker: local\n")
    (work / "ticket.md").write_text("# 01\n")
    return tmp_path


def run(alone: Path, script: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "HOME": str(alone / "home")}
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [sys.executable, str(alone / "pack" / SCRIPTS / script), *args],
        cwd=alone / "work",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_every_verb_and_the_gatekeeper_run_alone(alone: Path) -> None:
    opened = run(alone, "ask.py", "open", "--kind", "decision", "--ref", "ticket.md", "--id", "a")
    assert opened.returncode == 0, opened.stderr
    assert json.loads(run(alone, "ask.py", "list").stdout)[0]["id"] == "a"
    assert run(alone, "ask.py", "check").returncode == 3
    assert run(alone, "ask.py", "close", "a").returncode == 0
    assert run(alone, "ask.py", "check").returncode == 0
    policy = run(alone, "gatekeeper.py", "check", "policy")
    assert policy.returncode == 0, policy.stderr


@pytest.mark.parametrize("claim", [0, 10, 1])
def test_an_installed_adapter_serves_only_the_checkout_it_claims(alone: Path, claim: int) -> None:
    skill = alone / "pack/other/skills/runner"
    (skill / "scripts").mkdir(parents=True)
    (skill / "SKILL.md").write_text("x\n")
    (skill / "scripts/ask_store_adapter.py").write_text(
        "import json, sys\n"
        f"if sys.argv[1] == 'selected': sys.exit({claim})\n"
        "print(json.dumps(sys.argv[1:]))\nsys.exit(3)\n"
    )
    found = run(alone, "ask.py", "list", "--ref", "ticket.md")
    if claim == 0:
        assert (found.returncode, json.loads(found.stdout)) == (3, ["list", "--ref", "ticket.md"])
    elif claim == 10:
        assert (found.returncode, json.loads(found.stdout)) == (0, [])
    else:
        assert found.returncode == 1 and "could not say" in found.stderr


def test_the_gatekeeper_imports_no_other_packages_script() -> None:
    own = {path.stem for path in PACKAGE.glob("skills/*/scripts/*.py")}
    elsewhere = {path.stem for path in ROOT.glob("*/skills/*/scripts/*.py")} - own
    assert {"loop", "loop_config"} <= elsewhere
    for path in PACKAGE.glob("skills/*/scripts/*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not {name.split(".")[0] for name in names} & elsewhere, path
