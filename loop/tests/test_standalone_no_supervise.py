"""#4290: the lead roles run on Omnigent's server alone: no supervisor reads their words, none starts their verifier."""

from pathlib import Path

import pytest

LOOP = Path(__file__).resolve().parents[1] / "skills" / "engineering-loop"
ROLES = ("lead.md", "cloud-lead.md")


@pytest.mark.parametrize("role", ROLES)
def test_a_lead_role_names_no_supervisor_routing(role: str) -> None:
    text = (LOOP / role).read_text()
    for gone in (
        "Waits:",
        "READY FOR VERIFIER",
        "Handback:",
        "OMNIGENT_SESSION_LINK",
        "OMNIGENT_SUPERVISE_REGISTRY",
        "supervise",
        "wait-on",
        "end-on",
    ):
        assert gone not in text, f"{role}: {gone}"


@pytest.mark.parametrize("role", ROLES)
def test_a_lead_role_arms_its_wake_on_the_server(role: str) -> None:
    text = (LOOP / role).read_text()
    for tool in (
        "sys_session_subscribe",
        "sys_session_link_pr",  # an unlinked PR's watch is refused
        "sys_pr_watch",
        "loop:dequeued",
        "sys_reminder_set",
    ):
        assert tool in text, f"{role}: {tool}"


def test_a_cloud_lead_starts_its_verifier_by_capability_and_has_a_way_without_one() -> None:
    text = (LOOP / "cloud-lead.md").read_text()
    verifier = text[text.index("3. **The verifier.**") : text.index("4. **Waiting.**")]
    for part in (
        "sys_session_create",
        "required_capabilities",
        "subscribe: true",
        "loop.py brief <pr> --far",
        "approvals.py verdict",
        "cloud_verifier.py verify",
    ):
        assert part in verifier, part


def test_a_cloud_child_gets_its_leads_mode_repository_and_environment() -> None:
    text = (LOOP / "cloud-lead.md").read_text()
    worker = text[text.index("2. **Starting a worker.**") : text.index("3. **The verifier.**")]
    for part in (
        "`permission_mode`, `bypassPermissions` when",
        "`remote_url`, your label `omnigent.acp.cloud_remote_url`",
        "`cloud_environment_id`, your label `omnigent.acp.cloud_environment_id`",
        "`cloud_ref`, the PR's head branch",
    ):
        assert part in worker, part
    assert "`permission_mode: auto`" not in worker
    verifier = text[text.index("3. **The verifier.**") : text.index("4. **Waiting.**")]
    for part in ("permission_mode", "remote_url", "cloud_environment_id", "cloud_ref"):
        assert part in verifier, part


def test_a_cloud_claim_still_names_its_session_where_the_vm_has_no_link() -> None:
    who = (LOOP / "cloud-lead.md").read_text().split("2. **Starting a worker.**")[0]
    assert "OMNIGENT_SESSION_URL" in who and "LOOP_SESSION_URL" in who
