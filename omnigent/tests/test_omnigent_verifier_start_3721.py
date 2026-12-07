"""#3721: a followed cloud lead's `READY FOR VERIFIER: PR #<n> head <sha>` makes the supervisor start the
verifier itself (once per head, on the setup's verifier host), and send the lead the report's text."""

from pathlib import Path

import test_omnigent_agent as base
from test_omnigent_agent import ending, no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import omnigent_agent

SHA = "a" * 40
OTHER = "b" * 40
READY = f"READY FOR VERIFIER: PR #12 head {SHA}"
SETTING = ("host-1", "/srv/checkouts/r")


def route(text: str, **event: object) -> tuple[str, str, str]:
    plan, started = omnigent_agent.verifier_plan(text, "o/r", SETTING, {})
    return omnigent_agent.route(
        {
            "kind": "ended",
            "last": text,
            "verifier_start": plan,
            "verifier_started": started,
            **event,
        },
        lambda: ("none", "fake"),
    )


def test_a_ready_line_starts_a_verifier_not_a_hand_back() -> None:
    """Without the change the route is `act`: hands back to its manager."""
    assert route(READY)[:2] == ("rule", "verify")


def test_the_ready_line_is_read_from_the_turns_last_line_only() -> None:
    assert omnigent_agent.ready_of(f"done.\n{READY}\n") == (12, SHA)
    assert omnigent_agent.ready_of(f"{READY}\nand more") is None
    assert omnigent_agent.ready_of("STILL WORKING: waiting on CI") is None


def test_the_same_head_twice_starts_nothing() -> None:
    ledger = {"o/r#12": {SHA: {"lead": "a"}}}
    plan, started = omnigent_agent.verifier_plan(READY, "o/r", SETTING, ledger)
    assert plan and started
    event = {"kind": "ended", "last": READY, "verifier_start": plan, "verifier_started": started}
    assert omnigent_agent.route(event, lambda: ("none", "x"))[1] == "record"
    # a new head of the same PR is a new pass
    again = omnigent_agent.verifier_plan(READY.replace(SHA, OTHER), "o/r", SETTING, ledger)
    assert again[0] and not again[1]


def test_with_no_verifier_host_configured_the_route_is_todays_hand_back() -> None:
    plan, _ = omnigent_agent.verifier_plan(READY, "o/r", None, {})
    assert plan is None
    got = omnigent_agent.route({"kind": "ended", "last": READY}, lambda: ("none", "x"))
    assert got[:2] == ("rule", "act") and "hands back to its manager" in got[2]
    # a checkout that is no absolute path is no setting
    values = {"verifier_host": "h", "verifier_checkout": "relative/path"}
    assert omnigent_agent.verifier_values(values.get) is None


def test_the_host_and_checkout_come_from_the_values_file(tmp_path, monkeypatch) -> None:
    values = tmp_path / "v.yml"
    values.write_text("verifier_host: host-9  # the box\nverifier_checkout: '/srv/x'\nother: 1\n")
    monkeypatch.setenv(omnigent_agent.VALUES_ENV, str(values))
    assert omnigent_agent.verifier_values(omnigent_agent.values_scalar) == ("host-9", "/srv/x")
    values.write_text("verifier_host: host-9\n")  # no checkout: no start
    assert omnigent_agent.verifier_values(omnigent_agent.values_scalar) is None


def test_the_report_text_is_what_the_lead_is_sent() -> None:
    text = omnigent_agent.verdict_message({"pr": 12, "head": SHA}, "VERDICT: pass\nHead: " + SHA)
    assert "VERDICT: pass" in text and "PR #12" in text and "approvals.py verdict" in text


def supervise(tmp_path, monkeypatch, og, registry, starts, polls=2, values=True, fail=False):
    values_file = tmp_path / "values.yml"
    values_file.write_text(
        "verifier_host: host-1\nverifier_checkout: /srv/checkouts/r\n" if values else ""
    )
    monkeypatch.setenv(omnigent_agent.VALUES_ENV, str(values_file))

    def start(plan: dict, reg: Path) -> tuple[str, str]:
        if fail:
            raise omnigent_agent.Fail("start exit 1: no host")
        starts.append(plan)
        return "v1", "/srv/checkouts/r/tmp/loop/r.md"

    monkeypatch.setattr(omnigent_agent, "start_verifier", start)
    if not hasattr(og, "offset"):  # one clock skew per test, however many supervisor runs
        og.offset = base.skewed(monkeypatch)
    offset = og.offset
    base.supervised(
        og,
        registry,
        monkeypatch,
        polls,
        lambda p: offset.__setitem__(0, offset[0] + 301.0),
        notify="cos",
        console=True,
    )


def cloud_lead(tmp_path, *lines):
    registry = base.following(tmp_path)
    og = base.Lead(base.told("brief", 9000), *lines)
    og.snap = {
        "labels": {"omni.pr": "o/r#12", "omni.role": "lead"},
        "agent_name": "claude-cloud",
    }
    return registry, og


def test_the_supervisor_starts_one_verifier_per_head_across_a_restart(
    tmp_path, monkeypatch
) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    starts: list[dict] = []
    supervise(tmp_path, monkeypatch, og, registry, starts)
    assert [(p["pr"], p["head"], p["host"], p["checkout"]) for p in starts] == [
        (12, SHA, "host-1", "/srv/checkouts/r")
    ]
    assert not [t for t in base.posted(og) if "hands back" in t]  # the manager is not told
    # a restarted supervisor reads the same head again, in a new turn: the ledger is in the state file
    og.histories["a"].append(ending(READY + "\n", 10))
    supervise(tmp_path, monkeypatch, og, registry, starts)
    assert len(starts) == 1
    og.histories["a"].append(ending(READY.replace(SHA, OTHER), 5))
    supervise(tmp_path, monkeypatch, og, registry, starts)
    assert [p["head"] for p in starts] == [SHA, OTHER]


def test_with_no_verifier_host_the_supervisor_hands_back_to_the_manager(
    tmp_path, monkeypatch
) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    starts: list[dict] = []
    supervise(tmp_path, monkeypatch, og, registry, starts, values=False)
    assert starts == []
    assert [t for t in base.posted(og) if "hands back to its manager" in t]


def test_a_failed_start_hands_back_to_the_manager(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    supervise(tmp_path, monkeypatch, og, registry, [], fail=True)
    assert [t for t in base.posted(og) if "its verifier did not start" in t]


def test_the_ended_verifiers_report_text_reaches_the_lead(tmp_path, monkeypatch) -> None:
    registry, og = cloud_lead(tmp_path, ending(READY, 100))
    starts: list[dict] = []
    supervise(tmp_path, monkeypatch, og, registry, starts)
    # the verifier v1 ended DONE; its report is a file on its host
    report = "/srv/checkouts/r/tmp/loop/r.md"
    og.files[report] = f"Head: {SHA}\nVERDICT: pass\nfinding text"
    og.histories["v1"] = [base.told("brief", 900), ending("DONE: report " + report, 400)]
    with registry.open("a") as f:
        f.write(f"v1={tmp_path / 'v1.md'}\t{tmp_path / 'v1.md.brief'}\tfollow\n")
    supervise(tmp_path, monkeypatch, og, registry, starts)
    got = [t for s, t in og.inbox if s == "a" and "finding text" in t]
    assert len(got) == 1 and "VERDICT: pass" in got[0]


def test_lead_text_and_the_cloud_brief_say_the_supervisor_starts_it() -> None:
    root = Path(__file__).resolve().parents[2]
    lead = (root / "loop/skills/engineering-loop/lead.md").read_text()
    brief = omnigent_agent.CLOUD_LEAD_VERIFIER
    assert "Your manager, the session that started you, runs your verifier" not in brief
    assert "the manager that started you runs it" not in lead
    assert "the manager that started it runs the verifier" not in lead
    assert "supervisor" in brief and "report text" in brief
    assert "the supervisor that follows you starts it" in lead
