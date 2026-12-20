"""omnigent_agent.py's `claude-cloud-env` runs the cloud-run package's environments client (#4758)."""

from pathlib import Path

import pytest
import test_claude_cloud as cc_tests
from test_claude_cloud import (
    HOST,
    World,
    make_repo,
    world,  # noqa: F401  (the fixture applies here by name)
)

cc = cc_tests.cc


def test_claude_cloud_env_and_its_old_name_run_the_shared_code_without_secrets(
    tmp_path: Path,
    world: World,  # noqa: F811
) -> None:
    from test_omnigent_cloud_env import omnigent_agent

    root = make_repo(tmp_path)
    ENVS = omnigent_agent.ENVS
    for name in ("claude-cloud-env", "cloud-env"):
        world.envs.clear()
        world.requests.clear()
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(ENVS, "call", world.call)
            mp.setattr(ENVS, "headers", lambda *a, **k: {"Authorization": "Bearer login"})
            assert omnigent_agent.main([name, str(root)]) == 0
        config = world.envs["env_new"]["config"]
        # the definition's variables, and the setup's loop config for the VM (#4037)
        assert config["environment"].keys() == {"REGISTRY_USER", "AGENTS_LOOP_YML"}
        assert config["environment"]["REGISTRY_USER"] == "example"
        assert config["network_config"]["allowed_hosts"] == ["pypi.org", HOST, *ENVS.MISE_HOSTS]
        assert not [p for _, p, _ in world.requests if p.startswith(cc.CREDENTIALS)]
