"""The leak_guard PreToolUse hook refuses an outbound gh post that leaks (#4937)."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "leak_guard.py"
SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "guards"
    / "skills"
    / "guards"
    / "scripts"
    / "leak_guard.py"
)
spec = importlib.util.spec_from_file_location("leak_guard_hook_test", SCRIPT)
assert spec and spec.loader
lg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lg)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".agents").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("LOOP_DENY_LIST", raising=False)
    return tmp_path


def call(command, cwd):
    return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}


@pytest.mark.parametrize(
    "command",
    [
        'gh issue create --title t --body "see /Users/alice/dev/x"',
        'gh pr comment 3 -b "log at /home/bob/out.txt"',
        'gh pr create --title "/Users/alice/x" --body ok',
        'gh api repos/o/r/issues/1/comments -f body="/Users/alice/x"',
        'cd /tmp && gh pr review 4 --comment --body "/Users/alice/x"',
        "gh issue comment 1 --body \"$(cat <<'EOF'\nsee /Users/alice/dev\nEOF\n)\"",
        "bash -c 'gh pr edit 2 --body /Users/alice/x'",
    ],
)
def test_a_leaking_post_is_refused(repo, command):
    code, line = lg.hook_verdict(call(command, repo))
    assert code == 2 and "[home-path]" in line


@pytest.mark.parametrize(
    "command",
    [
        'gh pr comment 3 --body "no leak here"',
        "cd /Users/alice/dev/repo && gh pr create --title t --body ok",
        "gh pr view 3 --json body",
        "gh api repos/o/r/pulls",
        "ls /Users/alice/dev",
        'gh pr comment 3 --body "/Users/alice/x  leak-guard: allow"',
    ],
)
def test_other_commands_pass(repo, command):
    assert lg.hook_verdict(call(command, repo)) == (0, "")


def test_a_private_term_and_a_body_file_are_refused(repo, monkeypatch):
    (repo / "deny.txt").write_text("acme-secret-host\n")
    monkeypatch.setenv("LOOP_DENY_LIST", str(repo / "deny.txt"))
    (repo / "body.md").write_text("runs on Acme-Secret-Host\n")
    assert lg.hook_verdict(call("gh issue create --title t --body-file body.md", repo))[0] == 2
    assert lg.hook_verdict(call("gh issue create --title acme-secret-host", repo))[0] == 2


def test_the_switch_follows_only_its_own_key(repo):
    cmd = 'gh pr comment 3 --body "/Users/alice/x"'
    (repo / ".agents" / "guards.yml").write_text("poll_loop: off\npush_merge: off\n")
    assert lg.hook_verdict(call(cmd, repo))[0] == 2
    (repo / ".agents" / "guards.yml").write_text("leak_guard: off\n")
    assert lg.hook_verdict(call(cmd, repo)) == (0, "")


def test_the_wrapper_exits_2_with_the_reason_and_fails_open_on_junk(repo):
    payload = json.dumps(call('gh pr comment 3 --body "/Users/alice/x"', repo))
    done = subprocess.run(
        [sys.executable, str(HOOK)], input=payload, text=True, capture_output=True, check=False
    )
    assert done.returncode == 2 and "home-path" in done.stderr
    junk = subprocess.run(
        [sys.executable, str(HOOK)], input="not json", text=True, capture_output=True, check=False
    )
    assert junk.returncode == 0


@pytest.mark.parametrize(
    "command",
    [
        'gh pr comment 1 --body "[a](file:///Users/alice/x)"',
        "gh api repos/o/r/issues/1/comments --field=body=/Users/alice/x",
        "gh api repos/o/r/issues/1/comments --raw-field=body=/Users/alice/x",
        "gh api repos/o/r/issues/1/comments --input=sub/body.json",
        "cd sub && gh issue create --title t --body-file body.md",
    ],
)
def test_the_long_flag_forms_file_urls_and_cd_are_read(repo, command):
    (repo / "sub").mkdir()
    (repo / "sub" / "body.json").write_text('{"body": "/Users/alice/x"}')
    (repo / "sub" / "body.md").write_text("/Users/alice/x\n")
    assert lg.hook_verdict(call(command, repo))[0] == 2
