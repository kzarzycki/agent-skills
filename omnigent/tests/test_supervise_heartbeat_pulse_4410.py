"""#4410: a slow poll (a `queue-rejects` sweep reading a week of job logs) keeps `<registry>.heartbeat` fresh, so a
working supervisor never reads as dead to `start --top-level --role lead`; a wedged poll past the cap, or a loop that
stopped polling, still lets it go stale."""

import json
import threading
from pathlib import Path

import pytest
from test_omnigent_agent import Fleet, omnigent_agent, supervised, told


def written(registry: Path) -> float:
    return float(json.loads(omnigent_agent.heartbeat_path(registry).read_text())["written_at"])


def slow_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seconds: float
) -> tuple[Path, list[float]]:
    """One supervise run whose first poll blocks ``seconds`` reading the registry, as a slow sweep does: the beat
    before the block and the one after it, read from the file."""
    registry = tmp_path / "registry"
    registry.write_text(f"a={tmp_path / 'a.md'}\n")
    real, seen = omnigent_agent.registered, []

    def registered(path: Path, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        if path == registry and not seen:
            seen.append(written(registry))
            threading.Event().wait(seconds)  # time.sleep is the test's poll counter
            seen.append(written(registry))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(omnigent_agent, "registered", registered)
    monkeypatch.setattr(omnigent_agent, "HEARTBEAT_REFRESH_SECONDS", 0.05)
    supervised(Fleet(a=[told("brief", 60)]), registry, monkeypatch, 2)
    return registry, seen


def test_a_slow_poll_keeps_the_heartbeat_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, (before, after) = slow_poll(tmp_path, monkeypatch, 0.6)
    assert after - before >= 0.3  # rewritten while the poll ran, not only at its top


def test_a_poll_past_the_cap_lets_the_heartbeat_go_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "HEARTBEAT_TICK_CAP_SECONDS", 0.0)
    _, (before, after) = slow_poll(tmp_path, monkeypatch, 0.3)
    assert after == before  # a wedged poll is not hidden


def test_a_resting_loop_is_not_refreshed_and_leaves_no_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "HEARTBEAT_REFRESH_SECONDS", 0.05)
    registry = tmp_path / "registry"
    pulse = omnigent_agent.Pulse(registry)
    pulse.beat("x")
    thread = pulse.thread
    assert thread is not None
    pulse.rest()
    first = written(registry)
    thread.join(timeout=5)
    assert not thread.is_alive() and pulse.thread is None
    assert written(registry) == first
    pulse.beat("x")  # the next poll starts another
    assert pulse.thread is not None and pulse.thread is not thread
    pulse.rest()
