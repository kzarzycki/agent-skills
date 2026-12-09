"""The heavy-run hook reads `cloud.worker` from the loop config (#4039): the highest layer of `.agents/loop.local.yml`,
`.agents/loop.yml` and the setup's `~/.agents` files that sets it decides; only `none` keeps a heavy run on the host.
With PyYAML the hook reads the file as YAML; without it, its own reader of the two forms a person writes agrees with
YAML where it answers, and a file it can't read for sure is cloud-routed (fails closed)."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "engineering-hooks" / "hooks" / "heavy_run_guard.py"


def load(name: str, path: Path) -> object:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


guard = load("heavy_run_guard_4039", HOOK)

CASES = [
    # (.agents/loop.yml, whether the hook keeps the run on the host)
    ("cloud:\n  worker: none\n", True),
    ("cloud:\n  worker: none  # the suite needs a device\n", True),
    ('cloud:\n  worker: "none"\n', True),
    ("cloud:\n  worker: None\n", True),
    ("cloud: {worker: none}\n", True),
    ("cloud: {env: x, worker: none}\n", True),
    ("backend: omnigent\ncloud:\n  env: agent-skills-dev\n  worker: none\n", True),
    ("cloud:\n  # worker: claude-cloud\n  worker: none\n", True),
    ("cloud:\n  worker: claude-cloud\n  gate: test\n", False),
    ("cloud: {worker: claude-cloud}\n", False),
    ("cloud:\n  env: agent-skills-dev\n", False),  # unset: the default cloud worker
    ("agents:\n  lead: {autocompact: 200k}\n", False),
    ("", False),
    ("# worker: none\n", False),
    ("host:\n  worker: none\n", False),  # another section's key is no cloud.worker
    ("cloud:\n  envs:\n    acme/x:\n      worker: none\n", False),  # deeper than cloud's own keys
    ("cloud:\n  worker:\n    - none\n", False),  # not a name: cloud-routed
    ("cloud:\n  worker: [none\n", False),  # no YAML: cloud-routed
]


def repo_with(tmp_path: Path, text: str | None, local: str | None = None) -> Path:
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    if text is not None:
        (repo / ".agents" / "loop.yml").write_text(text)
    if local is not None:
        (repo / ".agents" / "loop.local.yml").write_text(local)
    return repo


@pytest.fixture(autouse=True)
def no_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty home: the setup's ~/.agents files are a test's own."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(guard.Path, "home", classmethod(lambda cls: home))
    return home


@pytest.mark.parametrize(("text", "hook"), CASES)
def test_cloud_worker_none_alone_keeps_a_heavy_run_on_the_host(
    tmp_path: Path, text: str, hook: bool
) -> None:
    repo = repo_with(tmp_path, text)
    assert (guard.loop_repo(repo) is None) == hook


@pytest.mark.parametrize(("text", "hook"), CASES)
def test_the_stdlib_reader_agrees_with_yaml_or_fails_closed(text: str, hook: bool) -> None:
    by_line = guard._worker_by_line(text)
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        data = None
    cloud = data.get("cloud") if isinstance(data, dict) else None
    by_yaml = cloud.get("worker") if isinstance(cloud, dict) else None
    if by_line is guard.UNREAD:
        return  # cloud-routed: never looser than YAML
    said_none = isinstance(by_line, str) and by_line.lower() == "none"
    assert said_none == (isinstance(by_yaml, str) and by_yaml.lower() == "none")
    assert not said_none or hook


def test_a_repo_without_gatekeeper_yml_is_no_loop_repo(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n")
    assert guard.loop_repo(repo) == repo
    (repo / ".gatekeeper.yml").unlink()
    assert guard.loop_repo(repo) is None and guard.gated_repo(repo) is None


def test_the_checkout_layer_beats_the_repo_and_the_setup_layers(
    tmp_path: Path, no_setup: Path
) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n", local="cloud:\n  worker: none\n")
    assert guard.loop_repo(repo) is None
    (repo / ".agents" / "loop.local.yml").unlink()
    assert guard.loop_repo(repo) == repo
    (repo / ".agents" / "loop.yml").write_text("backend: omnigent\n")  # the repo sets no worker
    (no_setup / ".agents").mkdir()
    (no_setup / ".agents" / "loop.yml").write_text("cloud:\n  worker: none\n")
    assert guard.loop_repo(repo) is None  # the setup's says host workers
    (no_setup / ".agents" / "loop.local.yml").write_text("cloud:\n  worker: claude-cloud\n")
    assert guard.loop_repo(repo) == repo  # this machine's beats the setup's


def test_without_pyyaml_the_hook_reads_the_line_form(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)  # an import of it fails, as in a bare python3
    assert guard.loop_repo(repo_with(tmp_path, "cloud:\n  worker: none\n")) is None
    assert guard.loop_repo(repo_with(tmp_path, "cloud:\n  worker: [none\n")) is not None


def test_the_hook_process_reads_the_loop_config_in_a_restricted_environment(tmp_path: Path) -> None:
    repo = repo_with(tmp_path, "cloud:\n  worker: claude-cloud\n")
    call = {"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "pytest -q"}}
    env = {
        "PATH": "/usr/bin:/bin",
        "RUNNER_SERVER_URL": "http://127.0.0.1:1",
        "HOME": str(tmp_path / "home"),
    }

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps(call),
            capture_output=True,
            text=True,
            cwd=repo,
            env=env,
            check=False,
        )

    assert run().returncode == 2  # cloud workers: the heavy run is refused on the host
    (repo / ".agents" / "loop.yml").write_text("cloud:\n  worker: none\n")
    assert run().returncode == 0
