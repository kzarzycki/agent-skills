"""#5039: a session that still holds open work, an issue claim or a draft PR, is not archived."""

import json

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent
READS_OPEN_WORK = True
SID, OTHER = "a" * 32, "b" * 32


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


@pytest.mark.parametrize("role", omnigent_agent.roles_with("one-per-pr"))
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
