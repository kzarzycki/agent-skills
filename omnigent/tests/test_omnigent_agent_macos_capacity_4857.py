"""macOS capacity: parsing of the probe's output and admission or refusal on it (#4857)."""

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent

VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               10000.
Pages active:                            200000.
Pages inactive:                           20000.
Pages speculative:                         4000.
Pages wired down:                         90000.
"""


def probe(
    load: str = "{ 1.50 2.00 2.50 }",
    vm_stat: str = VM_STAT,
    swap: str = "total = 2048.00M  used = 512.25M  free = 1535.75M  (encrypted)",
    pressure: str = "1",
    kernel: str = "Darwin",
) -> str:
    return f"{kernel}\n---\n{load}\n---\n{vm_stat.strip()}\n---\n{swap}\n---\n{pressure}\n---\n8"


def test_the_probe_output_is_parsed_into_a_sample() -> None:
    sample = omnigent_agent.parse_mac_probe(probe())
    assert sample == {
        "load": 1.5,
        "available_mb": (10000 + 20000 + 4000) * 16384 / 2**20,  # 531.25
        "swap_mb": 512.25,
        "pressure": 1,
        "cores": 8,
    }


def test_swap_units_and_a_missing_field() -> None:
    gig = omnigent_agent.parse_mac_probe(probe(swap="total = 4.00G  used = 1.50G  free = 2.50G"))
    assert gig["swap_mb"] == 1536
    sample = omnigent_agent.parse_mac_probe(probe(swap="", pressure=""))
    assert "swap_mb" not in sample
    assert "pressure" not in sample


def test_a_host_that_is_not_darwin_or_has_no_memory_reading_is_none() -> None:
    assert omnigent_agent.parse_mac_probe(probe(kernel="Linux")) is None
    assert omnigent_agent.parse_mac_probe(probe(vm_stat="garbage")) is None
    assert omnigent_agent.parse_mac_probe("") is None


@pytest.mark.parametrize(
    ("sample", "ok", "line"),
    [
        (
            {"available_mb": 4000, "swap_mb": 100, "pressure": 1},
            True,
            "needs 1536 MB, 4000 MB available, swap 100 MB (not counted), memory pressure normal (1)",
        ),
        ({"available_mb": 1000, "swap_mb": 100, "pressure": 1}, False, "1000 MB available"),
        ({"available_mb": 4000, "swap_mb": 9000}, False, "swap 9000 MB (max 4096)"),
        ({"available_mb": 4000, "swap_mb": 100, "pressure": 2}, False, "pressure warn (2)"),
        ({"available_mb": 4000, "swap_mb": 100, "pressure": 4}, False, "pressure critical (4)"),
    ],
)
def test_memory_is_judged_on_available_swap_and_pressure(
    sample: dict[str, float], ok: bool, line: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OMNIGENT_MAX_SWAP_MB", raising=False)
    room, text = omnigent_agent.mac_memory_judgment(sample, 1536)
    assert room is ok
    assert line in text


@pytest.mark.parametrize(
    ("pressure", "limit", "ok", "line"),
    [
        (1, None, True, "swap 7000 MB (not counted)"),
        (1, "", True, "swap 7000 MB (not counted)"),
        (2, None, False, "memory pressure warn (2)"),
        (None, None, False, "swap 7000 MB (max 4096)"),
        (1, "4096", False, "swap 7000 MB (max 4096)"),
        (1, "8000", True, "swap 7000 MB (max 8000)"),
    ],
)
def test_mac_swap_counts_only_without_pressure_or_with_a_set_limit(
    pressure: int | None,
    limit: str | None,
    ok: bool,
    line: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OMNIGENT_MAX_SWAP_MB", raising=False)
    if limit is not None:
        monkeypatch.setenv("OMNIGENT_MAX_SWAP_MB", limit)
    sample = {"available_mb": 11000, "swap_mb": 7000}
    if pressure is not None:
        sample["pressure"] = pressure
    room, text = omnigent_agent.mac_memory_judgment(sample, 1536)
    assert room is ok
    assert line in text


def test_a_far_mac_is_judged_on_load_and_memory() -> None:
    sample = omnigent_agent.parse_mac_probe(probe(vm_stat=VM_STAT.replace("10000", "200000")))
    ok, line = omnigent_agent.far_mac_judgment(sample, 1536, None, True)
    assert ok is True
    assert line.startswith("load 0.2 per core (max 4), ")
    assert omnigent_agent.far_mac_judgment(sample, 1536, 1.0, True)[0] is False  # load 1.5
    pressured = {**sample, "pressure": 4}
    ok, line = omnigent_agent.far_mac_judgment(pressured, 1536, None, False)
    assert ok is False
    assert line.startswith("cloud start, cpu not judged, ")
    assert "memory pressure critical (4)" in line


def test_far_capacity_reads_a_mac_with_no_proc_over_ssh(monkeypatch: pytest.MonkeyPatch) -> None:
    og = base.FakeOmnigent()
    monkeypatch.undo()
    monkeypatch.setattr(omnigent_agent, "far_sessions", lambda *a: [{"id": "a"}])

    def gone(sid: str, path: str) -> str:
        raise omnigent_agent.Gone(f"{path}: 404")

    og.read_file = gone  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "host_name", lambda *a: "mac")
    seen: list[str] = []

    def sample(name: str) -> dict[str, float]:
        seen.append(name)
        return omnigent_agent.parse_mac_probe(probe(pressure="4"))

    monkeypatch.setattr(omnigent_agent, "far_mac_sample", sample)
    ok, line = omnigent_agent.far_capacity(og, "far", 1536, None)
    assert ok is False
    assert "memory pressure critical (4)" in line
    assert seen == ["mac"]
    monkeypatch.setattr(omnigent_agent, "far_mac_sample", lambda name: None)
    assert omnigent_agent.far_capacity(og, "far", 1536, None)[0] is None


def test_local_capacity_on_a_mac_refuses_under_memory_pressure(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.undo()  # the real capacity check, on a faked host
    monkeypatch.setattr(omnigent_agent, "MEMINFO", tmp_path / "none")
    monkeypatch.setattr(omnigent_agent, "cpu_idle", lambda: 80.0)
    sample = omnigent_agent.parse_mac_probe(probe(pressure="2"))
    monkeypatch.setattr(omnigent_agent, "local_mac_sample", lambda: sample)
    ok, line = omnigent_agent.capacity(min_mb=1000)
    assert ok is False
    assert "memory pressure warn (2)" in line
    assert "cpu 80% idle" in line
    sample = omnigent_agent.parse_mac_probe(probe(pressure="1"))
    assert omnigent_agent.capacity(min_mb=500)[0] is True


def test_a_cold_far_host_is_probed_over_ssh_and_names_a_failed_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.undo()
    og = base.FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "far_sessions", lambda *a: [])  # no live session there
    monkeypatch.setattr(omnigent_agent, "host_name", lambda *a: "mac")
    seen: list[str] = []

    def sample(name: str) -> dict[str, float]:
        seen.append(name)
        return omnigent_agent.parse_mac_probe(probe(pressure="2"))

    monkeypatch.setattr(omnigent_agent, "far_mac_sample", sample)
    ok, line = omnigent_agent.far_capacity(og, "far", 1536, None)
    assert ok is False
    assert "memory pressure warn (2)" in line
    assert seen == ["mac"]
    monkeypatch.setattr(omnigent_agent, "far_mac_sample", lambda name: None)
    assert omnigent_agent.far_capacity(og, "far", 1536, None) == (
        None,
        "no live session there; macOS ssh probe unread",
    )


@pytest.mark.parametrize(("pressure", "cloud_ok"), [("2", True), ("4", False)])
def test_start_memory_need_admits_a_cloud_start_at_warn_and_refuses_it_at_critical(
    pressure: str, cloud_ok: bool, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.undo()  # the real capacity check, on a faked host
    monkeypatch.setattr(omnigent_agent, "MEMINFO", tmp_path / "none")
    monkeypatch.setattr(omnigent_agent, "cpu_idle", lambda: 80.0)
    sample = {**omnigent_agent.parse_mac_probe(probe(pressure=pressure)), "available_mb": 1000}
    monkeypatch.setattr(omnigent_agent, "local_mac_sample", lambda: sample)
    ok, line = omnigent_agent.capacity(cpu=False)
    assert ok is cloud_ok
    assert "needs 250 MB, 1000 MB available" in line
    assert omnigent_agent.far_mac_judgment(sample, 250, None, False)[0] is cloud_ok
    assert omnigent_agent.capacity()[0] is False  # a local start: under 1536 MB, and pressured
    assert omnigent_agent.mac_memory_judgment(sample, 512)[0] is cloud_ok
    assert omnigent_agent.mac_memory_judgment(sample, 513)[0] is False
