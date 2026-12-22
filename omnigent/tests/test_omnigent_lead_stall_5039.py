"""#5039: a lead idle on a STILL WORKING is nudged once, then escalated; a session holding open work is not archived."""

import json
import time
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401  (the fixtures apply here by name)

omnigent_agent = base.omnigent_agent
READS_OPEN_WORK = True
HOUR = 3600.0
SID, OTHER = "a" * 32, "b" * 32
PR_WAIT = "STILL WORKING: draft up.\nWaits: o/r#12"


# --- the silent stall ---------------------------------------------------------------------------


class Clock:
    """The supervisor's clock, moved by a test between polls."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.at = time.time()
        monkeypatch.setattr(omnigent_agent.time, "time", lambda: self.at)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0.0)
    monkeypatch.setattr(
        omnigent_agent, "pr_settled", lambda *_: None
    )  # an open PR, nothing settled
    monkeypatch.setattr(omnigent_agent, "required_pending", lambda *_: False)
    view = {"state": "OPEN", "headRefName": "x", "headRefOid": "f" * 40, "baseRefName": "main"}
    views = {("o/r", 12): (float("inf"), view)}
    monkeypatch.setattr(omnigent_agent, "PR_VIEWS", views)
    return Clock(monkeypatch)


def lead(clock: Clock, text: str, idle: float) -> base.Leads:
    said = {**base.said("assistant", text, "m1"), "created_at": clock.at - idle}
    told = {**base.said("user", "brief", "u1"), "created_at": clock.at - idle - 60}
    return base.Leads(a=[told, said])


def nudges(og: base.Leads) -> list[str]:
    return [t for s, t in og.inbox if s == "a" and "has sat idle" in t]


def escalations(og: base.Leads) -> list[str]:
    return [t for t in base.posted(og) if "since its nudge" in t]


def watch(og, tmp_path, monkeypatch, polls=2, between=lambda poll: None, **kw) -> None:
    registry = tmp_path / "registry"
    if not registry.exists():
        base.follows(tmp_path, "a")
    base.supervised(og, registry, monkeypatch, polls, between, notify="cos", console=True, **kw)


def restate(og: base.Leads, clock: Clock, text: str = PR_WAIT) -> None:
    item = base.said("assistant", text, f"m{len(og.histories['a'])}")
    og.histories["a"].append({**item, "created_at": clock.at})


def test_a_lead_idle_on_an_open_pr_is_nudged_once_then_escalated(
    clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = lead(clock, PR_WAIT, 2 * HOUR + 60)
    watch(og, tmp_path, monkeypatch, 3)
    assert len(nudges(og)) == 1 and "o/r#12" in nudges(og)[0] and "121m" in nudges(og)[0]
    assert escalations(og) == []
    clock.at += omnigent_agent.NUDGED_SECONDS + 1
    watch(og, tmp_path, monkeypatch, 3)  # a restarted supervisor keeps the chain
    assert len(nudges(og)) == 1 and len(escalations(og)) == 1
    assert "[act]" in escalations(og)[0]
    read: list[object] = []
    monkeypatch.setattr(omnigent_agent, "required_pending", lambda *a: read.append(a) or False)
    clock.at += 5 * HOUR
    watch(og, tmp_path, monkeypatch, 3)
    assert read == []  # told: nothing is read for it any more
    assert len(nudges(og)) == 1 and len(escalations(og)) == 1


def test_a_reply_that_only_restates_the_wait_is_still_escalated(
    clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = lead(clock, PR_WAIT, 2 * HOUR + 60)
    watch(og, tmp_path, monkeypatch)
    clock.at += 30
    restate(og, clock)
    watch(og, tmp_path, monkeypatch)
    assert escalations(og) == []
    clock.at += omnigent_agent.NUDGED_SECONDS + 1
    watch(og, tmp_path, monkeypatch)
    assert len(nudges(og)) == 1 and len(escalations(og)) == 1


@pytest.mark.parametrize("how", ["wait", "instruction", "done"])
def test_a_lead_that_moved_on_after_its_nudge_is_not_escalated(
    clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    og = lead(clock, PR_WAIT, 2 * HOUR + 60)
    watch(og, tmp_path, monkeypatch)
    clock.at += 30
    if how == "instruction":
        told = base.said("user", "[relayed by cos]\nrebase it", "u9")
        og.histories["a"].append({**told, "created_at": clock.at})
    restate(og, clock, {"wait": "STILL WORKING\nWaits: CI", "done": "DONE: ok"}.get(how, PR_WAIT))
    clock.at += omnigent_agent.NUDGED_SECONDS + 1
    watch(og, tmp_path, monkeypatch)
    assert len(nudges(og)) == 1 and escalations(og) == []


def test_a_lead_idle_under_two_hours_is_left_alone(
    clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = lead(clock, PR_WAIT, 2 * HOUR - 60)
    watch(og, tmp_path, monkeypatch)
    assert nudges(og) == escalations(og) == []


@pytest.mark.parametrize(
    "how", ["child", "live-child", "required-check", "running", "card", "timer", "ended", "off"]
)
def test_a_lead_that_moves_or_waits_on_something_live_is_not_nudged(
    clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    text = PR_WAIT
    if how == "timer":
        text = f"STILL WORKING\nWaits: until {time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime(clock.at + HOUR))}"
    if how == "card":
        card = f"{omnigent_agent.CARD_ID}{'c' * 32}"
        text = f"STILL WORKING\nWaits: card {card}"
    if how == "ended":
        text = "DONE: ok"
    og = lead(clock, text, 3 * HOUR)
    if how == "child":  # an item of its child a minute ago is its progress
        og.kids["a"] = clock.at - 60
    if how == "live-child":  # in one long tool call: no item, still running
        og.kin_of["a"] = [OTHER]
        og.snaps[OTHER] = {"status": "running", "updated_at": clock.at - 3 * HOUR}
    if how == "required-check":
        monkeypatch.setattr(omnigent_agent, "required_pending", lambda *_: True)
    if how == "running":
        og.snaps["a"] = {"status": "running"}
    if how == "card":
        asked = {"elicitation_id": card, "params": {"message": "Land it?"}}
        og.snaps["a"] = {"pending_elicitations": [asked]}
    watch(og, tmp_path, monkeypatch, **({"silent_stall_after": 0.0} if how == "off" else {}))
    assert nudges(og) == escalations(og) == []


def test_life_in_what_it_waits_on_restarts_the_quiet(
    clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending = [True]
    monkeypatch.setattr(omnigent_agent, "required_pending", lambda *_: pending[0])
    og = lead(clock, PR_WAIT, 3 * HOUR)
    watch(og, tmp_path, monkeypatch)
    pending[0] = False
    clock.at += HOUR
    watch(og, tmp_path, monkeypatch)
    assert nudges(og) == []
    clock.at += HOUR + 1
    watch(og, tmp_path, monkeypatch)
    assert len(nudges(og)) == 1


def test_a_passed_timer_counts_from_its_time(
    clock: Clock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    due = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(clock.at - HOUR))
    og = lead(clock, f"STILL WORKING\nWaits: until {due}", 5 * HOUR)
    watch(og, tmp_path, monkeypatch)
    assert nudges(og) == []
    clock.at += HOUR + 61
    watch(og, tmp_path, monkeypatch)
    assert len(nudges(og)) == 1


def test_the_stall_time_is_the_flag_then_the_variable_then_two_hours(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    name = omnigent_agent.SILENT_STALL_VARIABLE
    monkeypatch.delenv(name, raising=False)
    assert omnigent_agent.silent_stall_setting() == 7200
    monkeypatch.setenv(name, "60")
    assert omnigent_agent.silent_stall_setting() == 60
    assert omnigent_agent.silent_stall_setting(0) == 0
    assert name in omnigent_agent.service_env({name: "60"})  # the installed service keeps it
    for bad in ("soon", "-1", "nan", "inf"):
        monkeypatch.setenv(name, bad)
        with pytest.raises(omnigent_agent.Fail, match=name):
            omnigent_agent.silent_stall_setting()


# --- archiving a session that holds work --------------------------------------------------------


class Hub:
    """GitHub as ``gh api`` answers it: one repository's comments, open PRs and issue states."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.comments: list[dict] = []
        self.pulls: list[dict] = []
        self.closed: set[int] = set()
        self.calls: list[str] = []
        self.down = False
        monkeypatch.setattr(omnigent_agent, "gh", self.gh)
        monkeypatch.setattr(omnigent_agent, "ETAGS", {})

    def record(self, n: int, first: str, *details: str) -> None:
        at = "https://api.github.com/repos/o/r/issues"
        body = "\n".join(
            [first, "", "<details>", "", *details, "", "</details>"] if details else [first]
        )
        self.comments.append({"issue_url": f"{at}/{n}", "body": body})

    def gh(self, *args: str, **_: object) -> str:
        path = args[-1]
        self.calls.append(path)
        if self.down:
            raise omnigent_agent.Fail("gh: HTTP 502")
        if "/issues/comments?" in path:
            page = int(path.rsplit("page=", 1)[1])
            return json.dumps(self.comments[(page - 1) * 100 : page * 100])
        if "/pulls?" in path:
            return json.dumps(self.pulls)
        number = int(path.split("/issues/")[1].split("/")[0].split("?")[0])
        if "/comments" in path:
            end = f"/issues/{number}"
            return json.dumps([c for c in self.comments if c["issue_url"].endswith(end)])
        return json.dumps({"state": "closed" if number in self.closed else "open"})


class Fleet:
    """The sessions ``reap`` reads and archives, each in a checkout of ``o/r``."""

    base = "https://omni.test"

    def __init__(self, **labels: str) -> None:
        self.infos = {
            SID: {"status": "idle", "title": "t", "labels": labels, "created_at": 1_700_000_000}
        }
        self.archived: list[str] = []

    def info(self, sid: str) -> dict:
        return {**self.infos[sid], "archived": sid in self.archived}

    def children(self, sid: str) -> list[str]:
        return [s for s, i in self.infos.items() if i.get("parent_session_id") == sid]

    def items(self, sid: str) -> list[dict]:
        return []

    def archive(self, sid: str) -> None:
        self.archived.append(sid)


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> Hub:
    monkeypatch.setattr(omnigent_agent, "workspace_repo", lambda *_: "o/r")
    return Hub(monkeypatch)


def link(sid: str) -> str:
    return f"https://omni.test/c/{sid}"


def reap(og: Fleet, **kw: object) -> str:
    lines, failed = omnigent_agent.reap(og, [SID], **kw)
    assert not failed
    return lines[0]


@pytest.mark.parametrize("first", ["Assigned: @me", "Handover: @me"])
def test_a_session_holding_an_open_issue_claim_is_kept_until_forced(hub: Hub, first: str) -> None:
    og = Fleet(**{"omni.role": "lead"})
    hub.record(7, first, "By: claim", f"Session: {link(SID)}")
    assert "kept (open work with no handover: claim on o/r#7;" in reap(og)
    assert og.archived == []
    assert reap(og, force=True).endswith("archived (idle)")
    assert og.archived == [SID]


@pytest.mark.parametrize("how", ["released", "taken over", "closed", "another's", "none"])
def test_a_claim_handed_off_or_ended_holds_nothing(hub: Hub, how: str) -> None:
    og = Fleet(**{"omni.role": "lead"})
    if how != "none":
        whose = OTHER if how == "another's" else SID
        hub.record(7, "Assigned: @me", "By: claim", f"Session: {link(whose)}")
    if how == "released":
        hub.record(7, "Released: @me", "By: claim")
    if how == "taken over":
        hub.record(7, "Handover: @me", f"From: {link(SID)}", f"Session: {link(OTHER)}")
    if how == "closed":
        hub.closed.add(7)
    assert reap(og).endswith("archived (idle)")


@pytest.mark.parametrize("how", ["body", "owner", "label"])
def test_a_session_holding_an_open_draft_pr_is_kept_until_forced_or_handed_over(
    hub: Hub, how: str
) -> None:
    labels = {"omni.pr": "o/r#12"} if how == "label" else {}
    og = Fleet(**{"omni.role": "lead", **labels})
    body = f"Impl: x · Session: {link(SID)}" if how == "body" else ""
    hub.pulls.append({"number": 12, "draft": True, "body": body})
    if how == "owner":
        hub.record(12, f"Owner: {link(SID)}")
    assert "kept (" in (line := reap(og)) and "o/r#12" in line and og.archived == []
    forced = Fleet(**og.infos[SID]["labels"])
    assert reap(forced, force=True).endswith("archived (idle)")
    hub.record(12, f"Owner: {link(OTHER)}")
    assert reap(og).endswith("archived (idle)")


def test_a_ready_pr_or_another_sessions_draft_holds_nothing(hub: Hub) -> None:
    hub.pulls += [
        {"number": 12, "draft": False, "body": f"Session: {link(SID)}"},
        {"number": 13, "draft": True, "body": f"Session: {link(OTHER)}"},
        {"number": 14, "draft": True, "body": None},
    ]
    assert reap(Fleet(**{"omni.role": "lead"})).endswith("archived (idle)")


def test_unreadable_records_keep_a_lead_and_not_another_session(
    hub: Hub, capsys: pytest.CaptureFixture[str]
) -> None:
    hub.down = True
    assert "were not read (gh: HTTP 502)" in reap(Fleet(**{"omni.role": "lead"}))
    assert reap(Fleet()).endswith("archived (idle)")
    assert "claims and draft PRs not read" in capsys.readouterr().err


def test_more_comments_than_can_be_read_keep_a_lead(hub: Hub, monkeypatch) -> None:
    monkeypatch.setattr(omnigent_agent, "REST_PAGES_MAX", 2)
    for _ in range(200):
        hub.record(3, "hello")
    assert "too many comments" in reap(Fleet(**{"omni.role": "lead"}))


@pytest.mark.parametrize("role", omnigent_agent.TWIN_ROLES)
def test_a_worker_or_verifier_costs_no_read(hub: Hub, role: str) -> None:
    assert reap(Fleet(**{"omni.role": role})).endswith("archived (idle)")
    assert hub.calls == []


def test_one_reap_reads_a_repository_once(hub: Hub) -> None:
    og = Fleet(**{"omni.role": "lead"})
    og.infos[OTHER] = {**og.infos[SID], "created_at": 1_700_000_500}
    hub.record(7, "Assigned: @me", f"Session: {link(OTHER)}")
    lines, _ = omnigent_agent.reap(og, [SID, OTHER])
    assert "archived (idle)" in lines[0] and "claim on o/r#7" in lines[1]
    assert len(hub.calls) == 3  # the comments, the open PRs, the claimed issue
    assert "since=2023-11-14T22:13:20Z" in hub.calls[0]


def test_the_check_is_replaceable_and_a_result_already_taken_is_held_too(hub: Hub) -> None:
    og = Fleet(**{"omni.role": "lead"})
    assert "draft PR x" in reap(og, work=lambda *_: ["draft PR x"])
    hub.record(7, "Assigned: @me", f"Session: {link(SID)}")
    assert "claim on o/r#7" in omnigent_agent.finish_delivered(og, SID)[0]  # a relayed DONE
    assert og.archived == []
