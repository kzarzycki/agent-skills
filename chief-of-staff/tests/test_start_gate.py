from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
SCRIPT = SCRIPTS / "start_gate.py"

# Omnigent's host registry as `omnigent_agent.py hosts --json` prints it (synthetic hosts).
ROWS = [
    {"name": "worker-1", "host_id": "id-w1", "status": "online", "capabilities": ["os:linux"]},
    {"name": "apple-host", "host_id": "id-ap", "status": "online", "capabilities": ["os:macos"]},
    {
        "name": "orch",
        "host_id": "id-or",
        "status": "online",
        "capabilities": ["os:linux", "orchestration"],
        "placement": "auto",
        "max_load": 4,
    },
    {"name": "h2", "host_id": "id-h2", "status": "online", "placement": "manual"},
]


def gate(home: Path, *args: str, rows: list | None = ROWS) -> subprocess.CompletedProcess:
    extra: list[str] = []
    if rows is not None:
        registry = home / "hosts.json"
        registry.write_text(json.dumps({"hosts": rows}))
        extra = ["--hosts-json", str(registry)]
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "--home", str(home), "check", *extra, *args],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin"},
    )


@pytest.fixture
def home(tmp_path):
    def write(text: str = "") -> Path:
        (tmp_path / "cos.yml").write_text(text)
        return tmp_path

    return write


def test_no_registry_allows_any_host(tmp_path):
    r = gate(tmp_path, "--repo", "a/b", "--host", "h2", "--role", "verifier", rows=None)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_host_the_registry_does_not_list_gets_no_host_rule(home):
    r = gate(home(), "--repo", "a/b", "--host", "elsewhere", "--role", "verifier")
    assert r.returncode == 0, r.stdout + r.stderr


def test_manual_placement_host_refused_unless_owner_requested(home):
    h = home()
    r = gate(h, "--repo", "a/b", "--host", "h2")
    assert r.returncode == 1 and "placement: manual" in r.stdout and "owner asked for" in r.stdout
    assert gate(h, "--repo", "a/b", "--host", "h2", "--owner-requested").returncode == 0
    assert gate(h, "--repo", "a/b", "--host", "worker-1").returncode == 0
    # matched by host id too, with or without the host_ prefix
    assert gate(h, "--repo", "a/b", "--host", "id-h2").returncode == 1
    assert gate(h, "--repo", "a/b", "--host", "host_id-h2").returncode == 1


def test_managed_repo_needs_its_managers_registry(home):
    h = home("managers:\n  - scope: [a/b]\n    registry: pm.registry\n    board: pm.md\n")
    r = gate(h, "--repo", "a/b", "--host", "worker-1")
    assert r.returncode == 1 and "pm.registry" in r.stdout
    assert gate(h, "--repo", "a/b", "--host", "worker-1", "--registry", "other").returncode == 1
    assert (
        gate(h, "--repo", "a/b", "--host", "worker-1", "--registry", "pm.registry").returncode == 0
    )
    assert gate(h, "--repo", "x/y", "--host", "worker-1").returncode == 0
    # a manager start is not held to the registry
    assert gate(h, "--repo", "a/b", "--host", "worker-1", "--role", "pm").returncode == 0


def test_reasons_add_up(home):
    h = home("managers:\n  - scope: [a/b]\n    registry: r\n    board: b\n")
    r = gate(
        h,
        "--repo",
        "a/b",
        "--host",
        "h2",
        "--role",
        "verifier",
        rows=[{**ROWS[3], "capabilities": ["orchestration"]}],
    )
    assert r.stdout.count("REFUSED") == 3, r.stdout


def test_bad_values_file_exits_2(home):
    r = gate(home("hosts:\n  table: {}\n"), "--repo", "a/b", "--host", "worker-1")
    assert r.returncode == 2 and "hosts.table: removed" in r.stderr and "/v1/hosts" in r.stderr


def test_unreadable_host_registry_exits_2(home):
    h = home()
    (h / "bad.json").write_text("not json")
    r = subprocess.run(
        [
            sys.executable,
            "-B",
            str(SCRIPT),
            "--home",
            str(h),
            "check",
            "--hosts-json",
            str(h / "bad.json"),
            "--repo",
            "a/b",
            "--host",
            "worker-1",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert r.returncode == 2 and "not JSON" in r.stderr


def test_orchestration_host_allows_only_manager_agy_starts(home):
    h = home("managers:\n  - scope: [a/b]\n    registry: pm.registry\n    board: pm.md\n")
    agy = ("--agent", "antigravity-native-ui")
    # agy on a worker host is allowed
    assert (
        gate(h, "--repo", "a/b", "--host", "worker-1", "--registry", "pm.registry", *agy).returncode
        == 0
    )
    # a non-manager agy start on the orchestration host is refused
    for role, agent in (("lead", "antigravity-native-ui"), ("worker", "agy"), (None, "agy")):
        r = gate(
            h,
            "--repo",
            "a/b",
            "--host",
            "orch",
            "--registry",
            "pm.registry",
            *(["--role", role] if role else []),
            "--agent",
            agent,
        )
        assert r.returncode == 1 and "only a manager role may start an agy session" in r.stdout, (
            role
        )
        assert "orchestration capability" in r.stdout
    # a manager agy start there is allowed (manager, pm, cos, and role file paths)
    for role in ("manager", "pm", "cos", "roles/pm.md"):
        r = gate(h, "--repo", "a/b", "--host", "orch", "--role", role, *agy)
        assert r.returncode == 0, f"{role}: {r.stdout}{r.stderr}"
    # a non-agy lead there is allowed
    assert (
        gate(
            h, "--repo", "a/b", "--host", "orch", "--registry", "pm.registry", "--role", "lead"
        ).returncode
        == 0
    )


def test_orchestration_host_refuses_verifiers(home):
    h = home()
    for role in ("verifier", "verifier.md", "roles/verifier.md"):
        for extra in ((), ("--agent", "antigravity-native-ui")):
            r = gate(h, "--repo", "a/b", "--host", "orch", "--role", role, *extra)
            assert r.returncode == 1 and "verifiers never start there" in r.stdout, role
    r = gate(h, "--repo", "a/b", "--host", "worker-1", "--role", "verifier", "--agent", "agy")
    assert r.returncode == 0, r.stdout + r.stderr


def test_refusals_take_injected_rows():
    sys.path.insert(0, str(SCRIPTS))
    import cos_values
    import omnigent_hosts
    import start_gate

    values = cos_values.load(home="/nonexistent-home")
    rows = omnigent_hosts.parse(json.dumps({"hosts": ROWS}), "test")
    assert start_gate.refusals(values, "a/b", "orch", role="verifier", hosts=rows)
    assert start_gate.refusals(values, "a/b", "orch", role="verifier", hosts=None) == []
    assert start_gate.refusals(values, "a/b", "h2", owner_requested=True, hosts=rows) == []
    # a row with no capabilities or placement reads as [] and auto
    bare = omnigent_hosts.parse('{"hosts": [{"name": "plain", "host_id": "p"}]}', "test")
    assert bare[0]["capabilities"] == [] and bare[0]["placement"] == "auto"
    assert start_gate.refusals(values, "a/b", "plain", role="verifier", hosts=bare) == []


@pytest.mark.parametrize("placement", ["Manual", "pin", False, 0, ""])
def test_an_unknown_placement_in_the_registry_is_refused_never_read_as_auto(home, placement):
    rows = [{"name": "worker-1", "host_id": "id-w1", "status": "online", "placement": placement}]
    r = gate(home(), "--repo", "a/b", "--host", "worker-1", rows=rows)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "placement must be auto or manual" in r.stderr and repr(placement) in r.stderr
    assert "Traceback" not in r.stderr


def test_a_registry_row_without_placement_reads_as_auto(home):
    rows = [{"name": "worker-1", "host_id": "id-w1", "status": "online"}]
    r = gate(home(), "--repo", "a/b", "--host", "worker-1", rows=rows)
    assert r.returncode == 0, r.stdout + r.stderr
