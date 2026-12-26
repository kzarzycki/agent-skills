"""omnigent_agent.py: a claude-cloud start needs its own, small, amount of memory (#1671, #4985)."""

import importlib.util
import re
from pathlib import Path

import pytest
import test_omnigent_agent as base  # the faked server
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
    trusted_folders,
)

omnigent_agent = base.omnigent_agent


def test_at_1300_mb_a_cloud_start_is_admitted_and_a_host_start_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.undo()  # the real capacity check, on a faked host
    monkeypatch.setattr(omnigent_agent, "local_mac_sample", lambda: None)
    monkeypatch.setattr(omnigent_agent, "cpu_idle", lambda: 90.0)
    monkeypatch.setattr(omnigent_agent, "available_mb", lambda: 1300.0)
    assert omnigent_agent.capacity(cpu=False) == (
        True,
        "cloud start, cpu not judged, needs 250 MB, 1300 MB available",
    )
    assert omnigent_agent.capacity() == (
        False,
        "cpu 90% idle (min 10), needs 1536 MB, 1300 MB available",
    )


def test_a_host_s_row_and_its_override_set_the_host_floor_not_the_cloud_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert omnigent_agent.min_available_mb("cc-experiments") == 2500
    assert omnigent_agent.min_available_mb("cc-experiments", cloud=True) == 250
    assert omnigent_agent.host_limits("cc-experiments", cloud=True) == (250, 40)
    monkeypatch.setenv("OMNIGENT_MIN_AVAILABLE_MB_CC_EXPERIMENTS", "3000")
    assert omnigent_agent.min_available_mb("cc-experiments") == 3000
    assert omnigent_agent.min_available_mb("cc-experiments", cloud=True) == 250
    assert omnigent_agent.min_available_mb("other") == omnigent_agent.MIN_AVAILABLE_MB


def test_the_variable_overrides_the_cloud_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OMNIGENT_CLOUD_MIN_AVAILABLE_MB", "1400")
    spec = importlib.util.spec_from_file_location("fresh_omnigent_agent", base.spec.origin)
    assert spec and spec.loader
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)  # the floors are read at import, as the other knobs are
    assert fresh.min_available_mb("cc-experiments", cloud=True) == 1400
    monkeypatch.setattr(fresh, "available_mb", lambda: 1300.0)
    monkeypatch.setattr(fresh, "local_mac_sample", lambda: None)
    assert fresh.capacity(cpu=False)[0] is False
    assert fresh.min_available_mb("other") == 1536  # the host floor is untouched


def test_a_cloud_start_on_a_host_whose_row_says_2500_starts_at_1300_mb(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.far_host(
        monkeypatch, tmp_path, "cc-experiments", meminfo=base.mem(1300), loadavg="3.00 2 1"
    )
    og.procs.setdefault("far", {})["/there/repo/.claude/settings.local.json"] = base.PINNED
    cloud = [*base.far_start("claude-cloud", "cc-experiments"), "--workspace", "/there/repo"]
    assert omnigent_agent.main(cloud) == 0 and og.sessions
    host = [*base.far_start("claude", "cc-experiments"), "--workspace", "/there/repo"]
    assert omnigent_agent.main(host) == 1  # a host start there: 1300 under its row's 2500


def test_a_row_s_cloud_min_mb_replaces_the_cloud_need(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(omnigent_agent.HOST_LIMITS, "box", {"cloud_min_mb": 600})
    assert omnigent_agent.min_available_mb("box", cloud=True) == 600
    assert omnigent_agent.min_available_mb("other", cloud=True) == 250
    assert omnigent_agent.min_available_mb("box") == omnigent_agent.MIN_AVAILABLE_MB


def test_the_variable_beats_a_host_row_s_cloud_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OMNIGENT_CLOUD_MIN_AVAILABLE_MB", "600")
    spec = importlib.util.spec_from_file_location("fresh_omnigent_agent", base.spec.origin)
    assert spec and spec.loader
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    monkeypatch.setitem(fresh.HOST_LIMITS, "box", {"cloud_min_mb": 900})
    assert fresh.min_available_mb("box", cloud=True) == 600
    assert fresh.min_available_mb("other", cloud=True) == 600


def test_capacity_cloud_judges_by_the_cloud_floor(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.undo()  # the real capacity check, on a faked host
    monkeypatch.setattr(omnigent_agent, "local_mac_sample", lambda: None)
    monkeypatch.setattr(omnigent_agent, "cpu_idle", lambda: 90.0)
    monkeypatch.setattr(omnigent_agent, "available_mb", lambda: 1300.0)
    assert omnigent_agent.main(["capacity", "--cloud"]) == 0
    assert (
        capsys.readouterr().out == "cloud start, cpu not judged, needs 250 MB, 1300 MB available\n"
    )
    assert omnigent_agent.main(["capacity"]) == 1


def test_needs_mb_flag_replaces_the_need_and_the_refusal_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = base.far_host(
        monkeypatch, tmp_path, "cc-experiments", meminfo=base.mem(1300), loadavg="3.00 2 1"
    )
    host = [*base.far_start("claude", "cc-experiments"), "--workspace", "/there/repo"]
    assert omnigent_agent.main([*host, "--needs-mb", "5000"]) == 1
    assert "needs 5000 MB, 1300 MB available" in capsys.readouterr().err
    assert og.sessions == {}
    assert omnigent_agent.main([*host, "--needs-mb", "1000"]) == 0  # in place of the row's 2500


def test_needs_mb_flag_stays_named_when_the_host_turns_unreadable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    reads = iter(
        [(False, "needs 700 MB, 100 MB available"), (None, "read failed"), (None, "read failed")]
    )
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: next(reads))
    monkeypatch.setattr(omnigent_agent.time, "sleep", lambda _: None)
    clock = iter([0.0, 0.0, 0.5, 2.0])
    monkeypatch.setattr(omnigent_agent.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(omnigent_agent, "CAPACITY_WAIT_SECONDS", 1)
    with pytest.raises(omnigent_agent.OverCapacity, match="read failed.*needs 700 MB"):
        omnigent_agent.wait_for_room(base.FakeOmnigent(), "far", "box", True, 700)
    assert re.search("waiting: read failed.*needs 700 MB", capsys.readouterr().err)
    assert omnigent_agent.memory_line(512.5, 1000) == "needs 512.5 MB, 1000 MB available"


def test_shared_runner_up_reads_host_record_flags() -> None:
    assert omnigent_agent.shared_runner_up(None) is False
    assert omnigent_agent.shared_runner_up({}) is False
    assert omnigent_agent.shared_runner_up({"shared_worker": False}) is False
    assert omnigent_agent.shared_runner_up({"shared_worker": True}) is True
    assert (
        omnigent_agent.shared_runner_up({"shared_worker": True, "shared_runner_running": True})
        is True
    )
    assert (
        omnigent_agent.shared_runner_up({"shared_worker": True, "shared_runner_running": False})
        is False
    )
    assert omnigent_agent.shared_runner_up({"shared_runner_running": True}) is True
    assert omnigent_agent.shared_runner_up({"shared_worker": "yes"}) is False
    assert omnigent_agent.shared_runner_up({"shared_runner_running": 1}) is False


def test_shared_runner_cloud_start_admitted_below_250_mb_without_needs_mb(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.far_host(
        monkeypatch, tmp_path, "cc-experiments", meminfo=base.mem(150), loadavg="3.00 2 1"
    )
    og.procs.setdefault("far", {})["/there/repo/.claude/settings.local.json"] = base.PINNED
    # Record exposes a running shared runner: admitted at 150 MB (>= 100 MB) without --needs-mb.
    monkeypatch.setattr(
        omnigent_agent,
        "omnigent_host",
        lambda _og, _h: {"shared_worker": True, "shared_runner_running": True},
    )
    cloud = [*base.far_start("claude-cloud", "cc-experiments"), "--workspace", "/there/repo"]
    assert omnigent_agent.main(cloud) == 0 and og.sessions


def test_dedicated_runner_cloud_start_keeps_250_mb_floor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.far_host(
        monkeypatch, tmp_path, "cc-experiments", meminfo=base.mem(150), loadavg="3.00 2 1"
    )
    # Cold shared worker (no running runner yet) must keep the 250 MB floor.
    monkeypatch.setattr(
        omnigent_agent,
        "omnigent_host",
        lambda _og, _h: {"shared_worker": True, "shared_runner_running": False},
    )
    monkeypatch.setattr(omnigent_agent, "CAPACITY_WAIT_SECONDS", 0)
    cloud = [*base.far_start("claude-cloud", "cc-experiments"), "--workspace", "/there/repo"]
    assert omnigent_agent.main(cloud) == 1 and og.sessions == {}

    # Dedicated runner (no shared_worker) also keeps the 250 MB floor.
    monkeypatch.setattr(omnigent_agent, "omnigent_host", lambda _og, _h: {})
    assert omnigent_agent.main(cloud) == 1 and og.sessions == {}


def test_cloud_min_mb_precedence_env_record_row_shared_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(omnigent_agent.HOST_LIMITS, "bridge-box", {"cloud_min_mb": 180})
    shared = {"shared_worker": True, "shared_runner_running": True}
    # Shared runner lowers default 250 -> 100 when no override is configured.
    assert omnigent_agent.min_available_mb("other", cloud=True, record=shared) == 100
    assert omnigent_agent.min_available_mb("other", cloud=True, record={}) == 250
    # Static host row cloud_min_mb overrides shared default.
    assert omnigent_agent.min_available_mb("bridge-box", cloud=True, record=shared) == 180
    # Host record cloud_min_mb overrides static row.
    assert (
        omnigent_agent.min_available_mb(
            "bridge-box", cloud=True, record={**shared, "cloud_min_mb": 120}
        )
        == 120
    )
    # Invalid record cloud_min_mb is ignored.
    assert (
        omnigent_agent.min_available_mb("other", cloud=True, record={**shared, "cloud_min_mb": -5})
        == 100
    )
    assert (
        omnigent_agent.min_available_mb(
            "other", cloud=True, record={**shared, "cloud_min_mb": True}
        )
        == 100
    )
    # Per-host env var overrides record and row.
    monkeypatch.setenv("OMNIGENT_CLOUD_MIN_AVAILABLE_MB_BRIDGE_BOX", "90")
    assert (
        omnigent_agent.min_available_mb(
            "bridge-box", cloud=True, record={**shared, "cloud_min_mb": 120}
        )
        == 90
    )
    # Global OMNIGENT_CLOUD_MIN_AVAILABLE_MB still beats everything.
    monkeypatch.setenv("OMNIGENT_CLOUD_MIN_AVAILABLE_MB", "400")
    spec = importlib.util.spec_from_file_location("fresh_omnigent_agent_5423", base.spec.origin)
    assert spec and spec.loader
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    monkeypatch.setitem(fresh.HOST_LIMITS, "bridge-box", {"cloud_min_mb": 180})
    assert (
        fresh.min_available_mb("bridge-box", cloud=True, record={**shared, "cloud_min_mb": 120})
        == 400
    )
