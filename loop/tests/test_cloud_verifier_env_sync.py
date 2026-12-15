"""cloud_verifier.py env-sync: is the cloud environment's copy of the setup script the base branch's (#989)?

Driven against a fake environment API (post_json) and a real git repo whose `main` holds the setup script.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path

import pytest
from test_cloud_verifier import cv

PATH = cv.SETUP_SCRIPT
NEW = "#!/bin/bash\necho new\n"
OLD = "#!/bin/bash\necho old\n"
CONFIG = {
    "init_script": OLD,
    "environment": {"KEEP": "1"},
    "network_config": {"allowed_hosts": ["example.com"]},
    "other": {"deep": [1, 2]},
}


@pytest.fixture
def synced(tmp_path, monkeypatch):
    """A repo whose main has NEW as its setup script, and a fake environment holding `state`; calls are recorded."""
    repo = tmp_path / "repo"
    (repo / PATH).parent.mkdir(parents=True)
    (repo / PATH).write_text(NEW)
    for cmd in (
        ["init", "-q", "-b", "main"],
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x"],
    ):
        subprocess.run(["git", "-C", str(repo), *cmd], check=True)
    monkeypatch.chdir(repo)
    state = {"name": "dev", "description": "d", "config": json.loads(json.dumps(CONFIG))}
    calls: list[tuple[str, dict | None]] = []

    def post_json(url: str, body: dict | None, headers: dict) -> dict:
        calls.append((url, body))
        if body is not None:
            state.update(name=body["name"], description=body["description"], config=body["config"])
        return json.loads(json.dumps(state))

    monkeypatch.setattr(cv, "post_json", post_json)
    monkeypatch.setattr(cv, "claude_headers", dict)
    return state, calls


def test_env_sync_reports_in_sync_when_the_environment_has_the_base_branchs_script(
    synced, capsys
) -> None:
    state, calls = synced
    state["config"]["init_script"] = NEW
    assert cv.main(["env-sync", "--env", "env_1"]) == 0
    assert capsys.readouterr().out.startswith("in sync")
    assert all(body is None for _, body in calls)  # a read, nothing posted


def test_env_sync_reports_stale_with_the_apply_command_and_exits_1(synced, capsys) -> None:
    state, calls = synced
    assert cv.main(["env-sync", "--env", "env_1"]) == 1
    out = capsys.readouterr().out
    assert "environment setup is stale" in out
    assert "env-sync --env env_1" in out and "--apply" in out
    assert state["config"]["init_script"] == OLD  # without --apply nothing is posted
    assert all(body is None for _, body in calls)


def test_env_sync_apply_changes_only_init_script_and_confirms_it(synced, capsys) -> None:
    _state, calls = synced
    assert cv.main(["env-sync", "--env", "env_1", "--apply"]) == 0
    posts = [body for _, body in calls if body is not None]
    assert len(posts) == 1
    assert posts[0]["config"] == {**CONFIG, "init_script": NEW}  # every other key as it was
    assert (posts[0]["name"], posts[0]["description"]) == ("dev", "d")
    assert capsys.readouterr().out.startswith("applied")
    assert calls[-1][1] is None  # read back after the post


def test_env_sync_apply_exits_1_when_the_environment_does_not_keep_the_script(
    synced, monkeypatch, capsys
) -> None:
    _state, _ = synced
    keep = cv.post_json

    def ignoring(url, body, headers):
        return keep(url, None, headers)  # a post the server drops

    monkeypatch.setattr(cv, "post_json", ignoring)
    assert cv.main(["env-sync", "--env", "env_1", "--apply"]) == 1
    assert "did not keep" in capsys.readouterr().err


def commit(repo: Path, *files: str, branch: str | None = None) -> None:
    if branch:
        subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", branch], check=True)
    subprocess.run(["git", "-C", str(repo), "add", *files], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "-m",
            "y",
        ],
        check=True,
    )


def test_a_script_the_base_lacks_is_never_read_from_the_working_tree(synced) -> None:
    """F2: the base holds the script its .agents/loop.yml names; an untracked default one in the checkout is not
    published, and once the base names none it is refused rather than read."""
    _, calls = synced
    repo = Path.cwd()
    (repo / "ci").mkdir()
    (repo / "ci" / "setup.sh").write_text("#!/bin/bash\necho named\n")
    (repo / cv.LOOP_YML).write_text("cloud:\n  setup_script: ci/setup.sh\n")
    subprocess.run(["git", "-C", str(repo), "rm", "-q", "--cached", PATH], check=True)
    commit(repo, "ci", cv.LOOP_YML)
    (repo / PATH).write_text("#!/bin/bash\necho untracked\n")
    assert cv.main(["env-sync", "--env", "env_1", "--apply"]) == 0
    posted = next(body for _, body in calls if body is not None)
    assert posted["config"]["init_script"] == "#!/bin/bash\necho named\n"
    subprocess.run(["git", "-C", str(repo), "rm", "-q", "--cached", cv.LOOP_YML], check=True)
    commit(repo)
    posts = len([body for _, body in calls if body is not None])
    assert cv.main(["env-sync", "--env", "env_1", "--apply"]) == 2
    assert len([body for _, body in calls if body is not None]) == posts
    assert cv.main(["env-sync", "--env", "env_1", "--script", "ci/absent.sh", "--apply"]) == 2


def test_the_declared_setup_script_and_the_configured_environment_are_resolved_without_arguments(
    synced, capsys, tmp_path, monkeypatch
) -> None:
    """F3: the base's .agents/loop.yml `cloud.setup_script` picks the script, the loop config's `cloud.env` the environment; the
    claude CLI's pin in .claude/settings.local.json is never read back (#4037)."""
    state, calls = synced
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home" / ".agents").mkdir(parents=True)
    (tmp_path / "home" / ".agents" / "loop.yml").write_text("cloud:\n  env: env_conf\n")
    repo = Path.cwd()
    (repo / cv.LOOP_YML).write_text("cloud:\n  setup_script: ci/setup.sh\n")
    (repo / "ci").mkdir()
    (repo / "ci" / "setup.sh").write_text("#!/bin/bash\necho declared\n")
    commit(repo, cv.LOOP_YML, "ci")
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.local.json").write_text(
        json.dumps({"remote": {"defaultEnvironmentId": "env_pin"}})
    )
    state["config"]["init_script"] = NEW  # matches the default script, not the declared one
    assert cv.main(["env-sync"]) == 1
    assert calls[0][0].endswith("/env_conf")
    assert "ci/setup.sh" in capsys.readouterr().out


def test_the_printed_apply_command_runs_the_script_by_its_real_path_with_arguments_intact(
    synced, capsys
) -> None:
    """F5: split as a shell would, the command names this script's absolute path and a path with a space as one argument."""
    repo = Path.cwd()
    (repo / "ci dir").mkdir()
    (repo / "ci dir" / "s.sh").write_text("#!/bin/bash\necho spaced\n")
    commit(repo, "ci dir")
    assert cv.main(["env-sync", "--env", "env_1", "--script", "ci dir/s.sh"]) == 1
    command = capsys.readouterr().out.split("apply it with: ", 1)[1].strip()
    argv = shlex.split(command)
    assert argv[0] == "python3" and Path(argv[1]).is_absolute() and Path(argv[1]).is_file()
    assert argv[argv.index("--script") + 1] == "ci dir/s.sh" and argv[-1] == "--apply"


def test_a_trailing_space_is_a_difference_but_a_trailing_newline_is_not(synced) -> None:
    """F7: only the final newline is normalised, so a change that alters a command's meaning is seen."""
    state, _ = synced
    state["config"]["init_script"] = NEW.rstrip("\n")
    assert cv.main(["env-sync", "--env", "env_1"]) == 0
    state["config"]["init_script"] = NEW.rstrip("\n") + " \n"
    assert cv.main(["env-sync", "--env", "env_1"]) == 1


def test_the_script_is_read_from_the_base_named_by_base(synced) -> None:
    """F1: --base picks the ref (a landing's freshly fetched one), not whatever local main holds."""
    state, _ = synced
    repo = Path.cwd()
    (repo / PATH).write_text("#!/bin/bash\necho later\n")
    commit(repo, PATH, branch="later")
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "main"], check=True)
    state["config"]["init_script"] = "#!/bin/bash\necho later\n"
    assert cv.main(["env-sync", "--env", "env_1"]) == 1  # main still has NEW
    assert cv.main(["env-sync", "--env", "env_1", "--base", "later"]) == 0
    assert cv.main(["env-sync", "--env", "env_1", "--base", "nope"]) == 2


def test_the_base_is_the_branch_origin_names_over_a_stale_origin_head(
    stale_head, monkeypatch
) -> None:
    """The setup script is read from origin's default branch, trunk, not the clone's stale record of main (#3197)."""
    monkeypatch.chdir(stale_head.repo)
    assert cv.base_ref() == "origin/trunk"


def test_env_sync_dry_run_and_diff_flag_print_unified_diff_and_refuse_diff_with_apply(
    synced, capsys
) -> None:
    """#4309: dry-run and --diff print a unified diff between live and base scripts; --diff with --apply is refused."""
    state, calls = synced
    for extra in ([], ["--diff"]):
        assert cv.main(["env-sync", "--env", "env_1", *extra]) == 1
        out = capsys.readouterr().out
        assert "--- live:dev (env_1)" in out
        assert f"+++ main:{PATH}" in out
        assert "-echo old" in out
        assert "+echo new" in out
        assert "environment setup is stale" in out
        assert state["config"]["init_script"] == OLD
    assert all(body is None for _, body in calls)

    assert cv.main(["env-sync", "--env", "env_1", "--diff", "--apply"]) == 2
    assert "--diff and --apply cannot be used together" in capsys.readouterr().err
    assert all(body is None for _, body in calls)


def test_env_sync_guards_incubating_template_script_unless_forced(synced, capsys) -> None:
    """#4309: an uncustomized incubating template shows the diff without suggesting --apply, refuses --apply without
    --force, and applies only with --apply --force; a later body comment mentioning incubating is not guarded."""
    state, calls = synced
    repo = Path.cwd()
    template = (
        "#!/bin/bash\n# claude-cloud setup script (incubating: not proven yet).\necho template\n"
    )
    (repo / PATH).write_text(template)
    commit(repo, PATH)

    assert cv.main(["env-sync", "--env", "env_1"]) == 1
    out = capsys.readouterr().out
    assert "--- live:dev (env_1)" in out
    assert "-echo old" in out
    assert "+echo template" in out
    assert "marked incubating" in out
    assert "apply it with:" not in out
    assert all(body is None for _, body in calls)

    assert cv.main(["env-sync", "--env", "env_1", "--apply"]) == 2
    assert "marked incubating" in capsys.readouterr().err
    assert "--force" in (
        cv.main(["env-sync", "--env", "env_1", "--apply"]) and capsys.readouterr().err
    )
    assert state["config"]["init_script"] == OLD
    assert all(body is None for _, body in calls)

    assert cv.main(["env-sync", "--env", "env_1", "--apply", "--force"]) == 0
    assert capsys.readouterr().out.startswith("applied")
    assert state["config"]["init_script"] == template

    # A script with `incubating:` only after a command is not an incubating template
    assert not cv.is_incubating_script("#!/bin/bash\nset -e\n# incubating: body note\n")


@pytest.mark.parametrize("setting", ["null", "none"])
def test_env_sync_respects_cloud_setup_script_opt_out(synced, capsys, setting: str) -> None:
    """#4309: cloud.setup_script: null|none skips env-sync dry-run with no API call and refuses --apply without
    --script; passing --script overrides the opt-out."""
    _, calls = synced
    repo = Path.cwd()
    (repo / cv.LOOP_YML).write_text(f"cloud:\n  setup_script: {setting}\n")
    commit(repo, cv.LOOP_YML)

    assert cv.main(["env-sync", "--env", "env_1"]) == 0
    assert "skipped: cloud.setup_script is disabled" in capsys.readouterr().out
    assert calls == []

    assert cv.main(["env-sync", "--env", "env_1", "--apply"]) == 2
    assert "cloud.setup_script is disabled" in capsys.readouterr().err
    assert calls == []

    # Explicit --script still works when opted out
    assert cv.main(["env-sync", "--env", "env_1", "--script", PATH]) == 1
    assert "--- live:dev (env_1)" in capsys.readouterr().out
