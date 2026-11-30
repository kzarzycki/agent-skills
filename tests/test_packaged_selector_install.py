"""The test selector ships in the gatekeeper package (#3201): `apm install` of the gatekeeper alone deploys
scripts/affected_tests.py and scripts/cross_change_tests.py, its lock's `deployed_files` lists them, and the deployed
copy selects a consumer's tests with no `tools/` beside it."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_consumer_e2e import (
    SLUG,
    _copy_package,
    _isolated_env,
    _publish,
    _run,
    _write_manifest,
)

REPOSITORY = Path(__file__).resolve().parents[1]
SELECTOR = ("affected_tests.py", "cross_change_tests.py")


@pytest.mark.slow
@pytest.mark.timeout(300)
@pytest.mark.needs_tool("apm")
def test_an_apm_install_of_the_gatekeeper_deploys_the_selector_and_it_selects(
    tmp_path: Path,
) -> None:
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    _copy_package(source)
    _publish(tmp_path, env, source)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    version = yaml.safe_load((REPOSITORY / "gatekeeper/apm.yml").read_text())["version"]
    _write_manifest(consumer / "apm.yml", {"git": f"{SLUG}/gatekeeper", "ref": f"^{version}"})
    _run(["apm", "install"], cwd=consumer, env=env)

    deployed = {
        path
        for entry in yaml.safe_load((consumer / "apm.lock.yaml").read_text())["dependencies"]
        for path in entry.get("deployed_files", [])
    }
    for target in (".claude", ".agents"):
        for name in SELECTOR:
            assert f"{target}/skills/gatekeeper/scripts/{name}" in deployed
    assert not (consumer / "tools").exists()

    for name, text in {
        "pyproject.toml": '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
        "uv.lock": "version = 1\n",
        "tests/test_a.py": "def test_a(): pass\n",
        "tests/unit/conftest.py": "",
        "tests/unit/test_u.py": "def test_u(): pass\n",
    }.items():
        (consumer / name).parent.mkdir(parents=True, exist_ok=True)
        (consumer / name).write_text(text)
    _run(["git", "init", "-q", "-b", "main"], cwd=consumer, env=env)
    _run(["git", "add", "-A"], cwd=consumer, env=env)
    _run(["git", "commit", "-qm", "base"], cwd=consumer, env=env)
    _run(["git", "checkout", "-qb", "work"], cwd=consumer, env=env)
    (consumer / "tests/unit/conftest.py").write_text("# setup\n")
    _run(["git", "commit", "-qam", "conftest"], cwd=consumer, env=env)
    for name in SELECTOR:
        done = subprocess.run(
            [sys.executable, f".claude/skills/gatekeeper/scripts/{name}", "main"],
            cwd=consumer,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert (done.returncode, done.stdout.split()) == (0, ["tests/unit/test_u.py"]), done.stderr
