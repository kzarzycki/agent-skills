"""omnigent_agent.py places a session by `land.needs` (#3133, #4040): `start` and `run` match what the repo needs
against each Omnigent host's generic `capabilities` (GET /v1/hosts), and refuse before any session exists where no
host offers it. No gatekeeper runs: the gatekeeper's own host matching asks this script (`hosts --json`)."""

from __future__ import annotations

import inspect
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (fixtures apply by name)
    FakeOmnigent,
    no_model,
    no_sleep,
)

omnigent_agent = base.omnigent_agent
CLOUD = omnigent_agent.CLOUD_HARNESS
NEEDS = ["env:loop-work"]
WORK = ["env:loop-work", "os:linux"]


class Placing(FakeOmnigent):
    """FakeOmnigent that resolves a host by name or id, over the rows a test sets."""

    def host(self, name: str) -> str:
        ids = [r["host_id"] for r in self.host_rows if name in (r["host_id"], r["name"])]
        if len(ids) != 1:
            raise omnigent_agent.Fail(f"--host {name} names no host")
        return ids[0]


def row(host_id: str, name: str, mb: float, caps: list[str] = WORK, **more: Any) -> dict:
    """A GET /v1/hosts row: offline for a negative `mb`."""
    return {
        "host_id": host_id,
        "name": name,
        "status": "online" if mb >= 0 else "offline",
        "memory_available_mb": abs(mb),
        "capabilities": caps,
        **more,
    }


def args(**kw: Any) -> SimpleNamespace:
    base_args = {
        "cmd": "start",
        "agent": "claude",
        "role": None,
        "host": None,
        "top_level": False,
        "workspace": None,
        "needs": None,
    }
    return SimpleNamespace(**{**base_args, **kw})


def og_with(*rows: dict, here: str = "h1") -> Placing:
    og = Placing()
    og.host_id = here
    og.host_rows = list(rows)
    og.harnesses["claude-cloud"] = CLOUD
    return og


@pytest.fixture
def policy(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """`policy_needs` answering NEEDS from "origin/main:.gatekeeper.yml"; the workspaces it was asked about."""
    asked: list[Path] = []

    def policy_needs(workspace: Path) -> tuple[list[str], str]:
        asked.append(workspace)
        return list(NEEDS), "origin/main:.gatekeeper.yml"

    monkeypatch.setattr(omnigent_agent, "policy_needs", policy_needs)
    return asked


def test_a_session_with_no_needs_and_no_lead_reads_nothing(
    policy: list[Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    og = og_with(row("h1", "here", 1, []))
    omnigent_agent.place_by_needs(og, args())
    omnigent_agent.place_by_needs(og, args(cmd="send"))
    assert policy == []


def test_a_policy_with_no_land_needs_is_no_restriction_for_a_lead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        omnigent_agent, "policy_needs", lambda ws: ([], "origin/main:.gatekeeper.yml")
    )
    a = args(role="loop/skills/engineering-loop/lead.md")
    omnigent_agent.place_by_needs(og_with(row("h1", "here", 1, [])), a)
    assert a.host is None and a.host_needs == []


def test_a_policy_that_sets_land_needs_is_read_from_the_repo_for_a_lead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The needs come from the repo's .gatekeeper.yml through loop_config (origin's copy where there is one)."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gatekeeper.yml").write_text("land:\n  needs: [env:loop-work, tool:xcode]\n")
    a = args(workspace=tmp_path, role="loop/skills/engineering-loop/lead.md", top_level=True)
    with pytest.raises(
        omnigent_agent.Fail,
        match=r"offers env:loop-work, tool:xcode \(land.needs in .*\.gatekeeper\.yml\): here: lacks",
    ):
        omnigent_agent.place_by_needs(og_with(row("h1", "here", 1, ["os:linux"])), a)
    assert a.host_needs == ["env:loop-work", "tool:xcode"]


def test_explicit_needs_are_split_on_commas_and_spaces_and_beat_the_policy(
    policy: list[Path],
) -> None:
    a = args(needs=[["env:loop-work,net:forge-direct"], ["os:linux"]])
    omnigent_agent.place_by_needs(
        og_with(row("h1", "here", 1, ["env:loop-work", "net:forge-direct", "os:linux"])), a
    )
    assert a.host_needs == ["env:loop-work", "net:forge-direct", "os:linux"] and policy == []


def test_a_need_that_is_no_capability_is_refused_naming_it(policy: list[Path]) -> None:
    with pytest.raises(omnigent_agent.Fail, match="--needs: 'Bare' is no capability"):
        omnigent_agent.place_by_needs(og_with(row("h1", "here", 1)), args(needs=[["Bare"]]))


def test_this_host_stays_when_it_offers_the_needs(policy: list[Path]) -> None:
    a = args(needs=[NEEDS], top_level=True)
    omnigent_agent.place_by_needs(og_with(row("h1", "here", 1), row("h2", "other", 9999)), a)
    assert a.host is None


def test_a_lead_goes_to_the_eligible_host_with_the_most_memory(
    policy: list[Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """Offline, `placement: manual` and orchestration hosts are never picked, however much memory they have."""
    og = og_with(
        row("h1", "here", 1, []),
        row("ha", "a", 100),
        row("hb", "b", 900),
        row("hc", "c", -5000),
        row("hm", "kept", 9000, placement="manual"),
        row("ho", "orch", 9000, [*WORK, "orchestration"]),
    )
    a = args(needs=[NEEDS], top_level=True)
    omnigent_agent.place_by_needs(og, a)
    assert (
        a.host == "b"
        and "placed on host b: it offers env:loop-work (--needs)" in capsys.readouterr().err
    )


def test_a_child_that_this_host_cannot_take_is_refused_naming_the_eligible_hosts(
    policy: list[Path],
) -> None:
    og = og_with(row("h1", "here", 1, []), row("ha", "a", 100))
    with pytest.raises(
        omnigent_agent.Fail, match="a child runs on its parent's runner.*--top-level --host.*: a$"
    ):
        omnigent_agent.place_by_needs(og, args(needs=[NEEDS]))


def test_no_eligible_host_refuses_naming_the_needs_where_they_came_from_and_each_host(
    policy: list[Path],
) -> None:
    og = og_with(
        row("h1", "here", 1, ["os:linux"]),
        row("ha", "a", -1),
        row("hm", "kept", 9, placement="manual"),
        row("ho", "orch", 9, [*WORK, "orchestration"]),
    )
    with pytest.raises(omnigent_agent.Fail) as refused:
        omnigent_agent.place_by_needs(og, args(top_level=True, role="x/lead.md"))
    said = str(refused.value)
    assert said.startswith(
        "no host automatic placement may pick offers env:loop-work (land.needs in origin/main:.gatekeeper.yml)"
    )
    for why in (
        "here: lacks env:loop-work",
        "a: offline",
        "kept: placement: manual",
        "orch: the orchestration host",
    ):
        assert why in said


def test_an_explicit_host_must_offer_the_needs_whatever_its_placement(policy: list[Path]) -> None:
    og = og_with(
        row("h1", "here", 1, []),
        row("ha", "a", 100, placement="manual"),
        row("ho", "orch", 100, [*WORK, "orchestration"]),
        row("hb", "b", 100, ["os:linux"]),
    )
    for host in ("a", "ha", "orch"):
        ok = args(needs=[NEEDS], top_level=True, host=host)
        omnigent_agent.place_by_needs(og, ok)
        assert ok.host == host
    with pytest.raises(
        omnigent_agent.Fail,
        match=r"--host b lacks env:loop-work \(--needs\); hosts offering env:loop-work: a, orch",
    ):
        omnigent_agent.place_by_needs(og, args(needs=[NEEDS], top_level=True, host="b"))


def test_a_cloud_agent_needs_its_cloud_route_to_offer_them(
    policy: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The built-in claude-cloud route offers os:linux and env:loop-work; any other need sends it to a host."""
    og = og_with(row("h1", "here", 1, []))
    omnigent_agent.place_by_needs(
        og, args(agent="claude-cloud", needs=[["os:linux", "env:loop-work"]])
    )
    with pytest.raises(
        omnigent_agent.Fail,
        match="claude-cloud runs in the cloud route claude-cloud, which offers os:linux, env:loop-work and lacks"
        r" tool:xcode \(--needs\): start it on a host",
    ):
        omnigent_agent.place_by_needs(og, args(agent="claude-cloud", needs=[["tool:xcode"]]))
    # a named cloud kind offers nothing known: fail closed
    monkeypatch.setenv("LOOP_CLOUD_KIND", "edge")
    with pytest.raises(omnigent_agent.Fail, match="cloud route edge, which offers nothing known"):
        omnigent_agent.place_by_needs(og, args(agent="claude-cloud", needs=[NEEDS]))


def test_a_cloud_agent_with_a_bridge_host_is_still_judged_by_its_cloud_route(
    policy: list[Path],
) -> None:
    og = og_with(row("h1", "here", 1), row("ha", "a", 100, ["tool:xcode"]))
    with pytest.raises(omnigent_agent.Fail, match="cloud route claude-cloud"):
        omnigent_agent.place_by_needs(
            og, args(agent="claude-cloud", needs=[["tool:xcode"]], host="a")
        )


def test_a_remote_only_workspace_path_is_judged_by_the_local_cwd(
    policy: list[Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    remote = Path("/Users/nobody/nonexistent-remote-repo")
    assert not remote.exists()
    omnigent_agent.place_by_needs(
        og_with(row("h1", "here", 1)),
        args(role="loop/skills/engineering-loop/lead.md", workspace=remote, top_level=True),
    )
    assert policy == [tmp_path]  # the lead's policy is read from the cwd, not the remote path


def test_placement_runs_no_gatekeeper() -> None:
    """Placement judges the host rows in this process: `match-hosts` is this script's own verb since #4680 (it was the
    gatekeeper's, which asked this script for the rows, so asking it back was circular, #4040), and placing a lead
    never shells out for it."""
    source = inspect.getsource(omnigent_agent.place_by_needs)
    assert "match-hosts" not in source and "subprocess" not in source


def start_argv(tmp_path: Path) -> list[str]:
    (tmp_path / "brief.md").write_text("do X")
    return [
        "start",
        "claude",
        "t",
        "brief.md",
        "r.md",
        "--needs",
        "env:loop-work",
        "--confirm-seconds",
        "0",
    ]


def test_start_through_main_creates_no_session_where_no_host_offers_the_needs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = og_with(row("h1", "here", 1, ["os:linux"]))
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    assert omnigent_agent.main(start_argv(tmp_path)) == 1
    assert og.sessions == {}
    assert (
        "no host automatic placement may pick offers env:loop-work (--needs)"
        in capsys.readouterr().err
    )


def test_start_through_main_runs_here_where_this_host_offers_the_needs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = og_with(row("h1", "here", 1))
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    assert omnigent_agent.main(start_argv(tmp_path)) == 0
    assert list(og.sessions) == ["s0"]
