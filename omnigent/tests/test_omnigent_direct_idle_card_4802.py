"""#4802: `direct-idle` stays quiet while the session's last turn ends on its owner's open card."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_card_on_manager_4661 import HEX_CARD, PARKED
from test_omnigent_queue_rejects import omnigent_agent

HOUR = 3600


def _idle_wakes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ending: str,
    card_open: bool,
    status: str = "idle",
) -> list[str]:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    registry = base.follows(tmp_path, "d1")
    assert omnigent_agent.mark_direct(registry, "d1")
    og = base.Leads(d1=[base.told("go", 6 * HOUR), base.ending(ending, int(5.5 * HOUR))], pm=[])
    og.snaps["d1"] = {"created_by_session_id": "pm", "status": status}
    og.snaps["pm"] = {"pending_elicitations": [HEX_CARD]} if card_open else {}
    base.supervised(
        og,
        registry,
        monkeypatch,
        3,
        notify="cos",
        console=True,
        direct_idle_after=omnigent_agent.DIRECT_IDLE_SECONDS,
    )
    return [t for _, t in og.inbox if "direct session" in t]


def test_open_card_is_quiet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _idle_wakes(tmp_path, monkeypatch, PARKED, card_open=True) == []


def test_answered_card_still_alerts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(_idle_wakes(tmp_path, monkeypatch, PARKED, card_open=False)) == 1


def test_no_card_still_alerts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(_idle_wakes(tmp_path, monkeypatch, "Spec ready", card_open=True)) == 1


def test_failed_session_with_an_open_card_still_alerts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wakes = _idle_wakes(tmp_path, monkeypatch, PARKED, card_open=True, status="failed")
    assert any("failed" in t for t in wakes)
