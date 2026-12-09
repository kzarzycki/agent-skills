"""claude_environments.py: an environment with the VM's default hosts also allows the hosts mise needs, so
`mise install` of aqua:, github: and java tools works in a fresh VM (#4013)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills/omnigent-agents/scripts/claude_environments.py"
)
spec = importlib.util.spec_from_file_location("claude_environments_4013", SCRIPT)
assert spec and spec.loader
ce = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ce)

# the spec's five hosts, written out so a host dropped from MISE_HOSTS fails here
MISE = [
    "mise.run",
    "mise.jdx.dev",
    "mise-versions.jdx.dev",
    "mise-java.jdx.dev",
    "tuf-repo-cdn.sigstore.dev",
]


class Api:
    """The environment API, in memory: one environment per name."""

    def __init__(self) -> None:
        self.envs: dict[str, dict] = {}
        self.updates = 0

    def call(self, path: str, body: dict | None, auth: dict, masked=(), method: str = "") -> dict:
        if path.startswith("/v1/environment_providers?"):
            return {
                "environments": [
                    {"environment_id": k, "name": v["name"]} for k, v in self.envs.items()
                ]
            }
        if path == "/v1/environment_providers/cloud/create":
            self.envs["env_new"] = {"name": body["name"], "config": body["config"]}
            return {"environment_id": "env_new"}
        env = path.rsplit("/", 1)[1]
        if body is None:
            return self.envs[env]
        self.updates += 1
        self.envs[env] = {**self.envs[env], "config": body["config"]}
        return {}


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Api:
    fake = Api()
    monkeypatch.setattr(ce, "call", fake.call)
    return fake


def test_an_environment_made_without_a_definition_allows_the_hosts_mise_needs(api: Api) -> None:
    assert ce.apply({}, "proj", "exit 0", "d") == ("created", "env_new")
    network = api.envs["env_new"]["config"]["network_config"]
    assert network["allowed_hosts"] == MISE
    assert network["allow_default_hosts"] is True


def test_an_update_keeps_the_hosts_already_allowed_adds_mises_and_a_second_run_changes_nothing(
    api: Api,
) -> None:
    api.envs["env_old"] = {
        "name": "proj",
        "config": {
            "init_script": "exit 0",
            "network_config": {
                "allowed_hosts": ["chatgpt.com", "mise.run"],
                "allow_default_hosts": True,
            },
        },
    }
    assert ce.apply({}, "proj", "exit 0", "d") == ("updated", "env_old")
    hosts = api.envs["env_old"]["config"]["network_config"]["allowed_hosts"]
    assert hosts == ["chatgpt.com", *MISE]
    assert ce.apply({}, "proj", "exit 0", "d") == ("current", "env_old")
    assert api.updates == 1


def test_access_none_and_a_network_that_names_no_default_hosts_get_none_of_mises_hosts() -> None:
    none = ce.merged(
        ce.base_config("x"), "x", {"network": {"access": "none", "allowed_hosts": ["pypi.org"]}}
    )
    assert none["network_config"]["allowed_hosts"] == ["pypi.org"]
    unknown = ce.merged({"network_config": {"allowed_hosts": ["pypi.org"]}}, "x", {})
    assert unknown["network_config"] == {"allowed_hosts": ["pypi.org"]}
