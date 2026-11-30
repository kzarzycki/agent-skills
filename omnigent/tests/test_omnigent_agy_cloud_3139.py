"""omnigent_agent.py: recognize agy-cloud (acp:agy-cloud) as a cloud agent (#3139)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, no_model, no_sleep, omnigent_agent  # noqa: F401


def _init_git_repo(root: Path, *, pin_env: bool = False) -> None:
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if pin_env:
        claude_dir = root / ".claude"
        claude_dir.mkdir(parents=True, exist_ok=True)
        (claude_dir / "settings.local.json").write_text(
            json.dumps({"remote": {"defaultEnvironmentId": "env_claude_123"}})
        )


def test_agy_cloud_classified_as_cloud_session() -> None:
    og = FakeOmnigent()
    og.harnesses = {
        "agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS,
        "claude-cloud": omnigent_agent.CLOUD_HARNESS,
        "antigravity-native-ui": omnigent_agent.AGY_HARNESS,
        "other": "acp:other",
    }
    assert omnigent_agent.AGY_CLOUD_HARNESS in omnigent_agent.CLOUD_HARNESSES
    assert omnigent_agent.cloud_session(og, {"agent_name": "agy-cloud"}) is True
    assert omnigent_agent.cloud_session(og, {"agent_name": "claude-cloud"}) is True
    assert omnigent_agent.cloud_session(og, {"agent_name": "antigravity-native-ui"}) is False
    assert omnigent_agent.cloud_session(og, {"agent_name": "other"}) is False


@pytest.mark.parametrize("pin_env", [True, False])
def test_start_agy_cloud_works_from_pinned_and_plain_checkouts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pin_env: bool,
) -> None:
    repo = tmp_path / "repo-cloud"
    repo.mkdir()
    _init_git_repo(repo, pin_env=pin_env)
    (repo / "brief.md").write_text("do the task\n")
    (repo / "tmp" / "loop").mkdir(parents=True)

    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))

    def forbid(*_a: object, **_k: object) -> None:
        raise AssertionError("Claude-specific launch-dir check should not run for agy-cloud")

    monkeypatch.setattr(omnigent_agent, "pin_environment", forbid)
    monkeypatch.setattr(omnigent_agent, "refuse_alternates", forbid)
    monkeypatch.setattr(omnigent_agent, "refuse_untrusted_launch_dir", forbid)
    monkeypatch.chdir(repo)

    rc = omnigent_agent.main(
        [
            "start",
            "agy-cloud",
            "agy-cloud-test",
            "brief.md",
            "tmp/loop/report.md",
            "--top-level",
        ]
    )
    assert rc == 0
    assert og.created


def test_start_agy_cloud_uses_cloud_capacity_and_permission_mode(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    og.users = lambda *_a, **_k: [{"id": "other", "title": "busy"}]  # type: ignore[method-assign]
    seen_cpu: list[bool] = []
    monkeypatch.setattr(
        omnigent_agent,
        "host_capacity",
        lambda _og, _t, _n, cpu=True: (seen_cpu.append(cpu) or True, "ok"),
    )
    monkeypatch.setenv("OMNIGENT_PERMISSION_MODE", "auto")

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "worker-title",
        "do X",
        tmp_path / "r.md",
        role_file("worker.md"),
        0,
    )
    assert sid == "s0"
    assert seen_cpu == [False]
    assert og.modes["s0"] is None
    assert "OMNIGENT_PERMISSION_MODE=auto is not applied to a acp:agy-cloud start" in (
        capsys.readouterr().err
    )


def test_agy_cloud_host_placement_and_unfit_check_skip_claude_workspace_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {
            "host_id": "here",
            "name": "local",
            "status": "online",
            "memory_available_mb": 4000,
            "configured_harnesses": {omnigent_agent.CLOUD_HARNESS: True},
        },
        {
            "host_id": "far",
            "name": "remote-agy",
            "status": "online",
            "memory_available_mb": 8000,
            "configured_harnesses": {omnigent_agent.AGY_CLOUD_HARNESS: True},
        },
    ]

    class Hosts(FakeOmnigent):
        host_id = "here"

        def call(self, method: str, path: str, body: dict | None = None) -> dict:
            if path == "/v1/hosts":
                return {"hosts": rows}
            return super().call(method, path, body)

    og = Hosts()
    monkeypatch.setattr(
        omnigent_agent,
        "check_far_workspace",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("should not check Claude files")),
    )

    assert omnigent_agent.pick_cloud_host(
        og, Path("/work/repo"), omnigent_agent.AGY_CLOUD_HARNESS
    ) == ("far", Path("/work/repo"))

    # Far host with acp:agy-cloud passes without Claude settings/trust check
    omnigent_agent.refuse_unfit_cloud_host(
        og, "far", Path("/work/repo"), omnigent_agent.AGY_CLOUD_HARNESS
    )

    # Host lacking acp:agy-cloud is refused
    with pytest.raises(omnigent_agent.Fail, match="configures no acp:agy-cloud"):
        omnigent_agent.refuse_unfit_cloud_host(
            og, "here", Path("/work/repo"), omnigent_agent.AGY_CLOUD_HARNESS
        )
