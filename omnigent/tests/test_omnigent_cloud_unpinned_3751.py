"""omnigent_agent.py: a claude-cloud start from a checkout whose config names no environment (the loop config's
``cloud.envs.<owner/repo>`` or ``cloud.env``, or ``--cloud-env``) refuses before any
session exists, and no environment lookup falls back to the account's ``Default`` (#3751). The claude CLI's pin in
SETTINGS is written, never read back as config (#4037)."""

from __future__ import annotations

from pathlib import Path

import pytest
import test_omnigent_agent as base
import test_omnigent_cloud_direct_3432 as direct
from test_omnigent_agent import no_model, no_sleep  # noqa: F401  (the fixtures apply here by name)

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

omnigent_agent = base.omnigent_agent
ENVS = omnigent_agent.ENVS
URL = direct.URL
SETTINGS = Path(".claude/settings.local.json")


def start_from(
    root: Path, monkeypatch: pytest.MonkeyPatch, *flags: str
) -> tuple[int, base.Posting]:
    og = direct.posting()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))
    (root / "tmp" / "loop").mkdir(parents=True, exist_ok=True)
    (root / "brief.md").write_text("do the task\n")
    monkeypatch.chdir(root)
    argv = ["start", "claude-cloud", "t", "brief.md", "tmp/loop/report.md", "--top-level", *flags]
    return omnigent_agent.main(argv), og


def test_a_start_from_an_unpinned_checkout_refuses_before_any_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    direct.no_login(monkeypatch)  # no guess on the login either: it is never asked
    root = direct.checkout(tmp_path)
    code, og = start_from(root, monkeypatch)
    assert code != 0
    assert og.bodies == []  # no session was made
    assert not (root / SETTINGS).exists()  # and no pin was guessed and written
    err = capsys.readouterr().err
    assert "names no cloud environment" in err
    for fix in ("cloud.env", "cloud.envs.<owner/repo>", "loop.yml", "--cloud-env"):
        assert fix in err, fix
    assert "Default" not in err


def test_a_pr_start_from_an_unpinned_checkout_refuses_before_moving_its_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    direct.no_login(monkeypatch)
    root = direct.checkout(tmp_path)
    moved: list[int] = []
    monkeypatch.setattr(omnigent_agent, "move_head", lambda _w, pr, _r="": moved.append(pr))
    monkeypatch.setattr(omnigent_agent, "pr_repo", lambda *_a, **_k: "acme/widget")
    code, og = start_from(root, monkeypatch, "--pr", "7")
    assert (code, og.bodies, moved) == (1, [], [])


def test_the_cloud_env_flag_still_starts_an_unpinned_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    direct.no_login(monkeypatch)
    root = direct.checkout(tmp_path)
    code, og = start_from(root, monkeypatch, "--cloud-env", "env_flag")
    assert code == 0
    assert og.bodies[0]["cloud_environment_id"] == "env_flag"
    assert not (root / SETTINGS).exists()


def test_a_repo_loop_yml_naming_an_environment_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        omnigent_agent,
        "cloud_environments",
        lambda: [{"environment_id": "env_dev", "name": "widget-dev"}],
    )
    root = direct.checkout(tmp_path)
    (root / ".agents").mkdir(parents=True)
    (root / ".agents/loop.yml").write_text(
        "cloud:\n  worker: claude-cloud\n  gate: check\n  env: widget-dev\n"
    )
    code, og = start_from(root, monkeypatch)
    assert code == 0
    assert og.bodies[0]["cloud_environment_id"] == "env_dev"


def test_a_stale_pin_is_never_read_back_and_the_setups_cloud_env_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    direct.no_login(monkeypatch)
    main = direct.checkout(tmp_path)
    (main / ".claude").mkdir()
    (main / SETTINGS).write_text('{"remote": {"defaultEnvironmentId": "env_stale"}}')
    tree = tmp_path / "tree"
    direct.git("worktree", "add", "-q", "-b", "side", str(tree), cwd=main)
    for where in (main, tree):
        with pytest.raises(omnigent_agent.Fail, match="names no cloud environment"):
            omnigent_agent.refuse_unpinned(where)
    (Path.home() / ".agents").mkdir(exist_ok=True)
    (Path.home() / ".agents" / "loop.yml").write_text("cloud:\n  env: env_setup\n")
    assert omnigent_agent.cloud_target(tree)["cloud_environment_id"] == "env_setup"
    assert not (tree / SETTINGS).exists()


def test_a_folder_that_is_no_checkout_is_not_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outside a checkout there is no repository to pin an environment for: the start goes on as before."""
    direct.no_login(monkeypatch)
    plain = tmp_path / "plain"
    plain.mkdir()
    omnigent_agent.refuse_unpinned(plain)
    assert omnigent_agent.cloud_target(plain) == {}
    code, og = start_from(plain, monkeypatch)
    assert code == 0
    assert "cloud_environment_id" not in og.bodies[0]


def test_a_subfolder_of_a_checkout_takes_the_environment_its_config_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The config is read at the checkout's root, as ``start``'s default workspace is the current directory."""
    direct.no_login(monkeypatch)
    root = direct.checkout(tmp_path, env="env_root")
    sub = root / "pkg" / "sub"
    sub.mkdir(parents=True)
    omnigent_agent.refuse_unpinned(sub)
    assert omnigent_agent.cloud_target(sub)["cloud_environment_id"] == "env_root"
    code, og = start_from(sub, monkeypatch)
    assert code == 0
    assert og.bodies[0]["cloud_environment_id"] == "env_root"


def test_a_subfolder_of_a_worktree_with_its_own_local_config_takes_that_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    direct.no_login(monkeypatch)
    main = direct.checkout(tmp_path)
    tree = tmp_path / "tree"
    direct.git("worktree", "add", "-q", "-b", "side", str(tree), cwd=main)
    (Path.home() / ".agents").mkdir(exist_ok=True)
    (Path.home() / ".agents" / "loop.yml").write_text("cloud:\n  env: env_setup\n")
    (tree / ".agents").mkdir()
    (tree / ".agents" / "loop.local.yml").write_text(
        "cloud:\n  env: env_tree\n"
    )  # the checkout's own wins
    (tree / "src").mkdir()
    omnigent_agent.refuse_unpinned(tree / "src")
    assert omnigent_agent.cloud_target(tree / "src")["cloud_environment_id"] == "env_tree"


def test_an_environment_lookup_never_falls_back_to_default() -> None:
    default = [{"environment_id": "env_default", "name": "Default"}]
    with pytest.raises(ENVS.Refused) as no:
        ENVS.pick(default, "", "widget")
    assert "Default" not in str(no.value)
    # the environment named after the repository still resolves
    named = [*default, {"environment_id": "env_widget", "name": "widget"}]
    assert ENVS.pick(named, "", "widget")["environment_id"] == "env_widget"
