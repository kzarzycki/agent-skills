"""omnigent_agent.py: a claude-cloud start sends remote_url, cloud_ref and cloud_environment_id on POST /v1/sessions,
and needs no trusted launch dir, no launch-dir pin and no ~/.claude.json (#3432)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
)

omnigent_agent = base.omnigent_agent
URL = "https://example.com/acme/widget.git"


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def checkout(tmp_path: Path, env: str = "") -> Path:
    """A checkout of URL on branch `feature`; with `env`, its `.agents/loop.local.yml` names that cloud environment."""
    root = tmp_path / "co"
    root.mkdir()
    git("init", "-q", "-b", "feature", cwd=root)
    git("remote", "add", "origin", URL, cwd=root)
    git("commit", "-q", "--allow-empty", "-m", "one", cwd=root)
    if env:
        (root / ".agents").mkdir()
        (root / ".agents/loop.local.yml").write_text(f"cloud:\n  env: {env}\n")
    return root


def posting(harness: str = omnigent_agent.CLOUD_HARNESS) -> base.Posting:
    og = base.Posting()
    og.harnesses = {"claude-cloud": harness, "codex": "codex-native"}
    return og


def no_login(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbid() -> list[dict]:
        raise AssertionError("the claude login must not be asked")

    monkeypatch.setattr(omnigent_agent, "cloud_environments", forbid)


def test_the_create_body_carries_the_cloud_fields_of_a_claude_cloud_start(tmp_path: Path) -> None:
    og = posting()
    cloud = {"remote_url": URL, "cloud_ref": "feature", "cloud_environment_id": "env_1"}
    omnigent_agent.start(
        og, "claude-cloud", "t", "do X", tmp_path / "r.md", None, 0, cloud_body=cloud
    )
    assert {k: og.bodies[0][k] for k in cloud} == cloud


def test_no_cloud_field_goes_to_a_start_that_is_not_claude_cloud_or_names_none(
    tmp_path: Path,
) -> None:
    og = posting()
    cloud = {"remote_url": URL, "cloud_ref": "feature", "cloud_environment_id": "env_1"}
    omnigent_agent.start(og, "codex", "t", "do X", tmp_path / "r.md", None, 0, cloud_body=cloud)
    omnigent_agent.start(og, "claude-cloud", "u", "do X", tmp_path / "s.md", None, 0)
    for body in og.bodies:
        assert not {"remote_url", "cloud_ref", "cloud_environment_id"} & body.keys()


def test_the_target_comes_from_the_checkouts_remote_branch_and_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_login(monkeypatch)
    root = checkout(tmp_path, env="env_pin")
    assert omnigent_agent.cloud_target(root) == {
        "remote_url": URL,
        "cloud_ref": "feature",
        "cloud_environment_id": "env_pin",
    }
    # a flag wins over each of them; an env id is not looked up on the login
    assert omnigent_agent.cloud_target(root, "https://x/y.git", "main", "env_flag") == {
        "remote_url": "https://x/y.git",
        "cloud_ref": "main",
        "cloud_environment_id": "env_flag",
    }


def test_a_flag_alone_makes_the_target_with_no_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_login(monkeypatch)
    plain = tmp_path / "plain"
    plain.mkdir()
    assert omnigent_agent.cloud_target(plain) == {}
    assert omnigent_agent.cloud_target(plain, URL, "main", "env_1") == {
        "remote_url": URL,
        "cloud_ref": "main",
        "cloud_environment_id": "env_1",
    }


def test_an_env_name_is_resolved_on_the_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        omnigent_agent,
        "cloud_environments",
        lambda: [{"environment_id": "env_dev", "name": "widget-dev"}],
    )
    assert omnigent_agent.cloud_target(tmp_path, cloud_env="widget-dev") == {
        "cloud_environment_id": "env_dev"
    }


def test_a_start_from_an_untrusted_checkout_with_no_claude_config_posts_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = posting()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))
    no_login(monkeypatch)
    # the autouse fixture trusts every folder: read the real answer, which is "none", and the config is absent
    monkeypatch.setattr(omnigent_agent, "folder_trusted", base.REAL_TRUSTED)
    assert not (Path.home() / ".claude.json").exists()
    root = checkout(tmp_path, env="env_pin")
    (root / "tmp" / "loop").mkdir(parents=True)
    (root / "brief.md").write_text("do the task\n")
    monkeypatch.chdir(root)
    argv = ["start", "claude-cloud", "t", "brief.md", "tmp/loop/report.md", "--top-level"]
    assert omnigent_agent.main(argv) == 0
    body = og.bodies[0]
    assert (body["remote_url"], body["cloud_ref"], body["cloud_environment_id"]) == (
        URL,
        "feature",
        "env_pin",
    )
    # the flags replace what the checkout gives
    flags = ["--remote-url", "https://x/y.git", "--cloud-ref", "main", "--cloud-env", "env_flag"]
    assert (
        omnigent_agent.main(["start", "claude-cloud", "u", "brief.md", "tmp/loop/r2.md", *flags])
        == 0
    )
    body = og.bodies[1]
    assert (body["remote_url"], body["cloud_ref"], body["cloud_environment_id"]) == (
        "https://x/y.git",
        "main",
        "env_flag",
    )


def test_a_launch_dirs_synthetic_branch_is_no_cloud_ref(tmp_path: Path) -> None:
    root = checkout(tmp_path, env="env_pin")
    git("checkout", "-q", "-b", "launch/ld1", cwd=root)
    assert "cloud_ref" not in omnigent_agent.cloud_target(root)
    assert omnigent_agent.cloud_target(root, cloud_ref="main")["cloud_ref"] == "main"


def test_a_pr_start_sends_the_prs_branch_not_the_head_before_the_move(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        omnigent_agent, "pr_head", lambda *a: "c" * 40
    )  # a cloud --pr start reads the tip (#4623)
    monkeypatch.setattr(omnigent_agent, "pr_branch", lambda *a: "pr-branch")  # #947
    og = posting()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))
    monkeypatch.setattr(omnigent_agent, "pr_repo", lambda *_a, **_k: "acme/widget")
    root = checkout(tmp_path, env="env_pin")
    (root / "tmp" / "loop").mkdir(parents=True)
    (root / "brief.md").write_text("do the task\n")
    monkeypatch.chdir(root)

    def move(workspace: Path, pr: int, repo: str = "") -> None:
        git("checkout", "-q", "-b", "pr-branch", cwd=workspace)

    monkeypatch.setattr(omnigent_agent, "move_head", move)
    argv = ["start", "claude-cloud", "t", "brief.md", "tmp/loop/report.md", "--pr", "7"]
    assert omnigent_agent.main(argv) == 0
    assert og.bodies[0]["cloud_ref"] == "pr-branch"
    # the brief names the head the PR had at launch for the session to check (#4623)
    assert "c" * 40 in str(og.sessions) and "git rev-parse HEAD" in str(og.sessions)


def test_the_flags_reach_the_body_of_a_start_placed_on_another_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.far_verifier(tmp_path, monkeypatch, "")
    og.procs.setdefault("mac", {})["/there/repo/.claude/settings.local.json"] = base.PINNED
    og.others = [{"id": "x1", "host_id": "mac", "status": "idle", "updated_at": 1}]
    og.files["/there/repo/.claude/settings.local.json"] = base.PINNED
    og.harnesses = {"claude-cloud": "acp:claude-cloud"}
    no_login(monkeypatch)
    argv = ["start", "claude-cloud", "t", "do X", str(tmp_path / "tmp" / "r.md"), "--top-level"]
    argv += ["--host", "mac", "--workspace", "/there/repo", "--confirm-seconds", "0"]
    argv += ["--remote-url", URL, "--cloud-ref", "main", "--cloud-env", "env_1"]
    assert omnigent_agent.main(argv) == 0
    assert og.clouds[-1] == {
        "remote_url": URL,
        "cloud_ref": "main",
        "cloud_environment_id": "env_1",
    }
