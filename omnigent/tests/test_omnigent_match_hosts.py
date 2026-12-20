"""omnigent_agent.py match-hosts: the environments whose capabilities hold `land.needs` (or --needs), from Omnigent's
host rows, else ~/.agents/loop.local.yml's `host:` (#4040). The tests moved here from the gatekeeper's with the verb
(#4680); they run under the stubs every test of approvals.py runs under, on the gatekeeper module the tests build, and
their assertions are the ones they had there."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import AUTOUSE, approvals
from test_omnigent_agent import omnigent_agent

REPO = "owner/repo-a"


@pytest.fixture(autouse=True)
def stubs(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stubs every test of approvals.py runs under (a home of the test's own among them), and the runner reading
    the gatekeeper module the tests stub."""
    for name in AUTOUSE:
        request.getfixturevalue(name)
    monkeypatch.setattr(omnigent_agent, "_load_gatekeeper", lambda: approvals)


def policy(needs: str | None = None, extra: str = "") -> str:
    land = f"land:\n  needs: [{needs}]\n" if needs is not None else ""
    return f"{land}{extra}practice:\n  spec: to-spec\n"


@pytest.fixture
def config(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Write this host's ~/.agents/loop.local.yml (the harness's own, approvals.machine_file()) as host `mac-1`."""
    monkeypatch.setenv(approvals.HOST_NAME_VAR, "mac-1")
    monkeypatch.delenv(approvals.CLOUD_KIND_VAR, raising=False)
    monkeypatch.setattr(approvals, "in_cloud", lambda: False)
    # the fleets below name their own platforms, so the host running the tests must not add its own
    monkeypatch.setattr(approvals, "platform_tag", lambda: "os:linux")
    monkeypatch.setattr(approvals, "repo_slug", lambda: REPO)

    def write(text: str | None) -> Path:
        path = approvals.machine_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            path.write_text(text)
        return path

    return write


ROWS = [
    {
        "name": "mac-1",
        "status": "online",
        "capabilities": ["os:macos", "tool:xcode", "env:loop-work", "net:forge-direct"],
    },
    {"name": "prod-1", "status": "online", "capabilities": ["os:linux", "net:forge-direct"]},
    {
        "name": "worker-1",
        "status": "online",
        "capabilities": ["os:linux", "env:loop-work", "net:forge-direct"],
    },
    {"name": "spare-1", "status": "offline", "capabilities": ["os:linux", "env:loop-work"]},
    {
        "name": "keep-1",
        "status": "online",
        "capabilities": ["os:linux", "env:loop-work"],
        "placement": "manual",
    },
    {
        "name": "lead-1",
        "status": "online",
        "capabilities": ["os:linux", "env:loop-work", "orchestration"],
    },
]


@pytest.fixture
def fleet(config: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Omnigent's host rows (ROWS, through LOOP_HOSTS_JSON), this host `worker-1`."""
    monkeypatch.setenv(approvals.HOST_NAME_VAR, "worker-1")
    path = tmp_path / "hosts.json"
    path.write_text(json.dumps({"hosts": ROWS}))
    monkeypatch.setenv(omnigent_agent.HOSTS_JSON_VAR, str(path))


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = omnigent_agent.main(["match-hosts", *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_match_hosts_lists_matching_hosts_in_row_order_then_cloud_routes(
    fleet: None, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(capsys, "--needs", "env:loop-work", "--repo", "owner/other")
    # offline, manual and orchestration hosts are never matched unasked
    assert (code, out.split()) == (0, ["mac-1", "worker-1", "claude-cloud"])
    code, out, _ = run(capsys, "--needs", "net:forge-direct", "--needs", "os:linux")
    assert (code, out.split()) == (0, ["prod-1", "worker-1"])


def test_match_hosts_json(fleet: None, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "--json", "--needs", "tool:xcode,os:macos", "--repo", "owner/other")
    assert code == 0
    assert json.loads(out) == {
        "repo": "owner/other",
        "needs": ["tool:xcode", "os:macos"],
        "matches": [
            {
                "name": "mac-1",
                "kind": "host",
                "offers": ["os:macos", "tool:xcode", "env:loop-work", "net:forge-direct"],
            }
        ],
    }


def test_match_hosts_reads_the_policys_land_needs_without_explicit_needs(
    fleet: None, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "project", lambda **_kw: (None, policy("tool:xcode")))
    code, out, _ = run(capsys, "--repo", "owner/other")
    assert (code, out.split()) == (0, ["mac-1"])
    # explicit needs win over the policy's
    assert run(capsys, "--needs", "os:linux", "--repo", "owner/other")[1].split() == [
        "prod-1",
        "worker-1",
        "claude-cloud",
    ]


def test_match_hosts_with_no_needs_lists_every_automatic_environment(
    fleet: None, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "project", lambda **_kw: (None, policy()))
    code, out, _ = run(capsys)
    assert (code, out.split()) == (0, ["mac-1", "prod-1", "worker-1", "claude-cloud"])


def test_match_hosts_exits_1_naming_the_unmet_needs_when_none_matches(
    fleet: None, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, "--needs", "device:phone", "--repo", REPO)
    assert (code, out) == (1, "")
    assert err.strip() == f"match-hosts: no environment offers device:phone for {REPO}"
    code, out, _ = run(capsys, "--json", "--needs", "device:phone")
    assert (code, json.loads(out)["matches"]) == (1, [])


def test_match_hosts_exits_1_for_invalid_tags_and_host_file(
    config: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run(capsys, "--needs", "Bare")
    assert (code, out) == (1, "") and "'Bare' is no capability tag" in err
    path = config("host:\n  capabilities: [Bare]\n")
    code, out, err = run(capsys, "--needs", "os:linux")
    assert (code, out) == (1, "") and str(path) in err and "'Bare'" in err
    path.unlink()
    path.mkdir()
    code, out, err = run(capsys, "--needs", "os:linux")
    assert (code, out) == (1, "") and "can't be read" in err


def test_match_hosts_takes_the_policys_needs_invalid_as_exit_1(
    config: Any, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "project", lambda **_kw: (None, policy("Bare")))
    code, out, err = run(capsys)
    assert (code, out) == (1, "") and "no capability tag" in err
