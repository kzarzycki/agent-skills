"""omnigent_agent.py places a session by `land.needs` (#3133): `start` and `run` ask `gatekeeper.py match-hosts --json`
which environment offers what the repo needs, and refuse before any session exists where none does."""

from __future__ import annotations

import json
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


class Placing(FakeOmnigent):
    """FakeOmnigent that resolves a host by name or id, over the rows a test sets."""

    def host(self, name: str) -> str:
        ids = [r["host_id"] for r in self.host_rows if name in (r["host_id"], r["name"])]
        if len(ids) != 1:
            raise omnigent_agent.Fail(f"--host {name} names no host")
        return ids[0]


def rows(*hosts: tuple[str, str, float]) -> list[dict]:
    return [
        {
            "host_id": i,
            "name": n,
            "status": "online" if mb >= 0 else "offline",
            "memory_available_mb": abs(mb),
        }
        for i, n, mb in hosts
    ]


def matches(*envs: tuple[str, str]) -> dict:
    return {
        "repo": "owner/repo",
        "needs": NEEDS,
        "matches": [{"name": n, "kind": k, "offers": list(NEEDS)} for n, k in envs],
    }


class Asked(list):
    """The `match-hosts` runs made, each its directory and `--needs`; `answer["value"]` is what they get back."""

    answer: dict[str, Any]


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> Asked:
    """Each `match-hosts` run (its directory and --needs), answered with `answer`'s (exit code, JSON, stderr)."""
    runs = Asked()
    answer: dict[str, Any] = {"value": (0, matches(), "")}

    def match_hosts(workspace: Path, needs: list[str]) -> tuple[int, dict | None, str]:
        runs.append((workspace, needs))
        return answer["value"]

    monkeypatch.setattr(omnigent_agent, "match_hosts", match_hosts)
    runs.answer = answer
    return runs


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


def og_with(*hosts: tuple[str, str, float], here: str = "h1") -> Placing:
    og = Placing()
    og.host_id = here
    og.host_rows = rows(*hosts)
    og.harnesses["claude-cloud"] = CLOUD
    return og


def test_a_session_with_no_needs_and_no_lead_asks_nothing(
    asked: Asked, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    omnigent_agent.place_by_needs(og_with(("h1", "here", 1)), args())
    omnigent_agent.place_by_needs(og_with(("h1", "here", 1)), args(cmd="send"))
    assert asked == []


def test_a_policy_with_no_land_needs_is_no_restriction_for_a_lead(asked: Asked) -> None:
    asked.answer["value"] = (0, {"repo": "o/r", "needs": [], "matches": []}, "")
    omnigent_agent.place_by_needs(
        og_with(("h1", "here", 1)), args(role="loop/skills/engineering-loop/lead.md")
    )
    assert len(asked) == 1  # a lead always asks, and an empty `needs` leaves the start as it was


def test_a_policy_that_sets_land_needs_asks_a_start_with_no_host(
    asked: Asked, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs" / "agents").mkdir(parents=True)
    (tmp_path / "docs" / "agents" / "gatekeeper.md").write_text("land:\n  needs: [env:loop-work]\n")
    monkeypatch.setattr(omnigent_agent, "checkout_root", lambda ws: str(tmp_path))
    asked.answer["value"] = (0, matches(("here", "host")), "")
    omnigent_agent.place_by_needs(og_with(("h1", "here", 1)), args(workspace=tmp_path))
    assert asked == [(tmp_path, [])]


def test_explicit_needs_are_passed_split_on_commas_and_spaces(asked: Asked) -> None:
    asked.answer["value"] = (0, matches(("here", "host")), "")
    omnigent_agent.place_by_needs(
        og_with(("h1", "here", 1)), args(needs=[["env:loop-work,net:forge-direct"], ["os:linux"]])
    )
    assert [needs for _, needs in asked] == [["env:loop-work", "net:forge-direct", "os:linux"]]


def test_this_host_stays_when_it_matches(asked: Asked) -> None:
    asked.answer["value"] = (0, matches(("here", "host"), ("other", "host")), "")
    a = args(needs=[NEEDS], top_level=True)
    omnigent_agent.place_by_needs(og_with(("h1", "here", 1), ("h2", "other", 9999)), a)
    assert a.host is None


def test_a_lead_goes_to_the_online_matching_host_with_the_most_memory(
    asked: Asked, capsys: pytest.CaptureFixture[str]
) -> None:
    asked.answer["value"] = (
        0,
        matches(("a", "host"), ("b", "host"), ("c", "host"), ("claude-cloud", "cloud")),
        "",
    )
    og = og_with(("h1", "here", 1), ("ha", "a", 100), ("hb", "b", 900), ("hc", "c", -5000))
    a = args(needs=[NEEDS], top_level=True)
    omnigent_agent.place_by_needs(og, a)
    assert a.host == "b" and "placed on host b" in capsys.readouterr().err


def test_a_child_that_this_host_cannot_take_is_refused_naming_the_matching_hosts(
    asked: Asked,
) -> None:
    asked.answer["value"] = (0, matches(("a", "host")), "")
    og = og_with(("h1", "here", 1), ("ha", "a", 100))
    with pytest.raises(
        omnigent_agent.Fail, match="a child runs on its parent's runner.*--top-level --host.*: a"
    ):
        omnigent_agent.place_by_needs(og, args(needs=[NEEDS]))


def test_no_matching_environment_refuses_naming_the_needs_and_repo(asked: Asked) -> None:
    asked.answer["value"] = (0, matches(("claude-cloud", "cloud")), "")
    with pytest.raises(
        omnigent_agent.Fail, match="no configured host offers env:loop-work for owner/repo"
    ):
        omnigent_agent.place_by_needs(og_with(("h1", "here", 1)), args(needs=[NEEDS]))


def test_matching_hosts_that_are_all_offline_refuse_naming_them(asked: Asked) -> None:
    asked.answer["value"] = (0, matches(("a", "host"), ("b", "host")), "")
    og = og_with(("h1", "here", 1), ("ha", "a", -1), ("hb", "b", -1))
    with pytest.raises(
        omnigent_agent.Fail, match="no online host offers env:loop-work for owner/repo.*: a, b"
    ):
        omnigent_agent.place_by_needs(og, args(needs=[NEEDS], top_level=True))


def test_an_explicit_host_must_be_one_that_matches(asked: Asked) -> None:
    asked.answer["value"] = (0, matches(("a", "host")), "")
    og = og_with(("h1", "here", 1), ("ha", "a", 100), ("hb", "b", 100))
    ok = args(needs=[NEEDS], top_level=True, host="a")
    omnigent_agent.place_by_needs(og, ok)
    assert ok.host == "a"
    ok_by_id = args(needs=[NEEDS], top_level=True, host="ha")
    omnigent_agent.place_by_needs(og, ok_by_id)
    with pytest.raises(
        omnigent_agent.Fail,
        match="--host b offers lack env:loop-work for owner/repo; matching hosts: a",
    ):
        omnigent_agent.place_by_needs(og, args(needs=[NEEDS], top_level=True, host="b"))


def test_a_cloud_agent_needs_its_cloud_route_among_the_matches(
    asked: Asked, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = og_with(("h1", "here", 1))
    asked.answer["value"] = (0, matches(("claude-cloud", "cloud")), "")
    omnigent_agent.place_by_needs(og, args(agent="claude-cloud", needs=[NEEDS]))
    asked.answer["value"] = (0, matches(("a", "host")), "")
    with pytest.raises(
        omnigent_agent.Fail,
        match="claude-cloud runs in the cloud route claude-cloud, which does not offer all of env:loop-work for owner/repo; matching environments: a",
    ):
        omnigent_agent.place_by_needs(og, args(agent="claude-cloud", needs=[NEEDS]))
    asked.answer["value"] = (0, matches(), "")
    with pytest.raises(omnigent_agent.Fail, match="no configured environment matches"):
        omnigent_agent.place_by_needs(og, args(agent="claude-cloud", needs=[NEEDS]))
    # a named cloud kind is the route the match is checked for
    monkeypatch.setenv("LOOP_CLOUD_KIND", "edge")
    asked.answer["value"] = (0, matches(("edge", "cloud")), "")
    omnigent_agent.place_by_needs(og, args(agent="claude-cloud", needs=[NEEDS]))


def test_a_remote_only_workspace_path_is_judged_by_the_local_cwd(
    asked: Asked, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    remote = Path("/Users/nobody/nonexistent-remote-repo")
    assert not remote.exists()
    roots: list[str] = []
    monkeypatch.setattr(
        omnigent_agent, "checkout_root", lambda ws: roots.append(ws) or str(tmp_path)
    )
    asked.answer["value"] = (0, matches(("here", "host")), "")
    omnigent_agent.place_by_needs(
        og_with(("h1", "here", 1)), args(needs=[NEEDS], workspace=remote, top_level=True)
    )
    omnigent_agent.place_by_needs(
        og_with(("h1", "here", 1)),
        args(role="loop/skills/engineering-loop/lead.md", workspace=remote, top_level=True),
    )
    assert [ws for ws, _ in asked] == [tmp_path, tmp_path]
    assert roots == [
        str(tmp_path)
    ]  # the lead's checkout is looked up from the cwd, not the remote path


def test_a_cloud_agent_with_a_bridge_host_is_still_judged_by_its_cloud_route(asked: Asked) -> None:
    asked.answer["value"] = (0, matches(("a", "host")), "")
    og = og_with(("h1", "here", 1), ("ha", "a", 100))
    with pytest.raises(omnigent_agent.Fail, match="cloud route claude-cloud"):
        omnigent_agent.place_by_needs(og, args(agent="claude-cloud", needs=[NEEDS], host="a"))


def test_a_match_hosts_that_prints_no_json_is_a_refusal_naming_what_it_said(asked: Asked) -> None:
    asked.answer["value"] = (1, None, "'bare' is no capability tag")
    with pytest.raises(omnigent_agent.Fail, match="match-hosts: 'bare' is no capability tag"):
        omnigent_agent.place_by_needs(og_with(("h1", "here", 1)), args(needs=[["bare"]]))


def test_a_start_without_the_gatekeeper_installed_is_left_unplaced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(omnigent_agent, "installed", lambda *a, **k: None)
    assert omnigent_agent.match_hosts(tmp_path, NEEDS) == (-1, None, "")
    omnigent_agent.place_by_needs(og_with(("h1", "here", 1)), args(needs=[NEEDS]))


def test_start_through_main_creates_no_session_where_nothing_matches(
    asked: Asked,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked.answer["value"] = (
        1,
        matches(),
        "match-hosts: no environment offers env:loop-work for owner/repo",
    )
    og = og_with(("h1", "here", 1))
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "brief.md").write_text("do X")
    argv = [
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
    assert omnigent_agent.main(argv) == 1
    assert og.sessions == {}
    assert "no configured host offers env:loop-work for owner/repo" in capsys.readouterr().err


def test_start_through_main_runs_here_where_this_host_matches(
    asked: Asked, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked.answer["value"] = (0, matches(("here", "host")), "")
    og = og_with(("h1", "here", 1))
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "brief.md").write_text("do X")
    argv = [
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
    assert omnigent_agent.main(argv) == 0
    assert list(og.sessions) == ["s0"]


def test_the_real_match_hosts_verb_answers_the_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The launcher's `match_hosts` runs the installed gatekeeper's verb and reads its JSON."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config = tmp_path / "engineering-loop" / "host"
    config.parent.mkdir()
    config.write_text("host.mac-1.offers = os:macos, env:loop-work\n")
    code, data, error = omnigent_agent.match_hosts(tmp_path, ["env:loop-work"])
    assert code == 0 and data, (
        error
    )  # the gatekeeper's stderr says why, since a full run once got exit 2 here (#3887)
    assert [m["name"] for m in data["matches"]] == ["mac-1", "claude-cloud"]
    code, data, error = omnigent_agent.match_hosts(tmp_path, ["device:phone"])
    assert code == 1 and data and data["matches"] == [] and "device:phone" in error
    assert json.dumps(data["needs"]) == '["device:phone"]'
