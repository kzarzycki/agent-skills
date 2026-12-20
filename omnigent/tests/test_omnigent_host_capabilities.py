"""Host capabilities from Omnigent's generic host records (#4040): omnigent_agent.py reads `capabilities`,
`placement: auto|manual` and `max_load` from GET /v1/hosts and nothing else, places by `land.needs` failing closed,
prints the rows for the gatekeeper (`hosts --json`), and reads the setup's values file cos.yml with one YAML reader;
loop_config.py holds the machine-only `host:` block and refuses the static host lists that went away."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (fixtures apply by name)
    no_model,
    no_sleep,
)

omnigent_agent = base.omnigent_agent
LC = omnigent_agent.LOOP_CONFIG
NEEDS = ["env:loop-work"]


class Hosts:
    """An Omnigent whose GET /v1/hosts answers `rows`; this host is `h-here`."""

    host_id = "h-here"

    def __init__(self, *rows: dict) -> None:
        self.rows = list(rows)

    def call(self, method: str, path: str, body: object = None) -> dict:
        assert (method, path) == ("GET", "/v1/hosts"), path
        return {"hosts": self.rows}

    def host(self, name: str) -> str:
        ids = [r["host_id"] for r in self.rows if name in (r["host_id"], r["name"])]
        if len(ids) != 1:
            raise omnigent_agent.Fail(f"--host {name} names no host")
        return ids[0]

    def hosts(self) -> dict[str, str]:
        return {r["host_id"]: r["name"] for r in self.rows}

    def harness(self, agent: str) -> str:
        return {"claude-cloud": omnigent_agent.CLOUD_HARNESS}.get(agent, "claude-native-ui")


def host(name: str, status: str = "online", **fields: Any) -> dict:
    return {"host_id": f"h-{name}", "name": name, "status": status, **fields}


# ── the host records ────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_row_without_the_generic_fields_offers_nothing_is_auto_and_sets_no_load() -> None:
    record = omnigent_agent.host_record({"host_id": "h", "name": "a", "status": "online"})
    assert (record["capabilities"], record["placement"], record["max_load"]) == ([], "auto", None)
    record = omnigent_agent.host_record(
        host("a", capabilities=["os:linux", 3], placement="manual", max_load=12)
    )
    assert (record["capabilities"], record["placement"], record["max_load"]) == (
        ["os:linux"],
        "manual",
        12.0,
    )
    for limit in (0, -1, True, "8", None):
        assert omnigent_agent.host_record(host("a", max_load=limit))["max_load"] is None


@pytest.mark.parametrize(
    ("row", "why"),
    [
        (host("a", capabilities=NEEDS), ""),
        (host("a", "offline", capabilities=NEEDS), "offline"),
        (
            host("a", capabilities=NEEDS, placement="manual"),
            "placement: manual (only a run that names it)",
        ),
        (
            host("a", capabilities=[*NEEDS, "orchestration"]),
            "the orchestration host (only a run that names it)",
        ),
        (host("a", capabilities=["os:linux"]), "lacks env:loop-work"),
        (host("a"), "lacks env:loop-work"),
    ],
)
def test_automatic_placement_passes_over_offline_manual_orchestration_and_lacking_hosts(
    row: dict, why: str
) -> None:
    assert omnigent_agent.host_unfit(omnigent_agent.host_record(row), NEEDS) == why


def test_the_orchestration_hosts_are_the_ones_whose_capabilities_say_so() -> None:
    rows = [
        omnigent_agent.host_record(r)
        for r in (host("a", capabilities=["orchestration"]), host("b"))
    ]
    assert omnigent_agent.orchestration_hosts(rows) == {"a"}


# ── placement by needs ──────────────────────────────────────────────────────────────────────────────────────────────


def place(og: Hosts, **kw: Any) -> SimpleNamespace:
    args = SimpleNamespace(
        **{"cmd": "start", "agent": "claude", "role": None, "host": None, "top_level": True, "workspace": None,
           "needs": [NEEDS], **kw}
    )  # fmt: skip
    omnigent_agent.place_by_needs(og, args)
    return args


def test_needs_offered_place_the_start_and_needs_unoffered_fail_closed_naming_them() -> None:
    og = Hosts(
        host("here", capabilities=["os:linux"]),
        host("mac", capabilities=["os:macos", "env:loop-work"], memory_available_mb=10),
        host("box", capabilities=["env:loop-work"], memory_available_mb=500),
    )
    assert place(og).host == "box"
    assert place(og, needs=[["os:macos,env:loop-work"]]).host == "mac"
    with pytest.raises(omnigent_agent.Fail) as refused:
        place(og, needs=[["tool:xcode"]])
    said = str(refused.value)
    assert said.startswith("no host automatic placement may pick offers tool:xcode (--needs)")
    assert "mac: lacks tool:xcode" in said and "box: lacks tool:xcode" in said


def test_an_explicit_host_is_taken_whatever_its_placement_but_must_offer_the_needs() -> None:
    og = Hosts(
        host("here"),
        host("kept", capabilities=NEEDS, placement="manual"),
        host("bare", capabilities=["os:linux"]),
    )
    assert place(og, host="kept").host == "kept"
    with pytest.raises(
        omnigent_agent.Fail,
        match=r"--host bare lacks env:loop-work \(--needs\); hosts offering env:loop-work: kept",
    ):
        place(og, host="bare")


def test_a_cloud_agent_needing_more_than_the_cloud_route_offers_fails_closed() -> None:
    og = Hosts(host("here", capabilities=["tool:xcode"]))
    assert place(og, agent="claude-cloud", needs=[["os:linux", "env:loop-work"]]).host is None
    with pytest.raises(omnigent_agent.Fail, match="lacks tool:xcode"):
        place(og, agent="claude-cloud", needs=[["tool:xcode"]])


def test_the_policys_land_needs_come_from_loop_config(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert omnigent_agent.policy_needs(tmp_path) == ([], "")
    (tmp_path / ".gatekeeper.yml").write_text("land:\n  needs: [env:loop-work, net:forge-direct]\n")
    needs, where = omnigent_agent.policy_needs(tmp_path)
    assert needs == ["env:loop-work", "net:forge-direct"] and where.endswith(".gatekeeper.yml")
    (tmp_path / ".gatekeeper.yml").write_text("land:\n  needs: [Env Loop]\n")
    with pytest.raises(omnigent_agent.Fail, match="land.needs: 'Env Loop' is no capability"):
        omnigent_agent.policy_needs(tmp_path)


# ── capacity: the record's max_load ─────────────────────────────────────────────────────────────────────────────────


def test_host_limits_take_the_records_max_load_before_the_env_and_the_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OMNIGENT_MAX_LOAD_BOX_X", "7")
    assert omnigent_agent.host_limits("box-x", record={"max_load": 3.0})[1] == 3.0
    assert omnigent_agent.host_limits("box-x", record={"max_load": None})[1] == 7.0
    assert omnigent_agent.host_limits("box-x")[1] == 7.0
    monkeypatch.delenv("OMNIGENT_MAX_LOAD_BOX_X")
    assert omnigent_agent.host_limits("box-x")[1] is None  # judged per core


def test_host_capacity_judges_a_host_by_its_records_max_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[float | None] = []
    monkeypatch.setattr(
        omnigent_agent,
        "capacity",
        lambda min_mb=None, max_load=None, cpu=True: seen.append(max_load) or (True, "ok"),
    )
    og = Hosts({"host_id": "h-here", "name": "box-x", "status": "online", "max_load": 5})
    assert omnigent_agent.host_capacity(og, "h-here", "box-x") == (True, "ok")
    og.rows[0].pop("max_load")
    omnigent_agent.host_capacity(og, "h-here", "box-x")
    assert seen == [5.0, None]


# ── hosts --json ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_hosts_json_prints_each_rows_generic_metadata(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = Hosts(
        host(
            "mac",
            capabilities=["os:macos", "tool:xcode"],
            placement="manual",
            max_load=8,
            memory_available_mb=1,
        ),
        host("box", "offline"),
    )
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    assert omnigent_agent.main(["hosts", "--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == {
        "hosts": [
            {"name": "mac", "host_id": "h-mac", "status": "online", "capabilities": ["os:macos", "tool:xcode"],
             "placement": "manual", "max_load": 8.0},
            {"name": "box", "host_id": "h-box", "status": "offline", "capabilities": [], "placement": "auto",
             "max_load": None},
        ]
    }  # fmt: skip
    assert err == ""
    assert omnigent_agent.main(["hosts"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "mac (h-mac): online, placement manual, os:macos, tool:xcode max_load 8",
        "box (h-box): offline, placement auto, no capabilities",
    ]


def test_hosts_json_exits_1_with_one_line_when_the_server_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def down(*_: object) -> None:
        raise omnigent_agent.Fail("GET /v1/hosts: connection refused\n(is the server up?)")

    monkeypatch.setattr(omnigent_agent, "Omnigent", down)
    assert omnigent_agent.main(["hosts", "--json"]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1
    assert err.startswith(
        "hosts: Omnigent's hosts can't be read: GET /v1/hosts: connection refused"
    )


# ── gate-host ───────────────────────────────────────────────────────────────────────────────────────────────────────


def test_gate_host_stays_unless_the_placement_is_auto_and_then_picks_by_capabilities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    og = Hosts(
        host("here", capabilities=["os:linux"]),
        host("orch", capabilities=["env:loop-work", "orchestration"]),
        host("box", capabilities=["env:loop-work"]),
    )
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setattr(omnigent_agent, "gate_slots", lambda og, h: (0, 2))
    monkeypatch.setattr(
        omnigent_agent, "host_capacity", lambda og, h, name, cpu=True: (True, "room")
    )
    monkeypatch.setattr(omnigent_agent, "host_load", lambda og, h: 1.0 if h == "h-box" else 0.1)
    assert omnigent_agent.main(["gate-host"]) == 0
    assert capsys.readouterr().out == "STAY the loop config's placement is same machine, not auto\n"
    base.repo_loop(tmp_path, "placement: auto\n")
    assert omnigent_agent.main(["gate-host"]) == 0
    assert capsys.readouterr().out == "PICK here here\n"  # the least loaded eligible host
    assert omnigent_agent.main(["gate-host", "--needs", "env:loop-work"]) == 0
    assert capsys.readouterr().out == "PICK box far\n"  # the orchestration host is never picked
    (tmp_path / ".gatekeeper.yml").write_text("land:\n  needs: [tool:xcode]\n")
    assert omnigent_agent.main(["gate-host", "--exclude", "box"]) == 0
    out = capsys.readouterr().out
    assert (
        out.startswith("STAY ")
        and "here: lacks tool:xcode" in out
        and "box: excluded (--exclude)" in out
    )


# ── loop_config: the machine-only host: block, and what went away ───────────────────────────────────────────────────

HOST_BLOCK = {
    "name": "mac-1",
    "capabilities": ["os:macos", "tool:xcode", "orchestration", "net:forge-direct"],
    "placement": "manual",
    "max_load": 8,
    "min_available_mb": 2048,
    "max_swap_used_mb": 0,
    "load_wait_seconds": 30.5,
    "heavy_wrapper": "nice -n 10",
}


def test_the_host_block_is_valid_in_this_machines_file() -> None:
    assert LC.validate({"host": HOST_BLOCK}, "~/.agents/loop.local.yml", "machine") == {
        "host": HOST_BLOCK
    }


@pytest.mark.parametrize(
    ("block", "said"),
    [
        ({"capabilties": []}, "host.capabilties: unknown key (did you mean capabilities?)"),
        ({"offers": ["os:macos"]}, "host.offers: unknown key"),
        (
            {"capabilities": ["os:macos", "Tool:Xcode"]},
            "host.capabilities[1]: 'Tool:Xcode' is no capability",
        ),
        ({"capabilities": ["has space"]}, "'has space' is no capability"),
        ({"capabilities": [""]}, "'' is no capability"),
        ({"capabilities": [3]}, "3 is no capability"),
        ({"capabilities": "os:macos"}, "host.capabilities: must be a list of capabilities"),
        ({"placement": "never"}, "host.placement: 'never' is not one of auto, manual"),
        ({"max_load": 0}, "host.max_load: 0 is not a positive number"),
        ({"max_load": True}, "host.max_load: True is not a positive number"),
        ({"max_swap_used_mb": -1}, "host.max_swap_used_mb: -1 is not a number, 0 or more"),
        ({"name": ""}, "host.name: must be a non-empty string"),
    ],
)
def test_a_bad_host_block_is_refused_naming_the_key(block: dict, said: str) -> None:
    with pytest.raises(LC.ConfigError, match=None) as refused:
        LC.validate({"host": block}, "~/.agents/loop.local.yml", "machine")
    assert said in str(refused.value)


@pytest.mark.parametrize("layer", ["setup", "repo", "checkout"])
def test_the_host_block_anywhere_but_this_machines_file_is_refused(layer: str) -> None:
    with pytest.raises(
        LC.ConfigError, match=r"host: describes one machine: it belongs in ~/.agents/loop.local.yml"
    ):
        LC.validate({"host": {"capabilities": ["os:linux"]}}, f"the {layer} file", layer)


def test_a_host_block_loads_from_the_machine_file_and_export_never_carries_one(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True)
    (home / ".agents/loop.local.yml").write_text(
        "host:\n  capabilities: [os:linux, env:loop-work]\n"
    )
    config = LC.load_config(None, home=home)
    assert config.value("host", "capabilities") == (
        ["os:linux", "env:loop-work"],
        str(home / ".agents/loop.local.yml"),
    )
    # export strips a top-level host: from what it is given, whatever validated it
    setup = LC.Config([LC.Layer("setup", "s.yml", {"host": {"name": "x"}, "cloud": {"env": "e"}})])
    text, dropped = LC.export(setup)
    assert "host" not in text and "env: e" in text and dropped == ["host"]


@pytest.mark.parametrize("value", ["same machine", "CI", "auto"])
def test_the_placement_is_same_machine_ci_or_auto(value: str) -> None:
    assert LC.validate({"placement": value}, "loop.yml", "repo") == {"placement": value}


@pytest.mark.parametrize("value", [{"hosts": ["box", "mac"]}, {"hosts": []}])
def test_a_placement_listing_hosts_is_refused_pointing_at_capabilities_and_land_needs(
    value: dict,
) -> None:
    with pytest.raises(LC.ConfigError) as refused:
        LC.validate({"placement": value}, "loop.yml", "repo")
    said = str(refused.value)
    assert "a list of hosts is gone (#4040)" in said
    assert (
        "Omnigent host capabilities" in said and "land.needs" in said and "placement: auto" in said
    )


def test_gate_exclude_hosts_is_refused_by_a_strict_check_and_let_through_from_the_base() -> None:
    policy = {"verifier": {"max_passes": 3}, "loop": {"gate_exclude_hosts": ["mac-1"]}}
    with pytest.raises(LC.ConfigError) as refused:
        LC.validate_gatekeeper(policy, ".gatekeeper.yml", strict=True)
    said = str(refused.value)
    assert "loop.gate_exclude_hosts: is gone (#4040)" in said
    assert "placement: manual" in said and "orchestration" in said
    assert LC.validate_gatekeeper(policy, "origin/main:.gatekeeper.yml", strict=False) == policy
    assert "gate_exclude_hosts" not in LC.GATEKEEPER_SCHEMA["loop"]


# ── cos.yml: the one reader ─────────────────────────────────────────────────────────────────────────────────────────


def test_the_values_file_is_cos_yml_here_unless_cos_values_names_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("COS_VALUES", raising=False)
    assert omnigent_agent.VALUES_FILE == "cos.yml"
    assert omnigent_agent.values_path() == Path("cos.yml")
    assert omnigent_agent.values_data() == (Path("cos.yml"), {})
    (tmp_path / "cos-values.yml").write_text(
        "direct_idle_minutes: 9\n"
    )  # the old name is never read
    assert omnigent_agent.direct_idle_setting() is None
    (tmp_path / "cos.yml").write_text(
        "direct_idle_minutes: 12\nqueue_duty: [o/a]\nverifier_host: box  # the box\nverifier_checkout: '/srv/x'\n"
    )
    assert omnigent_agent.direct_idle_setting() == 12.0
    assert omnigent_agent.queue_duty_setting() == ("o/a",)
    assert omnigent_agent.verifier_values(omnigent_agent.values_scalar) == (
        "box",
        "/srv/x",
        "/srv/x",
    )
    other = tmp_path / "elsewhere.yml"
    other.write_text("direct_idle_minutes: 0\nverifier_host:\n")
    monkeypatch.setenv("COS_VALUES", str(other))
    assert omnigent_agent.direct_idle_setting() == 0.0
    assert omnigent_agent.queue_duty_setting() is None
    assert omnigent_agent.values_scalar("verifier_host") is None


def test_an_unreadable_named_file_a_non_yaml_file_and_a_non_map_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COS_VALUES", str(tmp_path / "missing.yml"))
    for read in (omnigent_agent.direct_idle_setting, omnigent_agent.queue_duty_setting):
        with pytest.raises(
            omnigent_agent.Fail, match=r"\$COS_VALUES names .*missing.yml, which can't be read"
        ):
            read()
    bad = tmp_path / "bad.yml"
    monkeypatch.setenv("COS_VALUES", str(bad))
    bad.write_text("queue_duty: [o/a\n")
    with pytest.raises(omnigent_agent.Fail, match="bad.yml: not YAML"):
        omnigent_agent.values_scalar("queue_duty")
    bad.write_text("- a\n- b\n")
    with pytest.raises(omnigent_agent.Fail, match="bad.yml: must hold a map of settings, not list"):
        omnigent_agent.direct_idle_setting()


def test_the_reader_holds_no_parser_of_its_own() -> None:
    """One YAML reader: loop_config's parse, so no line-by-line scalar reader is left beside it."""
    import inspect

    source = inspect.getsource(omnigent_agent)
    assert "LOOP_CONFIG.parse(" in inspect.getsource(omnigent_agent.values_data)
    for gone in (
        "def values_lines",
        "def orchestration_host(",
        "def host_config",
        "def placement_hosts",
    ):
        assert gone not in source
    assert "cos-values.yml" not in source and "engineering-loop/host" not in source


# ── the orchestration host: from capabilities ───────────────────────────────────────────────────────────────────────


def test_a_verifier_or_a_non_manager_agy_start_is_refused_on_an_orchestration_host() -> None:
    og = Hosts(host("orch", capabilities=["orchestration"]), host("worker"))
    verifier = str(base.VERIFIER_MD)
    with pytest.raises(
        omnigent_agent.Fail,
        match="host orch is the orchestration host: verifiers never start there",
    ):
        omnigent_agent.refuse_orchestration_host(og, "orch", False, verifier)
    with pytest.raises(
        omnigent_agent.Fail, match="only a manager role may start an agy session there"
    ):
        omnigent_agent.refuse_orchestration_host(og, "orch", True, None)
    omnigent_agent.refuse_orchestration_host(og, "orch", True, None, manager=True)
    omnigent_agent.refuse_orchestration_host(og, "worker", True, verifier)
    # an ordinary start reads no hosts at all
    omnigent_agent.refuse_orchestration_host(Hosts.__new__(Hosts), "orch", False, None)


def test_this_host_offers_no_agy_without_host_when_it_is_an_orchestration_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
    og = Hosts(
        {"host_id": "h-here", "name": "here", "status": "online", "capabilities": ["orchestration"],
         "configured_harnesses": {omnigent_agent.AGY_HARNESS: True}}
    )  # fmt: skip
    og.harness = lambda agent: omnigent_agent.AGY_HARNESS  # type: ignore[method-assign]
    assert omnigent_agent.local_offers_agy(og) is False
    og.rows[0]["capabilities"] = ["os:linux"]
    assert omnigent_agent.local_offers_agy(og) is True


# ── fix pass 1: a lead is placed as automatic placement places it; an unknown placement is no `auto` ──────────


@pytest.mark.parametrize(
    "here",
    [
        host("here", capabilities=[*NEEDS, "orchestration"]),
        host("here", capabilities=NEEDS, placement="manual"),
        host("here", "offline", capabilities=NEEDS),
    ],
    ids=["orchestration", "manual", "offline"],
)
def test_a_top_level_start_without_host_leaves_a_host_automatic_placement_passes_over(
    here: dict,
) -> None:
    og = Hosts(here, host("box", capabilities=NEEDS, memory_available_mb=500))
    assert place(og).host == "box"
    with pytest.raises(omnigent_agent.Fail, match="no host automatic placement may pick offers"):
        place(Hosts(here))  # nothing else fits: fail closed, never stay


@pytest.mark.parametrize(
    "here",
    [
        host("here", capabilities=[*NEEDS, "orchestration"]),
        host("here", capabilities=NEEDS, placement="manual"),
    ],
    ids=["orchestration", "manual"],
)
def test_a_child_start_stays_on_its_parents_host_when_that_host_offers_the_needs(
    here: dict,
) -> None:
    og = Hosts(here, host("box", capabilities=NEEDS, memory_available_mb=500))
    assert place(og, top_level=False).host is None


def test_a_top_level_start_stays_on_an_eligible_host_here() -> None:
    og = Hosts(
        host("here", capabilities=NEEDS), host("box", capabilities=NEEDS, memory_available_mb=500)
    )
    assert place(og).host is None


@pytest.mark.parametrize("placement", ["Manual", "pin", False, 0, ""])
def test_an_unknown_placement_is_kept_and_passed_over_never_read_as_auto(placement: Any) -> None:
    record = omnigent_agent.host_record(host("a", capabilities=NEEDS, placement=placement))
    assert record["placement"] == placement
    assert omnigent_agent.host_unfit(record, NEEDS) == (
        f"placement {placement!r} is not auto or manual (only a run that names it)"
    )
    og = Hosts(host("here"), host("a", capabilities=NEEDS, placement=placement))
    with pytest.raises(omnigent_agent.Fail, match="is not auto or manual"):
        place(og)
