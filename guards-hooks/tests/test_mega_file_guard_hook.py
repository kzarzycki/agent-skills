"""The mega_file_guard hook refuses a whole-file read of a huge file (#4942)."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1] / "hooks"
HOOK = HOOKS / "mega_file_guard.py"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".agents").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "big.py").write_text("x = 1\n" * 20_000)  # 120,000 bytes
    (tmp_path / "long.txt").write_text("\n" * 2001)
    (tmp_path / "small.py").write_text("x = 1\n" * 2000)
    return tmp_path


def hook(cwd, tool="Read", hook_path=HOOK, **tool_input):
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}
    return subprocess.run(
        [sys.executable, str(hook_path)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_whole_read_of_a_mega_file_is_refused_with_the_ways_to_read_a_part(repo):
    result = hook(repo, file_path=str(repo / "big.py"))
    assert result.returncode == 2
    assert "120000 bytes, over 100000" in result.stderr
    assert "smart_read.py" in result.stderr and "--list" in result.stderr
    assert "<symbol>" in result.stderr and "offset and limit" in result.stderr
    # the command it prints runs
    command = next(line for line in result.stderr.splitlines() if "--list" in line)
    listed = subprocess.run(command, shell=True, capture_output=True, text=True, check=False)
    assert listed.returncode == 0, listed.stderr


def test_the_line_limit_and_an_unknown_language(repo):
    result = hook(repo, tool="read_file", path="long.txt")
    assert result.returncode == 2
    assert "2001 lines, over 2000" in result.stderr
    assert "smart_read" not in result.stderr


@pytest.mark.parametrize(
    "tool_input",
    [
        {"file_path": "big.py", "offset": 1},
        {"file_path": "big.py", "limit": 50},
        {"AbsolutePath": "big.py", "StartLine": 1, "EndLine": 9},
        {"file_path": "small.py"},
        {"file_path": "gone.py"},
        {"file_path": "."},
        {},
    ],
)
def test_other_reads_pass(repo, tool_input):
    assert hook(repo, **tool_input).returncode == 0


def test_binary_and_rendered_files_and_other_tools_pass(repo):
    (repo / "blob.bin").write_bytes(b"\0" * 200_000)
    (repo / "shot.png").write_bytes(b"x" * 200_000)
    assert hook(repo, file_path="blob.bin").returncode == 0
    assert hook(repo, file_path="shot.png").returncode == 0
    assert hook(repo, tool="Edit", file_path="big.py").returncode == 0


def test_bad_input_passes(repo):
    for payload in ("", "not json", "[]", '{"tool_name": "Read", "tool_input": 3}'):
        result = subprocess.run(
            [sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, check=False
        )
        assert result.returncode == 0


@pytest.mark.parametrize(
    "name", [".agents/guards.yml", ".agents/guards.local.yml", "home/.agents/guards.yml"]
)
def test_its_own_switch_turns_it_off(repo, name):
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text("mega_file: off\n")
    assert hook(repo, file_path="big.py").returncode == 0


def test_the_home_switch_holds_outside_a_checkout(tmp_path_factory, monkeypatch):
    outside = tmp_path_factory.mktemp("outside")
    monkeypatch.setenv("HOME", str(outside / "home"))
    (outside / "big.py").write_text("x = 1\n" * 20_000)
    assert hook(outside, file_path="big.py").returncode == 2
    (outside / "home" / ".agents").mkdir(parents=True)
    (outside / "home" / ".agents" / "guards.yml").write_text("mega_file: off\n")
    assert hook(outside, file_path="big.py").returncode == 0


def test_no_other_switch_turns_it_off(repo):
    (repo / ".agents" / "guards.yml").write_text(
        "push_merge: off\npoll_loop: off\nleak_guard: off\nignore_branches: ['*']\n"
    )
    assert hook(repo, file_path="big.py").returncode == 2


def test_the_limits_are_configurable(repo):
    config = repo / ".agents" / "guards.yml"
    config.write_text("mega_file_max_bytes: 200_000  # ours\nmega_file_max_lines: 30000\n")
    assert hook(repo, file_path="big.py").returncode == 0
    config.write_text("mega_file_max_lines: 10\n")
    assert hook(repo, file_path="small.py").returncode == 2
    config.write_text("mega_file_max_bytes: lots\n")
    assert hook(repo, file_path="big.py").returncode == 2


def test_without_the_guards_skill_it_allows_and_says_so(repo, tmp_path_factory):
    alone = tmp_path_factory.mktemp("alone") / "hooks"
    alone.mkdir()
    for name in ("mega_file_guard.py", "poll_loop_guard.py"):
        (alone / name).write_text((HOOKS / name).read_text())
    result = hook(repo, hook_path=alone / "mega_file_guard.py", file_path="big.py")
    assert result.returncode == 0
    assert "no guards skill" in result.stderr


def test_the_hook_is_registered_for_reads():
    config = json.loads((HOOKS / "hooks-claude.json").read_text())
    entry = next(e for e in config["hooks"]["PreToolUse"] if e["matcher"] == "Read|read_file")
    assert entry["hooks"][0]["command"].endswith('/hooks/dispatch.py" PreToolUse Read')
    assert '("PreToolUse", "Read"): (("mega_file_guard.py", ' in (HOOKS / "dispatch.py").read_text()


def test_it_suggests_symbol_reads_for_what_smart_read_reads():
    def load(path):
        spec = importlib.util.spec_from_file_location(f"loaded_{path.stem}", path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    scripts = HOOKS.parents[1] / "guards" / "skills" / "guards" / "scripts"
    assert load(HOOK).SYMBOL_READS == load(scripts / "smart_read.py").SUPPORTED
