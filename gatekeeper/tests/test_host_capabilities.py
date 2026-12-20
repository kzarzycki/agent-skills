"""gatekeeper.py: what the environment `land` runs in offers comes from its own sources only: in a cloud session the
cloud route's defaults, else the platform's `os:` tag and the `host:` map of ~/.agents/loop.local.yml; `land.needs`
fails closed where it lacks a need (#4040). The gatekeeper reads no host list (#4683): picking another host that
matches is the agent runner's job, and its tests are the runner's."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals

ROOT = Path(__file__).resolve().parents[2]
GATEKEEPER = ROOT / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "gatekeeper.py"
MACHINE = "~/.agents/loop.local.yml"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of the test's own, as host `mac-1` on Linux, outside a cloud session."""
    found = tmp_path / "home"
    found.mkdir()
    monkeypatch.setenv("HOME", str(found))
    monkeypatch.setenv(approvals.HOST_NAME_VAR, "mac-1")
    monkeypatch.delenv(approvals.CLOUD_KIND_VAR, raising=False)
    monkeypatch.setattr(approvals, "in_cloud", lambda: False)
    monkeypatch.setattr(approvals, "platform_tag", lambda: "os:linux")
    return found


def machine(home: Path, text: str) -> Path:
    """~/.agents/loop.local.yml holding `text`."""
    path = home / ".agents" / "loop.local.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def policy(needs: str | None = None, extra: str = "") -> str:
    land = f"land:\n  needs: [{needs}]\n" if needs is not None else ""
    return f"{land}{extra}plan:\n  always: false\n"


def lands(needs: str) -> None:
    with approvals.placed(policy(needs)):
        pass


def refusal(needs: str) -> str:
    with pytest.raises(approvals.Refused) as refused:
        lands(needs)
    return str(refused.value)


# --- standalone: ~/.agents/loop.local.yml's host: ---


def test_standalone_host_capabilities_satisfy_land_needs(home: Path) -> None:
    machine(home, "agents: {}\nhost:\n  capabilities: [env:loop-work, tool:xcode]\n")
    lands("env:loop-work, tool:xcode")
    lands("os:linux, net:forge-direct")  # the platform's tag and the host default stay


def test_standalone_host_lacking_a_capability_fails_closed_naming_it_the_host_and_the_file(
    home: Path,
) -> None:
    machine(home, "host:\n  capabilities: [tool:xcode]\n")
    assert refusal("env:loop-work") == (
        f"land needs env:loop-work: host mac-1 lacks env:loop-work ({MACHINE} host.capabilities)"
        f": list it in host.capabilities of {MACHINE} ({approvals.HOST_FIX_SECTION})"
    )
    # picking another host is the runner's
    assert "matching environments" not in refusal("device:phone")


def test_a_host_with_no_file_fails_closed_naming_the_file(home: Path) -> None:
    assert refusal("env:loop-work") == (
        "land needs env:loop-work: host mac-1 lacks env:loop-work"
        f" (runtime defaults; no host.capabilities in {MACHINE})"
        f": list it in host.capabilities of {MACHINE} ({approvals.HOST_FIX_SECTION})"
    )
    lands("net:forge-direct")  # a host offers it by default


def test_the_host_name_is_loop_host_name_else_host_name_else_the_hostname(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine(home, "host:\n  name: build-7\n")
    assert "host mac-1 lacks" in refusal("tool:xcode")
    monkeypatch.delenv(approvals.HOST_NAME_VAR)
    assert "host build-7 lacks" in refusal("tool:xcode")
    machine(home, "host: {}\n")
    monkeypatch.setattr(approvals.socket, "gethostname", lambda: "box.example.org")
    assert "host box lacks" in refusal("tool:xcode")


def test_no_needs_reads_no_host_file(home: Path) -> None:
    machine(home, "host: [broken]\n")
    with approvals.placed(policy()):
        pass


@pytest.mark.parametrize("tag", ["orchestration", "gpu", "a.b_c-d", "os:macos", "tool:Xcode_15.2"])
def test_plain_and_namespaced_capabilities_are_accepted(tag: str) -> None:
    assert approvals.parse_tags([tag], "here") == [tag]
    assert approvals.settings(policy(tag))["land"]["needs"] == [tag]


@pytest.mark.parametrize(
    "tag", ["Env:loop-work", ":x", "env:", "env:a b", "1env:x", "env:a/b", "a:b:c", "-a", ""]
)
def test_a_malformed_capability_is_refused_naming_both_forms(tag: str) -> None:
    with pytest.raises(approvals.Refused) as refused:
        approvals.settings(policy(f"'{tag}'"))
    said = str(refused.value)
    assert repr(tag) in said and "`<namespace>:<name>`" in said and "plain name" in said


def test_a_plain_orchestration_capability_in_the_host_file_is_read(home: Path) -> None:
    machine(home, "host:\n  capabilities: [orchestration, env:loop-work]\n")
    lands("orchestration")
    assert approvals.machine_host()["capabilities"] == ["orchestration", "env:loop-work"]


# --- an invalid ~/.agents/loop.local.yml ---


@pytest.mark.parametrize(
    "text",
    [
        "host: [a]\n",
        "host:\n  capabilities: os:linux\n",
        "host:\n  capabilities: [Bad]\n",
        "host:\n  capabilities: [3]\n",
        "host:\n  placement: sometimes\n",
        "host:\n  max_load: 0\n",
        "host:\n  max_load: -1\n",
        "host:\n  max_load: true\n",
        "host:\n  max_load: '4'\n",
        "host:\n  min_available_mb: 0\n",
        "host:\n  max_swap_used_mb: -1\n",
        "host:\n  load_wait_seconds: -0.5\n",
        "host:\n  heavy_wrapper: ''\n",
        "host:\n  name: ''\n",
        "host:\n  name: 7\n",
        "host:\n  max_load_1m: 4\n",
        "host:\n  offers: [env:loop-work]\n",
        "host: {a: 1\n",
        "- a list\n",
        "host:\n  name: a\n  name: b\n",
    ],
)
def test_an_invalid_host_file_is_refused_naming_the_file(home: Path, text: str) -> None:
    path = machine(home, text)
    with pytest.raises(approvals.Refused) as refused:
        approvals.machine_host()
    assert str(path) in str(refused.value)
    assert str(path) in refusal("env:loop-work")  # a land that needs something fails closed on it


def test_an_unreadable_host_file_is_refused_naming_the_file(home: Path) -> None:
    path = home / ".agents" / "loop.local.yml"
    path.mkdir(parents=True)
    with pytest.raises(approvals.Refused, match="can't be read") as refused:
        approvals.machine_host()
    assert str(path) in str(refused.value)


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("", {}),
        ("agents: {}\n", {}),
        ("host:\n", {}),
        ("host:\n  max_load:\n  placement: manual\n", {"placement": "manual"}),
    ],
)
def test_an_absent_host_map_reads_empty_and_a_key_with_no_value_sets_nothing(
    home: Path, text: str, found: dict[str, Any]
) -> None:
    machine(home, text)
    assert approvals.machine_host() == found


# --- no host list: only the environment land runs in ---


def test_a_runners_host_list_supplies_no_capability(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A host list a runner would read (LOOP_HOSTS_JSON) listing this host with the need does not satisfy it: the
    gatekeeper reads this host's file only, and runs no other skill's script to ask (#4683)."""
    machine(home, "host:\n  capabilities: [tool:xcode]\n")
    path = tmp_path / "hosts.json"
    row = {"name": "mac-1", "status": "online", "capabilities": ["env:loop-work"]}
    path.write_text(json.dumps({"hosts": [row]}))
    monkeypatch.setenv("LOOP_HOSTS_JSON", str(path))

    def no_command(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("land.needs ran a command")

    monkeypatch.setattr(approvals.subprocess, "run", no_command)
    assert refusal("env:loop-work") == (
        f"land needs env:loop-work: host mac-1 lacks env:loop-work ({MACHINE} host.capabilities)"
        f": list it in host.capabilities of {MACHINE} ({approvals.HOST_FIX_SECTION})"
    )
    lands("tool:xcode")
    assert not hasattr(approvals, "host_rows")


# --- the claude-cloud route ---


def test_a_cloud_session_is_the_claude_cloud_route(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine(
        home, "host:\n  capabilities: [net:forge-direct]\n"
    )  # a host's file says nothing of the route
    monkeypatch.setattr(approvals, "in_cloud", lambda: True)
    lands("env:loop-work, os:linux")
    assert refusal("net:forge-direct") == (
        "land needs net:forge-direct: cloud route claude-cloud lacks net:forge-direct"
        " (runtime defaults; a cloud route offers os:linux, env:loop-work)"
    )
    monkeypatch.setenv(approvals.CLOUD_KIND_VAR, "other")
    assert "cloud route other lacks" in refusal("net:forge-direct")


# --- the repo no longer names hosts ---


def test_gate_exclude_hosts_is_refused_with_its_migration(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(approvals.Refused) as refused:
        approvals.settings(policy(None, "loop:\n  gate_exclude_hosts: [node-keep]\n"))
    said = str(refused.value)
    assert "`loop.gate_exclude_hosts` is gone (#4040)" in said
    assert "placement: manual" in said and "orchestration" in said and "loop.local.yml" in said
    assert "gate_exclude_hosts" not in approvals.SCHEMA["loop"]


def test_no_legacy_host_file() -> None:
    """No `key = value` host file, `placement.hosts` or `gate_exclude_hosts` code is left, and the design rules say
    where host metadata lives (#4040). gatekeeper.py names `gate_exclude_hosts` only in the refusal that migrates it."""
    gone = (
        "host_config_strict",
        "placement.hosts",
        "placement_hosts",
        "gate_exclude_hosts",
        "engineering-loop/host",
    )
    # MOVED_TO_HOSTS's refusal
    text = re.sub(r'\n    "gate_exclude_hosts": .*', "", GATEKEEPER.read_text())
    assert [word for word in gone if word in text] == []
    rules = (ROOT / "AGENTS.md").read_text()
    for phrase in ("loop.local.yml", ".gatekeeper.yml", "placement: manual"):
        assert phrase in rules, phrase
    assert "fail closed" in rules.lower()
    layers = (ROOT / "docs" / "layers.md").read_text()
    assert "loop.local.yml" in layers
    assert [
        w for w in ("gate_exclude_hosts", "placement.hosts", "hosts.table") if w in layers
    ] == []
