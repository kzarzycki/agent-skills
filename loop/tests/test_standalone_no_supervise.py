"""Acceptance tests for #4290: standalone engineering-loop runs without supervise.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOOP = ROOT / "loop" / "skills" / "engineering-loop"
OMNIGENT_AGENT = ROOT / "omnigent" / "skills" / "omnigent-agents" / "scripts" / "omnigent_agent.py"


def _load_omnigent_agent():
    spec = importlib.util.spec_from_file_location("omnigent_agent_no_sup_loop", OMNIGENT_AGENT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_lead_and_cloud_lead_have_no_supervise_or_manual_session_link() -> None:
    """lead.md and cloud-lead.md drop Waits: routing, READY FOR VERIFIER:, supervise, and manual OMNIGENT_SESSION_LINK=."""
    forbidden = (
        "Waits:",
        "READY FOR VERIFIER",
        "OMNIGENT_SESSION_LINK=",
        "OMNIGENT_SUPERVISE_REGISTRY",
        "supervise --registry",
        "omnigent_agent.py wait-on",
        "omnigent_agent.py handback",
        "omnigent_agent.py end-on",
        "Handback:",
    )
    for name in ("lead.md", "cloud-lead.md"):
        text = (LOOP / name).read_text(encoding="utf-8")
        found = [tok for tok in forbidden if tok in text]
        assert found == [], f"{name} still contains retired supervisor tokens: {found}"


def test_lead_and_cloud_lead_use_phase2_server_primitives() -> None:
    """lead.md and cloud-lead.md route await/watch/place/session_url onto Phase 2 Omnigent server primitives."""
    lead = (LOOP / "lead.md").read_text(encoding="utf-8")
    cloud_lead = (LOOP / "cloud-lead.md").read_text(encoding="utf-8")

    for required in (
        "sys_session_subscribe",
        "subscribe: true",
        "sys_pr_watch",
        "loop:dequeued",
        'delivery="queue_on_idle"',
        "OMNIGENT_SESSION_URL",
        "sys_reminder_set",
    ):
        assert required in lead, f"lead.md missing {required!r}"
        assert required in cloud_lead, f"cloud-lead.md missing {required!r}"

    assert "required_capabilities" in cloud_lead
    assert "sys_session_create" in cloud_lead


def test_cloud_lead_preamble_uses_server_primitives_not_ready_for_verifier() -> None:
    """The cloud lead launch preamble carries server-native verifier dispatch, never READY FOR VERIFIER:."""
    oa = _load_omnigent_agent()
    preamble = oa.cloud_preamble(oa.LEAD_PREAMBLE, pr=None, lead=True)
    assert "READY FOR VERIFIER" not in preamble
    assert "Waits:" not in preamble
    assert "The supervisor routes" not in preamble
    assert "sys_session_create" in preamble
    assert "required_capabilities" in preamble
    assert "sys_pr_watch" in preamble
