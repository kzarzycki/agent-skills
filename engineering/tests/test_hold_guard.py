"""The gatekeeper's hold_guard.py refuses a push to a held PR's branch and a PR created for a held issue,
and allows both once the `loop:hold` label is off (#2998). A fake `gh` on PATH answers from a JSON state file."""

import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "gatekeeper"
    / "skills"
    / "gatekeeper"
    / "scripts"
    / "hold_guard.py"
)
FAKE_GH = """#!/usr/bin/env python3
import json, os, re, sys
state = json.load(open(os.environ["FAKE_GH_STATE"]))
path = next((a for a in sys.argv[1:] if a.startswith("repos/")), "")
if re.search(r"/pulls$", path):
    print(json.dumps(state["pulls"]))
elif path.endswith("/events"):
    print(json.dumps(state["events"]))
else:
    n = path.rsplit("/", 1)[-1]
    print(json.dumps({"labels": [{"name": x} for x in state["labels"].get(n, [])]}))
"""


@pytest.fixture
def world(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    (repo / ".gatekeeper.yml").write_text("checks:\n  gate: mise run check\n")
    subprocess.run(["git", "init", "-q", "-b", "claude/work", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "remote", "add", "origin", "git@github.com:acme/widgets.git"],
        check=True,
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    state = tmp_path / "state.json"

    def set_state(labels, pulls=None):
        state.write_text(
            json.dumps(
                {
                    "labels": labels,
                    "pulls": pulls if pulls is not None else [{"number": 7, "body": "Closes #5"}],
                    "events": [
                        {
                            "event": "labeled",
                            "label": {"name": "loop:hold"},
                            "actor": {"login": "boss"},
                        }
                    ],
                }
            )
        )

    def call(command):
        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "FAKE_GH_STATE": str(state),
            "GIT_SSH_COMMAND": "false",
        }
        payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(repo)}
        done = subprocess.run(
            [sys.executable, str(SCRIPT)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        return done.returncode, done.stderr

    call.repo = repo
    call.run = lambda *argv: subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *argv],
        check=True,
        capture_output=True,
    )
    call.env = lambda: {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "FAKE_GH_STATE": str(state),
        "GIT_SSH_COMMAND": "false",
    }
    return set_state, call


def test_a_push_to_a_held_prs_branch_is_refused_naming_the_hold_and_who_set_it(world):
    set_state, call = world
    set_state({"7": ["loop:hold"]})
    code, err = call("git push -u origin claude/work")
    assert code == 2
    assert "loop:hold" in err and "@boss" in err and "#7" in err


def test_a_push_is_refused_when_the_issue_the_pr_closes_is_held(world):
    set_state, call = world
    set_state({"5": ["loop:hold"]})
    assert call("git push origin claude/work")[0] == 2


def test_opening_a_pr_for_a_held_issue_is_refused_on_every_creation_path(world):
    set_state, call = world
    set_state({"5": ["loop:hold"]}, pulls=[])
    for command in (
        "gh pr create --draft --title t --body 'Closes #5'",
        (
            "curl -sS -X POST -H 'Content-Type: application/json' https://api.github.com/repos/acme/widgets/pulls"
            ' -d \'{"title":"t","head":"claude/work","base":"main","body":"Closes #5"}\''
        ),
    ):
        code, err = call(command)
        assert code == 2, command
        assert "loop:hold" in err and "#5" in err


def test_once_the_hold_is_cleared_the_push_and_the_pr_go_through(world):
    set_state, call = world
    set_state({"7": ["loop:hold"], "5": ["loop:hold"]})
    assert call("git push origin claude/work")[0] == 2
    set_state({"7": [], "5": []})
    assert call("git push origin claude/work")[0] == 0
    assert call("gh pr create --draft --body 'Closes #5'")[0] == 0


def test_an_unrelated_command_and_an_unreadable_label_are_allowed(world):
    set_state, call = world
    set_state({"7": ["loop:hold"]})
    assert call("git status")[0] == 0
    assert call("git push --delete origin claude/work")[0] == 0


def branch_with_commit(call, message):
    call.run("commit", "--allow-empty", "-m", "base")
    call.run("update-ref", "refs/remotes/origin/main", "HEAD")
    call.run("commit", "--allow-empty", "-m", message)


def test_the_first_push_of_a_branch_is_refused_when_a_commit_names_a_held_issue_before_any_pr_exists(
    world,
):
    set_state, call = world
    branch_with_commit(call, "Build it\n\nImplements #5")
    set_state({"5": ["loop:hold"]}, pulls=[])
    code, err = call("git push -u origin claude/work")
    assert code == 2
    assert "#5" in err and "@boss" in err
    set_state({"5": []}, pulls=[])
    assert call("git push -u origin claude/work")[0] == 0


def test_a_pr_that_implements_a_held_issue_is_refused_like_one_that_closes_it(world):
    set_state, call = world
    set_state({"5": ["loop:hold"]}, pulls=[])
    assert call("gh pr create --draft --body 'Implements #5'")[0] == 2


def test_git_pre_push_hook_refuses_a_held_branch_for_an_agent_with_no_claude_hook(world):
    set_state, call = world
    branch_with_commit(call, "Closes #5")
    set_state({"5": ["loop:hold"]}, pulls=[])
    # the pushed commit, whose log names #5: the hold reads the commits pushed (#4238)
    oid = call.run("rev-parse", "HEAD").stdout.decode().strip()
    refs = f"refs/heads/claude/work {oid} refs/heads/claude/work " + "0" * 40 + "\n"

    def run():
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--pre-push",
                "origin",
                "git@github.com:acme/widgets.git",
            ],
            input=refs,
            capture_output=True,
            text=True,
            cwd=call.repo,
            env=call.env(),
            check=False,
        )

    done = run()
    assert done.returncode == 1 and "loop:hold" in done.stderr
    set_state({"5": []}, pulls=[])
    assert run().returncode == 0


def test_the_commits_judged_before_a_pr_are_those_since_the_branch_origin_names(
    stale_head, monkeypatch
):
    """A stale origin/HEAD (main) would read trunk's own commits as the branch's, holding it for trunk's issue (#3197)."""
    spec = importlib.util.spec_from_file_location("hold_guard", SCRIPT)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    repo, seed = stale_head.repo, stale_head.origin.parent / "seed"
    stale_head.git(
        seed, "commit", "--allow-empty", "-qm", "Landed\n\nCloses #9"
    )  # trunk's own, already merged
    stale_head.git(seed, "push", "-q", str(stale_head.origin), "trunk")
    stale_head.git(repo, "fetch", "-q", "origin")
    stale_head.git(repo, "switch", "-qc", "claude/work", "origin/trunk")
    stale_head.git(repo, "commit", "--allow-empty", "-qm", "Build it\n\nCloses #5")
    monkeypatch.setattr(guard, "api", lambda cwd, *args: [])
    asked = []
    monkeypatch.setattr(guard, "held", lambda cwd, repo, number: asked.append(number) or "")
    assert guard.branch_held(repo, "acme/widgets", "claude/work") == ""
    assert asked == [5]


@pytest.mark.parametrize(
    "legacy_file",
    ["docs/agents/gatekeeper.md", "docs/agents/loop.md"],
)
def test_legacy_layout_without_gatekeeper_yml_fails_closed(
    tmp_path: Path, legacy_file: str
) -> None:
    """#4188: legacy docs/agents/{gatekeeper,loop}.md without .gatekeeper.yml fails closed on every entry point."""
    repo = tmp_path / "legacy"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    target = repo / legacy_file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# legacy\n")

    # --git-pre-push exits 1
    pre_push = subprocess.run(
        [sys.executable, str(SCRIPT), "--git-pre-push"],
        input=f"refs/heads/feat {'a' * 40} refs/heads/feat {'0' * 40}\n",
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    assert pre_push.returncode == 1, pre_push.stderr
    assert legacy_file in pre_push.stderr and ".gatekeeper.yml" in pre_push.stderr

    # --pre-push exits 1
    old_pre_push = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--pre-push",
            "origin",
            "https://github.com/acme/widgets.git",
        ],
        input=f"refs/heads/feat {'a' * 40} refs/heads/feat {'0' * 40}\n",
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    assert old_pre_push.returncode == 1, old_pre_push.stderr
    assert legacy_file in old_pre_push.stderr and ".gatekeeper.yml" in old_pre_push.stderr

    # PreToolUse git push exits 2
    payload = json.dumps(
        {"tool_name": "Bash", "tool_input": {"command": "git push origin feat"}, "cwd": str(repo)}
    )
    hook = subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert hook.returncode == 2, hook.stderr
    assert legacy_file in hook.stderr and ".gatekeeper.yml" in hook.stderr


def test_genuinely_ungated_repo_stays_allowed(tmp_path: Path) -> None:
    """#4188: a repo with neither .gatekeeper.yml nor legacy docs/agents/{gatekeeper,loop}.md exits 0."""
    repo = tmp_path / "ungated"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    pre_push = subprocess.run(
        [sys.executable, str(SCRIPT), "--git-pre-push"],
        input=f"refs/heads/feat {'a' * 40} refs/heads/feat {'0' * 40}\n",
        capture_output=True,
        text=True,
        cwd=repo,
        check=False,
    )
    assert pre_push.returncode == 0, pre_push.stderr
