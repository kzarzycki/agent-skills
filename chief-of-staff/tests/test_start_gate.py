from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts" / "start_gate.py"
)


def gate(home: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "--home", str(home), "check", *args],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin"},
    )


@pytest.fixture
def home(tmp_path):
    def write(text: str) -> Path:
        (tmp_path / "cos-values.yml").write_text(text)
        return tmp_path

    return write


def test_no_table_allows_any_host(tmp_path):
    r = gate(tmp_path, "--repo", "a/b", "--host", "h1")
    assert r.returncode == 0, r.stdout + r.stderr


def test_owner_requested_only_host_refused_unless_asked(home):
    h = home("hosts:\n  owner_requested_only: [h2]\n")
    r = gate(h, "--repo", "a/b", "--host", "h2")
    assert r.returncode == 1 and "owner asked for" in r.stdout
    assert gate(h, "--repo", "a/b", "--host", "h2", "--owner-requested").returncode == 0
    assert gate(h, "--repo", "a/b", "--host", "h1").returncode == 0


def test_table_refuses_a_host_it_does_not_list(home):
    h = home("hosts:\n  table:\n    a/b: [h1]\n    c/d: h2\n")
    assert gate(h, "--repo", "a/b", "--host", "h1").returncode == 0
    assert gate(h, "--repo", "c/d", "--host", "h2").returncode == 0
    r = gate(h, "--repo", "a/b", "--host", "h2")
    assert r.returncode == 1 and "not allowed for a/b" in r.stdout


def test_table_refuses_an_unlisted_repo(home):
    h = home("hosts:\n  table:\n    a/b: [h1]\n")
    r = gate(h, "--repo", "x/y", "--host", "h1")
    assert r.returncode == 1 and "not in hosts.table" in r.stdout


def test_managed_repo_needs_its_managers_registry(home):
    h = home("managers:\n  - scope: [a/b]\n    registry: pm.registry\n    board: pm.md\n")
    r = gate(h, "--repo", "a/b", "--host", "h1")
    assert r.returncode == 1 and "pm.registry" in r.stdout
    assert gate(h, "--repo", "a/b", "--host", "h1", "--registry", "other").returncode == 1
    assert gate(h, "--repo", "a/b", "--host", "h1", "--registry", "pm.registry").returncode == 0
    assert gate(h, "--repo", "x/y", "--host", "h1").returncode == 0


def test_reasons_add_up(home):
    h = home(
        "hosts:\n  owner_requested_only: [h2]\n  table:\n    a/b: [h1]\n"
        "managers:\n  - scope: [a/b]\n    registry: r\n    board: b\n"
    )
    r = gate(h, "--repo", "a/b", "--host", "h2")
    assert r.stdout.count("REFUSED") == 3


def test_bad_values_file_exits_2(home):
    r = gate(home("hosts:\n  tabel: {}\n"), "--repo", "a/b", "--host", "h1")
    assert r.returncode == 2 and "hosts.tabel" in r.stderr


def test_orchestration_host_allows_only_manager_agy_starts(home):
    h = home(
        "hosts:\n"
        "  orchestration: orch\n"
        "  table:\n"
        "    a/b: [worker-1]\n"
        "    apple/app: [apple-host]\n"
        "managers:\n"
        "  - scope: [a/b]\n"
        "    registry: pm.registry\n"
        "    board: pm.md\n"
    )
    # agy on a worker host in hosts.table is allowed
    assert (
        gate(
            h,
            "--repo",
            "a/b",
            "--host",
            "worker-1",
            "--registry",
            "pm.registry",
            "--agent",
            "antigravity-native-ui",
        ).returncode
        == 0
    )
    # Apple-tool host limits in hosts.table stay enforced for agy
    r_apple = gate(
        h, "--repo", "apple/app", "--host", "worker-1", "--agent", "antigravity-native-ui"
    )
    assert r_apple.returncode == 1 and "not allowed for apple/app" in r_apple.stdout
    # non-manager agy on the orchestration host is refused
    r_lead = gate(
        h,
        "--repo",
        "a/b",
        "--host",
        "orch",
        "--registry",
        "pm.registry",
        "--role",
        "lead",
        "--agent",
        "antigravity-native-ui",
    )
    assert (
        r_lead.returncode == 1 and "only a manager role may start an agy session" in r_lead.stdout
    )
    # manager agy on the orchestration host is allowed (manager, pm, cos, and role file paths)
    for mgr_role in ("manager", "pm", "cos", "roles/pm.md"):
        r_mgr = gate(
            h,
            "--repo",
            "a/b",
            "--host",
            "orch",
            "--role",
            mgr_role,
            "--agent",
            "antigravity-native-ui",
        )
        assert r_mgr.returncode == 0, f"{mgr_role}: {r_mgr.stdout}{r_mgr.stderr}"
    # worker agy on the orchestration host is refused
    r_worker = gate(
        h,
        "--repo",
        "a/b",
        "--host",
        "orch",
        "--registry",
        "pm.registry",
        "--role",
        "worker",
        "--agent",
        "agy",
    )
    assert (
        r_worker.returncode == 1
        and "only a manager role may start an agy session" in r_worker.stdout
    )


def test_orchestration_host_pm_agy_without_table(home):
    h = home("hosts:\n  orchestration: host-1\n")
    r = gate(h, "--repo", "x", "--host", "host-1", "--role", "pm", "--agent", "agy")
    assert r.returncode == 0, r.stdout + r.stderr


def test_orchestration_host_refuses_verifiers(home):
    h = home("hosts:\n  orchestration: orch\n  table:\n    a/b: [worker-1, orch]\n")
    for ver_role in ("verifier", "verifier.md", "roles/verifier.md"):
        r_orch = gate(h, "--repo", "a/b", "--host", "orch", "--role", ver_role)
        assert r_orch.returncode == 1 and "verifiers never start there" in r_orch.stdout, ver_role
        r_orch_agy = gate(
            h,
            "--repo",
            "a/b",
            "--host",
            "orch",
            "--role",
            ver_role,
            "--agent",
            "antigravity-native-ui",
        )
        assert r_orch_agy.returncode == 1 and "verifiers never start there" in r_orch_agy.stdout, (
            ver_role
        )
    r_worker = gate(
        h,
        "--repo",
        "a/b",
        "--host",
        "worker-1",
        "--role",
        "verifier",
        "--agent",
        "antigravity-native-ui",
    )
    assert r_worker.returncode == 0, r_worker.stdout + r_worker.stderr


STANDING = (
    "hosts:\n  owner_requested_only: [h2]\n  owner_requested_except:\n    a/b: [h2]\n"
    "  table:\n    a/b: [h1, h2]\n    c/d: [h1, h2]\n"
)


def test_standing_exception_allows_the_repo_without_an_ask(home):
    h = home(STANDING)
    r = gate(h, "--repo", "a/b", "--host", "h2")
    assert r.returncode == 0, r.stdout + r.stderr


def test_standing_exception_does_not_cover_other_repos(home):
    h = home(STANDING)
    r = gate(h, "--repo", "c/d", "--host", "h2")
    assert r.returncode == 1 and "owner asked for" in r.stdout
    assert gate(h, "--repo", "c/d", "--host", "h2", "--owner-requested").returncode == 0


def test_standing_exception_covers_only_its_own_host(home):
    h = home(
        "hosts:\n  owner_requested_only: [h2, h3]\n  owner_requested_except: {a/b: [h2]}\n"
        "  table:\n    a/b: [h2, h3]\n"
    )
    assert gate(h, "--repo", "a/b", "--host", "h2").returncode == 0
    r = gate(h, "--repo", "a/b", "--host", "h3")
    assert r.returncode == 1 and "owner asked for" in r.stdout


def test_standing_exception_accepts_a_single_host_string(home):
    h = home("hosts:\n  owner_requested_only: [h2]\n  owner_requested_except: {a/b: h2}\n")
    assert gate(h, "--repo", "a/b", "--host", "h2").returncode == 0


def test_standing_exception_leaves_the_other_checks(home):
    h = home(STANDING + "managers:\n  - scope: [a/b]\n    registry: r\n    board: b\n")
    r = gate(h, "--repo", "a/b", "--host", "h2")
    assert r.returncode == 1 and r.stdout.count("REFUSED") == 1 and "registry r" in r.stdout


def test_malformed_standing_exception_exits_2(home):
    h = home("hosts:\n  owner_requested_only: [h2]\n  owner_requested_except: {a/b: [h3]}\n")
    r = gate(h, "--repo", "a/b", "--host", "h3", "--owner-requested")
    assert r.returncode == 2 and "hosts.owner_requested_except.a/b" in r.stderr
