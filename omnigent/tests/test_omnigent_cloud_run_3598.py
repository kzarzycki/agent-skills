"""omnigent_agent.py: claude-cloud-run repo-scoped launch dirs, env isolation, and never sending launch/* as cloud_ref (#3598)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
    omnigent_agent,
    this_repo,
    trusted_folders,
)
from test_omnigent_claude_cloud_run import (
    bridge,
    cloud,
    cloud_run,
    commit,
    git,
    launched_argv,
)

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)


def make_repo(
    base: Path,
    remote_rel: str,
    checkout_name: str,
    *,
    env_pin: str = "",
) -> tuple[Path, Path]:
    remote = base / remote_rel
    remote.parent.mkdir(parents=True, exist_ok=True)
    git("init", "-q", "--bare", "-b", "main", str(remote), cwd=base)
    work = base / checkout_name
    git("clone", "-q", f"file://{remote}", str(work), cwd=base)
    git("config", "user.email", "t@example.com", cwd=work)
    git("config", "user.name", "t", cwd=work)
    git("checkout", "-qb", "main", cwd=work)
    commit(work, f"{checkout_name}.txt")
    git("push", "-q", "-u", "origin", "main", cwd=work)
    if env_pin:  # the checkout's own loop config names its environment (#4037: no pin is read back)
        (work / ".agents").mkdir(parents=True, exist_ok=True)
        (work / ".agents" / "loop.local.yml").write_text(f"cloud:\n  env: {env_pin}\n")
    return remote, work


def setup_helper_config(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CLAUDE_CODE_REMOTE", "LOOP_DENY_LIST"):
        monkeypatch.delenv(name, raising=False)
    (Path.home() / ".agents").mkdir(exist_ok=True)
    (Path.home() / ".agents" / "loop.yml").write_text(
        "agents:\n  helper:\n    model: haiku\n    effort: low\n"
    )


def test_two_repos_in_same_parent_get_distinct_launch_dirs_and_isolated_envs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_helper_config(monkeypatch)
    _, repo_a = make_repo(tmp_path, "remotes/alpha.git", "alpha", env_pin="env_alpha")
    _, repo_b = make_repo(tmp_path, "remotes/beta.git", "beta", env_pin="env_beta")
    monkeypatch.setattr(
        omnigent_agent, "resolve_environment", lambda env, repo: (f"env_{repo or env}", "env")
    )
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    posted: list[dict] = []
    orig_create = og.create

    def capture_create(*args: object, **kwargs: object) -> dict:
        posted.append(dict(kwargs.get("cloud") or {}))
        return orig_create(*args, **kwargs)

    monkeypatch.setattr(og, "create", capture_create)
    launched = launched_argv(monkeypatch)

    assert cloud_run(repo_a, "pytest") == 0
    assert cloud_run(repo_b, "pytest") == 0

    place_a = tmp_path / "claude-cloud-run-alpha-main"
    place_b = tmp_path / "claude-cloud-run-beta-main"
    assert place_a.is_dir() and place_b.is_dir()
    assert place_a != place_b
    assert git("rev-parse", "HEAD", cwd=place_a) == git("rev-parse", "HEAD", cwd=repo_a)
    assert git("rev-parse", "HEAD", cwd=place_b) == git("rev-parse", "HEAD", cwd=repo_b)

    # Each session received its own environment pin and remote_url — zero cross-repo bleed
    run_a = launched[1]
    run_b = launched[3]
    assert run_a[run_a.index("--cloud-env") + 1] == "env_alpha"
    assert run_b[run_b.index("--cloud-env") + 1] == "env_beta"
    assert posted[0]["cloud_environment_id"] == "env_alpha"
    assert posted[1]["cloud_environment_id"] == "env_beta"
    assert posted[0]["remote_url"].endswith("alpha.git")
    assert posted[1]["remote_url"].endswith("beta.git")
    assert posted[0]["cloud_ref"] == "main"
    assert posted[1]["cloud_ref"] == "main"


def test_same_basename_repos_from_two_orgs_disambiguate_launch_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_helper_config(monkeypatch)
    _, repo_a = make_repo(tmp_path, "org-a/app.git", "org-a-app", env_pin="env_org_a")
    remote_b, repo_b = make_repo(tmp_path, "org-b/app.git", "org-b-app", env_pin="env_org_b")
    monkeypatch.setattr(
        omnigent_agent, "resolve_environment", lambda env, repo: ("env_fallback", "env")
    )

    place_a = omnigent_agent.cloud_run_dir(repo_a, "main", "origin", "main")
    place_b = omnigent_agent.cloud_run_dir(repo_b, "main", "origin", "main")
    digest_b = hashlib.sha256(omnigent_agent.repo_id(f"file://{remote_b}").encode()).hexdigest()[:8]

    assert place_a == tmp_path / "claude-cloud-run-app-main"
    assert place_b == tmp_path / f"claude-cloud-run-app-{digest_b}-main"
    assert place_a != place_b
    assert git("rev-parse", "HEAD", cwd=place_a) == git("rev-parse", "HEAD", cwd=repo_a)
    assert git("rev-parse", "HEAD", cwd=place_b) == git("rev-parse", "HEAD", cwd=repo_b)

    # Reusing repo_b hits its own disambiguated launch dir cleanly
    head_b2 = commit(repo_b, "more.txt")
    git("push", "-q", cwd=repo_b)
    assert omnigent_agent.cloud_run_dir(repo_b, "main", "origin", "main") == place_b
    assert git("rev-parse", "HEAD", cwd=place_b) == head_b2


def test_launch_dir_and_repoint_record_upstream_and_never_send_launch_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_helper_config(monkeypatch)
    with (Path.home() / ".agents" / "loop.yml").open(
        "a"
    ) as setup:  # a launch dir has no local config of its own
        setup.write("cloud:\n  env: svc\n")
    remote, repo = make_repo(tmp_path, "remotes/svc.git", "svc")
    git("checkout", "-qb", "feat-x", cwd=repo)
    commit(repo, "feat.txt")
    git("push", "-q", "-u", "origin", "feat-x", cwd=repo)
    git("checkout", "-q", "main", cwd=repo)
    monkeypatch.setattr(omnigent_agent, "resolve_environment", lambda env, repo: ("env_svc", "svc"))

    place = tmp_path / "ld-svc"
    omnigent_agent.launch_dir(f"file://{remote}", "main", None, place, here=repo)
    assert git("symbolic-ref", "--short", "HEAD", cwd=place) == "launch/ld-svc"
    assert git("config", "--get", "branch.launch/ld-svc.remote", cwd=place) == "origin"
    assert git("config", "--get", "branch.launch/ld-svc.merge", cwd=place) == "refs/heads/main"
    # cloud_target resolves the recorded real remote branch, never launch/*
    target = omnigent_agent.cloud_target(place)
    assert target["cloud_ref"] == "main"
    assert not target["cloud_ref"].startswith("launch/")

    # After repoint to another branch, cloud_target reflects the new remote branch
    omnigent_agent.repoint(
        place, "origin", "refs/heads/feat-x", "refs/remotes/origin/feat-x", "feat-x"
    )
    assert git("symbolic-ref", "--short", "HEAD", cwd=place) == "launch/ld-svc"
    assert git("config", "--get", "branch.launch/ld-svc.remote", cwd=place) == "origin"
    assert git("config", "--get", "branch.launch/ld-svc.merge", cwd=place) == "refs/heads/feat-x"
    assert omnigent_agent.cloud_target(place)["cloud_ref"] == "feat-x"

    # Explicit --cloud-ref launch/* is refused
    with pytest.raises(omnigent_agent.Fail, match="local launch-dir branch"):
        omnigent_agent.cloud_target(repo, cloud_ref="launch/ld-svc")

    # run_head invoked from a checked-out launch/* branch resolves the real upstream, never launch/*
    git("checkout", "-qb", "launch/tmp-work", "origin/feat-x", cwd=repo)
    git("config", "branch.launch/tmp-work.remote", "origin", cwd=repo)
    git("config", "branch.launch/tmp-work.merge", "refs/heads/feat-x", cwd=repo)
    _, branch, _, merge, _ = omnigent_agent.run_head(repo, "pytest")
    assert branch == "feat-x" and merge == "feat-x"

    # Also when a launch/* branch has no upstream config, run_head falls back to the remote branch holding HEAD
    git("config", "--unset", "branch.launch/tmp-work.merge", cwd=repo)
    _, branch2, _, merge2, _ = omnigent_agent.run_head(repo, "pytest")
    assert branch2 == "feat-x" and merge2 == "feat-x"

    # When two remote branches share HEAD (e.g. a branch cut from main before its first commit),
    # run_head uses branch.<launch>.merge rather than failing detached_branch ambiguity
    git("checkout", "-qb", "same-tip", "origin/main", cwd=repo)
    git("push", "-q", "-u", "origin", "same-tip", cwd=repo)
    git("checkout", "-qb", "launch/ambig", "origin/same-tip", cwd=repo)
    git("config", "branch.launch/ambig.remote", "origin", cwd=repo)
    git("config", "branch.launch/ambig.merge", "refs/heads/same-tip", cwd=repo)
    _, branch3, _, merge3, _ = omnigent_agent.run_head(repo, "pytest")
    assert branch3 == "same-tip" and merge3 == "same-tip"


def test_cloud_run_route_passes_the_repos_cloud_env_even_on_remote_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_helper_config(monkeypatch)
    _, repo = make_repo(tmp_path, "remotes/proj.git", "proj")
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents" / "loop.yml").write_text(
        "cloud:\n  worker: claude-cloud\n  gate: test\n  env: custom-proj-env\n"
    )
    git("add", ".agents/loop.yml", cwd=repo)
    git("commit", "-qm", "add loop.yml", cwd=repo)
    git("push", "-q", cwd=repo)
    monkeypatch.setattr(
        omnigent_agent,
        "resolve_environment",
        lambda env, r: ("env_custom_proj" if env == "custom-proj-env" else "env_other", env or r),
    )
    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    bridge(og)
    og.ready["h"] = {omnigent_agent.CLOUD_HARNESS: "binary-missing"}
    posted: list[dict] = []
    orig_create = og.create

    def capture_create(*args: object, **kwargs: object) -> dict:
        posted.append(dict(kwargs.get("cloud") or {}))
        return orig_create(*args, **kwargs)

    monkeypatch.setattr(og, "create", capture_create)
    launched = launched_argv(monkeypatch)
    assert cloud_run(repo, "pytest") == 0
    run = launched[1]
    assert run[run.index("--host") + 1] == "b"
    assert run[run.index("--cloud-env") + 1] == "env_custom_proj"
    assert posted[0]["cloud_environment_id"] == "env_custom_proj"
    assert not (tmp_path / "claude-cloud-run-proj-main").exists()


def test_cloud_run_route_forwards_the_setups_cloud_envs_entry_for_the_repo_on_remote_bridge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_helper_config(monkeypatch)
    with (Path.home() / ".agents" / "loop.yml").open("a") as setup:
        setup.write("cloud:\n  env: env_other\n  envs:\n    remotes/wtproj: env_main_pin\n")
    _, repo = make_repo(tmp_path, "remotes/wtproj.git", "wtproj")
    wt = tmp_path / "wtproj-wt"
    git("worktree", "add", "-q", "-b", "wt-branch", str(wt), "main", cwd=repo)
    git("push", "-q", "-u", "origin", "wt-branch", cwd=wt)
    assert not (wt / ".claude" / "settings.local.json").exists()

    og = cloud(monkeypatch, "REPORT\nEXIT: 0")
    bridge(og)
    og.ready["h"] = {omnigent_agent.CLOUD_HARNESS: "binary-missing"}
    posted: list[dict] = []
    orig_create = og.create

    def capture_create(*args: object, **kwargs: object) -> dict:
        posted.append(dict(kwargs.get("cloud") or {}))
        return orig_create(*args, **kwargs)

    monkeypatch.setattr(og, "create", capture_create)
    launched = launched_argv(monkeypatch)
    assert cloud_run(wt, "pytest") == 0
    run = launched[1]
    assert run[run.index("--host") + 1] == "b"
    assert run[run.index("--cloud-env") + 1] == "env_main_pin"
    assert posted[0]["cloud_environment_id"] == "env_main_pin"
