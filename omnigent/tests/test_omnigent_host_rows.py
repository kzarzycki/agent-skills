"""omnigent_agent.py: the runner's host rows (`host-rows`), `match-hosts` and the environments they offer, which moved
here from the gatekeeper with the code (#4680): what a host offers comes from Omnigent's generic host rows when running
with it, else from the `host:` map of ~/.agents/loop.local.yml (#4040). The assertions are the ones they had there."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals
from test_omnigent_agent import omnigent_agent

ROOT = Path(__file__).resolve().parents[2]
GATEKEEPER = ROOT / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "gatekeeper.py"
AGENT = ROOT / "omnigent" / "skills" / "omnigent-agents" / "scripts" / "omnigent_agent.py"
MACHINE = "~/.agents/loop.local.yml"
ROWS = [
    {"name": "mac-1", "status": "online", "capabilities": ["env:loop-work"], "placement": "auto"},
    {"name": "worker-1", "status": "online", "capabilities": ["os:linux", "env:loop-work"]},
    {"name": "off-1", "status": "offline", "capabilities": ["env:loop-work"]},
    {
        "name": "keep-1",
        "status": "online",
        "capabilities": ["env:loop-work"],
        "placement": "manual",
    },
    {"name": "lead-1", "status": "online", "capabilities": ["orchestration", "env:loop-work"]},
]


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of the test's own, as host `mac-1` on Linux, standalone (no Omnigent), outside a cloud session; the
    runner reads the gatekeeper module the tests stub."""
    found = tmp_path / "home"
    found.mkdir()
    monkeypatch.setenv("HOME", str(found))
    monkeypatch.setenv(approvals.HOST_NAME_VAR, "mac-1")
    for var in (
        omnigent_agent.HOSTS_JSON_VAR,
        omnigent_agent.OMNIGENT_SERVER_VAR,
        approvals.CLOUD_KIND_VAR,
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(approvals, "in_cloud", lambda: False)
    monkeypatch.setattr(approvals, "platform_tag", lambda: "os:linux")
    monkeypatch.setattr(omnigent_agent, "_load_gatekeeper", lambda: approvals)
    return found


def machine(home: Path, text: str) -> Path:
    """~/.agents/loop.local.yml holding `text`."""
    path = home / ".agents" / "loop.local.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, found: list[dict[str, Any]]) -> Path:
    """Omnigent's host rows supplied through LOOP_HOSTS_JSON."""
    path = tmp_path / "hosts.json"
    path.write_text(json.dumps({"hosts": found}))
    monkeypatch.setenv(omnigent_agent.HOSTS_JSON_VAR, str(path))
    return path


def refusal() -> str:
    """The refusal host_rows raises."""
    with pytest.raises(approvals.Refused) as refused:
        omnigent_agent.host_rows()
    return str(refused.value)


# --- with Omnigent: generic host rows ---


def test_omnigent_rows_supply_the_hosts_and_exclude_offline_manual_and_orchestration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows(tmp_path, monkeypatch, ROWS)
    found = omnigent_agent.matching(
        omnigent_agent.fleet(approvals, {}, omnigent_agent.host_rows()), ["env:loop-work"]
    )
    assert [e.name for e in found] == ["mac-1", "worker-1", "claude-cloud"]


def test_only_this_hosts_row_gains_its_platform_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Moved with the matcher from the gatekeeper's `land` test (#4683): this host's row offers its own `os:` tag, another
    host's row only the capabilities it lists."""
    far = {"name": "far-1", "status": "online", "capabilities": ["env:loop-work"]}
    rows(tmp_path, monkeypatch, [ROWS[0], far, ROWS[1]])
    found = omnigent_agent.matching(
        omnigent_agent.fleet(approvals, {}, omnigent_agent.host_rows()), ["os:linux"]
    )
    assert [e.name for e in found] == ["mac-1", "worker-1", "claude-cloud"]


def test_host_rows_that_cannot_be_read_fail_closed_naming_where(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Was read through land's refusal (`refusal("os:linux")`), which no longer reads host rows (#4680)."""
    path = tmp_path / "hosts.json"
    monkeypatch.setenv(omnigent_agent.HOSTS_JSON_VAR, str(path))
    assert f"{omnigent_agent.HOSTS_JSON_VAR}={path}: the host rows can't be read" in refusal()
    path.write_text(json.dumps({"hosts": [{"name": "a", "capabilities": ["Bad"]}]}))
    assert "'Bad' is no capability" in refusal()
    path.write_text(json.dumps({"hosts": [{"name": "a", "placement": "never"}]}))
    assert "placement is 'never'" in refusal()


@pytest.fixture
def agent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Omnigent's GET /v1/hosts as `host_records` reads it: $HOSTS, or a failure under $HOSTS_DOWN; each server the
    client was made for is recorded ("" for the config's own default). Was a stand-in omnigent_agent.py the gatekeeper
    ran as `hosts --json`; host_rows now asks in this process (#4680)."""
    servers: list[str] = []

    class Client:
        def __init__(self, server: str = "") -> None:
            servers.append(server)

    def records(_og: Any) -> list[dict[str, Any]]:
        if os.environ.get("HOSTS_DOWN"):
            raise omnigent_agent.Fail("omnigent: the server can't be reached")
        return [omnigent_agent.host_record(r) for r in json.loads(os.environ["HOSTS"])]

    monkeypatch.setattr(omnigent_agent, "Omnigent", Client)
    monkeypatch.setattr(omnigent_agent, "host_records", records)
    monkeypatch.setenv("HOSTS", json.dumps(ROWS))
    monkeypatch.delenv("HOSTS_DOWN", raising=False)
    return servers


def test_running_with_omnigent_asks_omnigent_agent_hosts(
    agent: list[str], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert omnigent_agent.host_rows() is None  # standalone: nothing names a server
    monkeypatch.setenv(omnigent_agent.OMNIGENT_SERVER_VAR, "http://127.0.0.1:1")
    assert [row["name"] for row in omnigent_agent.host_rows() or []] == [r["name"] for r in ROWS]
    assert agent[-1] == "http://127.0.0.1:1"  # the server goes on as the client's
    monkeypatch.delenv(omnigent_agent.OMNIGENT_SERVER_VAR)
    (home / ".omnigent").mkdir()
    (home / ".omnigent" / "config.yaml").write_text("server: http://127.0.0.1:1\n")
    assert omnigent_agent.host_rows() is not None
    assert agent[-1] == ""  # config.yaml alone: the client's own default
    monkeypatch.setenv("HOSTS_DOWN", "1")
    assert refusal() == "Omnigent /v1/hosts can't be read: omnigent: the server can't be reached"


# --- match-hosts, through the real CLI ---


def match_hosts(home: Path, *argv: str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    ran = subprocess.run(
        [sys.executable, str(AGENT), "match-hosts", "--repo", "owner/repo", *argv],
        capture_output=True,
        text=True,
        cwd=home,
        env={
            **{
                k: v
                for k, v in os.environ.items()
                if k not in (omnigent_agent.HOSTS_JSON_VAR, omnigent_agent.OMNIGENT_SERVER_VAR)
            },
            "HOME": str(home),
            approvals.HOST_NAME_VAR: "mac-1",
            **(env or {}),
        },
        timeout=60,
        check=False,
    )
    return ran.returncode, ran.stdout, ran.stderr


def test_match_hosts_cli_with_omnigent_rows(home: Path, tmp_path: Path) -> None:
    path = tmp_path / "hosts.json"
    path.write_text(json.dumps({"hosts": ROWS}))
    code, out, _ = match_hosts(
        home, "--json", "--needs", "env:loop-work", env={omnigent_agent.HOSTS_JSON_VAR: str(path)}
    )
    assert code == 0
    found = json.loads(out)
    assert (found["repo"], found["needs"]) == ("owner/repo", ["env:loop-work"])
    assert [(m["name"], m["kind"]) for m in found["matches"]] == [
        ("mac-1", "host"),
        ("worker-1", "host"),
        ("claude-cloud", "cloud"),
    ]
    code, out, err = match_hosts(
        home, "--needs", "orchestration", env={omnigent_agent.HOSTS_JSON_VAR: str(path)}
    )
    assert (code, out) == (1, "")  # an orchestration host is never matched unasked
    assert err.strip() == "match-hosts: no environment offers orchestration for owner/repo"


def test_match_hosts_cli_standalone_reads_the_host_file(home: Path) -> None:
    machine(home, "host:\n  capabilities: [tool:xcode]\n")
    code, out, _ = match_hosts(home, "--needs", "tool:xcode")
    assert (code, out.split()) == (0, ["mac-1"])
    machine(home, "host:\n  capabilities: [tool:xcode]\n  placement: manual\n")
    assert match_hosts(home, "--needs", "tool:xcode")[0] == 1
    path = machine(home, "host:\n  capabilities: [Bad]\n")
    code, out, err = match_hosts(home, "--needs", "tool:xcode")
    assert (code, out) == (1, "") and str(path) in err


# --- fix pass 1: host rows are read strictly, and admission takes this host's Omnigent max_load ---


@pytest.mark.parametrize(
    ("field", "value", "said"),
    [
        ("capabilities", 123, "capabilities are no list"),
        ("capabilities", True, "capabilities are no list"),
        ("capabilities", {"os:linux": True}, "capabilities are no list"),
        ("capabilities", "os:linux", "capabilities are no list"),
        ("placement", False, "placement is False"),
        ("placement", "", "placement is ''"),
        ("placement", "Manual", "placement is 'Manual'"),
        ("placement", 0, "placement is 0"),
        ("max_load", 0, "max_load is 0"),
        ("max_load", "8", "max_load is '8'"),
    ],
)
def test_a_host_row_off_its_form_is_refused_never_read_as_a_default(
    home: Path, tmp_path: Path, field: str, value: Any, said: str
) -> None:
    path = tmp_path / "hosts.json"
    path.write_text(json.dumps({"hosts": [{"name": "mac-1", "status": "online", field: value}]}))
    code, out, err = match_hosts(
        home, "--needs", "env:loop-work", env={omnigent_agent.HOSTS_JSON_VAR: str(path)}
    )
    assert (code, out) == (1, "")
    assert said in err and "host mac-1" in err and "Traceback" not in err


def test_a_host_row_without_placement_capabilities_or_max_load_reads_as_an_older_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows(tmp_path, monkeypatch, [{"name": "mac-1", "status": "online"}])
    assert omnigent_agent.host_rows() == [
        {
            "name": "mac-1",
            "status": "online",
            "capabilities": [],
            "placement": "auto",
            "max_load": None,
        }
    ]


def test_no_legacy_host_file_in_the_runner() -> None:
    """No `key = value` host file, `placement.hosts` or `gate_exclude_hosts` code is left in omnigent_agent.py (#4040);
    the gatekeeper's own test checks gatekeeper.py, which names no runner's file (#4683)."""
    gone = (
        "host_config_strict",
        "placement.hosts",
        "placement_hosts",
        "gate_exclude_hosts",
        "engineering-loop/host",
    )
    text = AGENT.read_text()
    assert [word for word in gone if word in text] == []
