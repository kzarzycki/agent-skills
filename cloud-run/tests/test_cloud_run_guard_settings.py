"""The cloud-run hook's own switch (``.agents/cloud-run.yml``), and that it needs neither the loop nor Omnigent (#4758)."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "cloud-run-hooks" / "hooks" / "cloud_run_guard.py"
spec = importlib.util.spec_from_file_location("cloud_run_guard_settings", SCRIPT)
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home directory with no settings of the machine's own."""
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: path))
    return path


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    (path / ".git").mkdir(parents=True)
    (path / ".git" / "HEAD").write_text("ref: refs/heads/feature\n")
    (path / ".claude").mkdir()
    (path / ".claude" / "settings.local.json").write_text(
        json.dumps({"remote": {"defaultEnvironmentId": "env_test"}})
    )
    return path


def verdict(repo: Path, command: str = "pytest") -> int:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo)}
    return guard.verdict(payload, {})[0]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_the_hook_acts_with_the_loop_off_and_without_omnigent(repo: Path) -> None:
    """``Engineering loop: off``, a loop config that keeps workers on hosts and no ``RUNNER_SERVER_URL`` are the
    loop's and Omnigent's; this hook reads none of them."""
    write(repo / "AGENTS.local.md", "Engineering loop: off\n")
    write(repo / ".agents" / "loop.yml", "cloud:\n  worker: none\n")
    write(
        repo / ".agents" / "guards.yml", "ignore_branches: [feature]\n"
    )  # the guards', not this hook's
    assert verdict(repo) == 2  # no .gatekeeper.yml either


def test_loop_off_in_the_loops_files_does_not_switch_it_off_but_its_own_setting_does(
    repo: Path,
) -> None:
    write(repo / "CLAUDE.local.md", "Engineering loop: off\n")
    assert verdict(repo) == 2
    write(repo / ".agents" / "cloud-run.yml", "guard: off\n")
    assert verdict(repo) == 0


@pytest.mark.parametrize(
    "text", ["guard: on\n", "guard: true\n", "ignore_branches: []\n", "guard: [\n", ""]
)
def test_any_other_or_unreadable_setting_leaves_the_guard_on(repo: Path, text: str) -> None:
    write(repo / ".agents" / "cloud-run.yml", text)
    assert verdict(repo) == 2


def test_the_checkouts_local_layer_wins_over_the_repos_and_the_homes(
    repo: Path, home: Path
) -> None:
    write(home / ".agents" / "cloud-run.yml", "guard: off\n")
    assert verdict(repo) == 0  # the machine's layer
    write(repo / ".agents" / "cloud-run.yml", "guard: on\n")
    assert verdict(repo) == 2  # the repo's wins over the machine's
    write(repo / ".agents" / "cloud-run.local.yml", "guard: off\n")
    assert verdict(repo) == 0  # this checkout's wins over the repo's


@pytest.fixture(params=["pyyaml", "no-pyyaml"])
def yaml_reader(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run with PyYAML and with its import blocked, as on a machine whose python3 has none."""
    if request.param == "no-pyyaml":
        monkeypatch.setitem(sys.modules, "yaml", None)


@pytest.mark.parametrize(
    "text",
    [
        "ignore_branches:\n  - feature\n",
        "ignore_branches:  # why\n\n  # spikes\n  - spike/*\n\n  - 'feat*'  # mine\nguard: on\n",
        'ignore_branches:\n- "feature"\n',
        "ignore_branches: [spike/*, 'feature']\n",
    ],
)
def test_block_and_flow_lists_read_the_same_with_and_without_pyyaml(
    repo: Path, yaml_reader: None, text: str
) -> None:
    write(repo / ".agents" / "cloud-run.yml", text)
    assert verdict(repo) == 0


@pytest.mark.parametrize(
    "text",
    [
        "ignore_branches:\n  - [feature]\n",
        "ignore_branches:\n  - feature\n  - name: spike\n",
        "ignore_branches:\n  - feature\n    - spike\n",
        "ignore_branches:\n  feature: on\n",
    ],
)
def test_a_nested_or_mixed_list_is_unread_without_pyyaml(
    repo: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)
    write(repo / ".agents" / "cloud-run.yml", text)
    assert verdict(repo) == 2


def test_ignore_branches_leaves_a_matching_branch_alone(repo: Path, yaml_reader: None) -> None:
    write(repo / ".agents" / "cloud-run.yml", "ignore_branches:\n  - feat*\n  - spike/*\n")
    assert verdict(repo) == 0
    write(repo / ".agents" / "cloud-run.yml", "ignore_branches: [spike/*]\n")
    assert verdict(repo) == 2
    write(repo / ".git" / "HEAD", "ref: refs/heads/spike/x\n")
    assert verdict(repo) == 0
    write(repo / ".git" / "HEAD", "0" * 40 + "\n")  # a detached HEAD is never ignored
    assert verdict(repo) == 2


def test_an_unpinned_checkout_is_allowed_with_one_notice_line(repo: Path) -> None:
    (repo / ".claude" / "settings.local.json").unlink()
    payload = {"tool_name": "Bash", "tool_input": {"command": "pytest"}, "cwd": str(repo)}
    code, line = guard.verdict(payload, {})
    assert code == 0 and line == guard.NOTICE and "\n" not in line
    assert "claude_cloud.py setup" in line and "guard: off" in line
    assert guard.verdict({**payload, "tool_input": {"command": "git status"}}, {}) == (0, "")


def test_a_pinned_refusal_names_the_package_script_and_a_cloud_session_is_never_refused(
    repo: Path,
) -> None:
    payload = {"tool_name": "Bash", "tool_input": {"command": "mise run check"}, "cwd": str(repo)}
    code, line = guard.verdict(payload, {})
    assert code == 2 and "claude_cloud.py" in line and " run --checkout " in line
    assert "omnigent" not in line.lower() and "claude-cloud-run" not in line
    assert guard.verdict(payload, {"CLAUDE_CODE_REMOTE": "true"}) == (0, "")


def test_the_refusal_finds_the_skills_script_in_this_pack() -> None:
    script = Path(guard.launcher(SCRIPT.parents[2]))
    assert script.parts[-4:] == ("skills", "cloud-run", "scripts", "claude_cloud.py")
    assert script.is_file()


def test_the_refusal_placeholder_names_the_cloud_run_skill(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(guard, "__file__", str(repo / "x" / "hooks" / "cloud_run_guard.py"))
    assert guard.launcher(repo) == "<cloud-run>/scripts/claude_cloud.py"
