"""portfolio.py: a chief of staff's optional read-only view of the leads (#4290), and how it reads a session's words."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts" / "portfolio.py"
)
spec = importlib.util.spec_from_file_location("portfolio", SCRIPT)
assert spec and spec.loader
portfolio = importlib.util.module_from_spec(spec)
sys.modules["portfolio"] = portfolio
spec.loader.exec_module(portfolio)


def item(role: str, text: str, at: float, iid: str) -> dict:
    kind = "output_text" if role == "assistant" else "input_text"
    return {
        "id": iid,
        "type": "message",
        "role": role,
        "status": "completed",
        "created_at": at,
        "content": [{"type": kind, "text": text}],
    }


class Fake:
    """An Omnigent that answers reads alone: any other call is an attribute it does not have."""

    def __init__(self) -> None:
        self.records: dict[str, dict] = {}
        self.history: dict[str, list[dict]] = {}
        self.down: set[str] = set()
        self.lists_archived = False

    def lead(self, sid: str, text: str = "", at: float = 100, **record: object) -> None:
        self.records[sid] = {"id": sid, "title": f"lead {sid}", "status": "idle", "host_id": "h1"}
        self.records[sid] |= {"labels": {"omni.role": "lead"}, **record}
        self.history[sid] = [item("user", "brief", 1, "u1")]
        if text:
            self.history[sid].append(item("assistant", text, at, f"a{at}"))

    def hosts(self) -> dict[str, str]:
        return {"h1": "box"}

    def info(self, sid: str) -> dict:
        if sid in self.down:
            raise portfolio.OA.Fail(f"GET {sid}: HTTP 503")
        return self.records[sid]

    def items(self, sid: str) -> list[dict]:
        return self.history[sid]

    def children(self, sid: str) -> list[str]:
        return [s for s, r in self.records.items() if r.get("parent_session_id") == sid]

    def call(self, method: str, path: str) -> dict:
        assert method == "GET" and path.startswith("/v1/sessions?kind=default&visibility=mine")
        rows = [r for r in self.records.values() if self.lists_archived or not r.get("archived")]
        return {"data": rows}


CARD = {"elicitation_id": "question_1", "params": {"message": "Which name?"}}
PROMPT = {"elicitation_id": "e1", "params": {"message": "Run rm?"}}


def registry(tmp_path: Path, *sids: str) -> Path:
    path = tmp_path / "leads.registry"
    path.write_text("# leads\n" + "".join(f"{s}=/r/{s}.md\t/r/b.md\tfollow\n" for s in sids))
    return path


def test_the_first_sight_of_a_lead_is_no_event_and_each_change_is_one(tmp_path: Path) -> None:
    og, reg = Fake(), registry(tmp_path, "a")
    og.lead("a", "STILL WORKING: waiting on #12", status="running")
    state, events = portfolio.poll(og, reg, {}, now=1000)
    lead = state["leads"]["a"]
    assert events == [] and (lead["state"], lead["wait"]) == ("running", "#12")
    assert (lead["title"], lead["host"], lead["report"]) == ("lead a", "box", "/r/a.md")
    assert lead["label"] == {"line": "running · waits on #12", "at": "1000"}

    og.lead("a", "DONE: merged #12", at=200)
    state, events = portfolio.poll(og, reg, state, now=1060)
    assert [(e["kind"], e["session"], e["at"]) for e in events] == [("ended", "a", 1060)]
    assert events[0]["line"] == "lead a: turn ended: DONE: merged #12"
    assert state["leads"]["a"]["ending"] == "DONE" and state["attention"] == []

    state, events = portfolio.poll(og, reg, state, now=1120)
    assert events == [] and state["leads"]["a"]["label"]["at"] == "1060"  # unchanged since

    og.lead("a", "DONE: merged #12", at=200, archived=True)
    state, events = portfolio.poll(og, reg, state, now=1180)
    assert [e["kind"] for e in events] == ["archived"]
    assert portfolio.poll(og, reg, state, now=1240)[1] == []  # told once


def test_a_new_turn_of_an_idle_lead_is_an_end_though_no_poll_saw_it_run(tmp_path: Path) -> None:
    og, reg = Fake(), registry(tmp_path, "a")
    og.lead("a", "STILL WORKING: waiting on CI", at=100)
    state, _ = portfolio.poll(og, reg, {}, now=1000)
    og.lead("a", "STILL WORKING: waiting on CI", at=300)
    assert [e["kind"] for e in portfolio.poll(og, reg, state, now=1060)[1]] == ["ended"]


def test_what_waits_on_the_owner_is_attention_and_a_card_keeps_its_first_sight(
    tmp_path: Path,
) -> None:
    og, reg = Fake(), registry(tmp_path, "asks", "carded", "prompted", "failed", "fine")
    og.lead("asks", "USER NEEDED: pick one")
    og.lead("carded", "STILL WORKING: waiting on the owner", pending_elicitations=[CARD])
    og.lead("prompted", "x", pending_elicitations=[PROMPT])
    og.lead("failed", "x", status="failed", last_task_error={"message": "no quota"})
    og.lead("fine", "DONE: merged")
    state, _ = portfolio.poll(og, reg, {}, now=1000)
    assert {a["session"]: a["why"] for a in state["attention"]} == {
        "asks": "it ends USER NEEDED",
        "carded": "a question card is open",
        "prompted": "blocked on a prompt",
    }
    assert all(a["route"] == "owner" for a in state["attention"])
    assert state["leads"]["failed"]["label"]["line"] == "failed: no quota"
    assert state["cards"] == {"carded:question_1": 1000}
    state, _ = portfolio.poll(og, reg, state, now=5000)
    assert state["cards"] == {"carded:question_1": 1000}
    og.lead("carded", "DONE: named")
    assert portfolio.poll(og, reg, state, now=6000)[0]["cards"] == {}


def test_a_lead_that_cannot_be_read_keeps_its_entry_and_the_rest_are_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    og, reg = Fake(), registry(tmp_path, "a", "b")
    og.lead("a", "x", pending_elicitations=[CARD])
    og.lead("b", "x")
    state, _ = portfolio.poll(og, reg, {}, now=1000)
    og.down.add("a")
    og.lead("b", "DONE: b", at=200)
    after, events = portfolio.poll(og, reg, state, now=1060)
    assert after["leads"]["a"] == state["leads"]["a"] and after["cards"] == state["cards"]
    assert [e["session"] for e in events] == ["b"]
    assert "a: not read: GET a: HTTP 503" in capsys.readouterr().err


def test_adopt_shows_a_lead_no_registry_names_until_its_end_is_told(tmp_path: Path) -> None:
    og, reg = Fake(), registry(tmp_path, "a")
    (tmp_path / "app-leads.registry").write_text("managed=/r/m.md\tfollow\n")
    for sid in ("a", "loose", "managed"):
        og.lead(sid, "x")
    og.lead("worker", "x", labels={"omni.role": "worker"})
    assert set(portfolio.poll(og, reg, {}, now=1000)[0]["leads"]) == {"a"}
    state, _ = portfolio.poll(og, reg, {}, adopt=True, now=1000)
    assert set(state["leads"]) == {"a", "loose"}
    og.lead("loose", "x", archived=True)  # out of the listing, read once more
    state, events = portfolio.poll(og, reg, state, adopt=True, now=1060)
    assert [(e["kind"], e["session"]) for e in events] == [("archived", "loose")]
    assert set(portfolio.poll(og, reg, state, adopt=True, now=1120)[0]["leads"]) == {"a"}


def test_adopt_leaves_an_archived_lead_out_though_the_server_lists_it(tmp_path: Path) -> None:
    og, reg = Fake(), registry(tmp_path)
    og.lists_archived = True
    og.lead("live", "x")
    og.lead("gone", "x", archived=True)
    assert portfolio.adopted(og, reg) == ["live"]


HOURS = 3600.0
WAITS = "STILL WORKING: waiting on #12"


def test_a_lead_idle_two_hours_on_one_wait_is_flagged_once(tmp_path: Path) -> None:
    og, reg = Fake(), registry(tmp_path, "a")
    og.lead("a", WAITS, at=100)
    state, _ = portfolio.poll(og, reg, {}, now=100 + 2 * HOURS - 1)
    assert state["attention"] == []
    state, events = portfolio.poll(og, reg, state, now=100 + 2 * HOURS)
    assert [e["kind"] for e in events] == ["quiet"] and "quiet 2 h on one wait" in events[0]["line"]
    assert [(a["route"], a["why"]) for a in state["attention"]] == [
        ("act", "quiet 2 h on one wait")
    ]
    state, events = portfolio.poll(og, reg, state, now=100 + 3 * HOURS)
    assert events == [] and len(state["attention"]) == 1  # still listed, told once


@pytest.mark.parametrize("how", ["done", "no state", "card", "running", "child", "timer"])
def test_a_lead_that_ended_or_whose_wait_is_live_is_not_quiet(tmp_path: Path, how: str) -> None:
    og, reg = Fake(), registry(tmp_path, "a")
    text = {
        "done": "DONE: x",
        "no state": "on it",
        "timer": "STILL WORKING: waiting until 2099-01-01T00:00Z",
    }.get(how, WAITS)
    record: dict = {"card": {"pending_elicitations": [CARD]}, "running": {"status": "running"}}
    og.lead("a", text, at=100, **record.get(how, {}))
    if how == "child":
        og.lead("kid", "x", status="running", parent_session_id="a")
    state, _ = portfolio.poll(og, reg, {}, now=100 + 5 * HOURS)
    assert not [a for a in state["attention"] if a["route"] == "act"]


def test_once_writes_both_files_and_a_restart_tells_nothing_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og, reg = Fake(), registry(tmp_path, "a")
    og.lead("a", "x", status="running")
    monkeypatch.setattr(portfolio.OA, "Omnigent", lambda server: og)
    run = lambda: portfolio.main(["--registry", str(reg), "--once"])
    assert run() == 0
    saved = json.loads((tmp_path / "leads.state.json").read_text())
    assert saved["schema"] == "cos-state/1" and saved["leads"]["a"]["state"] == "running"
    assert not (tmp_path / "leads.events.jsonl").exists()
    og.lead("a", "DONE: x", at=200)
    assert run() == 0 and run() == 0
    lines = (tmp_path / "leads.events.jsonl").read_text().splitlines()
    assert [json.loads(x)["kind"] for x in lines] == ["ended"]
    assert reg.read_text().startswith("# leads")  # the registry is its keeper's


def test_a_state_file_the_retired_supervisor_wrote_starts_with_no_flood_of_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og, reg = Fake(), registry(tmp_path, "a")
    og.lead("a", "DONE: x")
    old = {"a": {"title": "lead a", "state": "idle", "progress_at": 5}}  # no `turn`
    (tmp_path / "leads.state.json").write_text(
        json.dumps({"schema": "cos-state/1", "leads": old, "cards": {"a:question_1": None}})
    )
    monkeypatch.setattr(portfolio.OA, "Omnigent", lambda server: og)
    assert portfolio.main(["--registry", str(reg), "--once"]) == 0
    assert not (tmp_path / "leads.events.jsonl").exists()


def test_an_omnigent_that_is_down_leaves_the_state_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def down(server: str) -> None:
        raise portfolio.OA.Fail("GET /v1/hosts: HTTP 502")

    monkeypatch.setattr(portfolio.OA, "Omnigent", down)
    reg = registry(tmp_path, "a")
    assert portfolio.main(["--registry", str(reg), "--once"]) == 1
    assert "not polled: GET /v1/hosts: HTTP 502" in capsys.readouterr().err
    assert not (tmp_path / "leads.state.json").exists()


@pytest.mark.parametrize(
    ("text", "at", "wait"),
    [
        ("STILL WORKING: waiting until 2026-10-21T23:17Z", None, "until 2026-10-21T23:17Z"),
        ("PARKED: later", None, "parked"),
        ("> STILL WORKING: waiting on CI", None, "unknown"),  # quoted, no state of its own
        (f"STILL WORKING: waiting on card question_{'a' * 32}", None, f"card question_{'a' * 32}"),
        ("STILL WORKING: on it\nWaits: #12", None, "unknown"),  # the retired trailer is no form
    ],
)
def test_a_timed_parked_or_quoted_wait(text: str, at: float | None, wait: str) -> None:
    assert portfolio.wait_of(text, at) == wait


@pytest.mark.parametrize(
    "answer",
    ["route: none", '{"route": "approve"}', '["none"]', "", FileNotFoundError("claude")],
)
def test_a_model_answer_that_names_no_route_is_unsure(
    monkeypatch: pytest.MonkeyPatch, answer: object
) -> None:
    real = subprocess.run

    def run(cmd: list[str], **kw: object) -> subprocess.CompletedProcess:
        if cmd[0] != "claude":  # the checkout lookup the loop config's read makes
            return real(cmd, **kw)
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(cmd, 0, answer, "")

    monkeypatch.setattr(portfolio.subprocess, "run", run)
    route, why = portfolio.triage("an event", "", "{decisions}")
    assert route == "unsure" and why


def test_a_background_task_id_is_a_named_wait() -> None:
    """`b` and 8 lowercase letters and digits, one a digit at least, opening the wait or after "on"/"for"."""
    assert portfolio.wait_of("STILL WORKING bz3jp5aod") == "bz3jp5aod"
    assert portfolio.wait_of("STILL WORKING bz3jp5aod: the queue runs for #12") == "bz3jp5aod"
    assert portfolio.wait_of("STILL WORKING: waiting on bz3jp5aod") == "bz3jp5aod"
    assert portfolio.wait_of("STILL WORKING: on it") == "unknown"
    assert portfolio.wait_of("STILL WORKING backports") == "unknown"
    # ten characters: no task id
    assert portfolio.wait_of("STILL WORKING on bz3jp5aodx") == "unknown"


def test_a_child_s_session_id_is_a_named_wait() -> None:
    sid = "ef38cdf6" + "0" * 24
    assert portfolio.wait_of("STILL WORKING: waiting on ef38cdf6 (s1806-r3: round 2)") == "ef38cdf6"
    assert portfolio.wait_of(f"STILL WORKING on {sid}") == sid
    assert portfolio.wait_of("STILL WORKING: on deadbeefcafe-ish things") == "unknown"


@pytest.mark.parametrize(
    ("text", "wait"),
    [
        ("STILL WORKING: waiting on deployment", "deployment"),
        ("STILL WORKING: the gate waits for the database", "database"),
        ("STILL WORKING: waiting on the verifier", "verifier"),  # a wait word still wins
        ("STILL WORKING: on it", "unknown"),  # a bare "on" names nothing
        ("STILL WORKING: waiting on ef38cdf6 (s1806-r3)", "ef38cdf6"),  # a child's session id
        ("STILL WORKING: verifier pass 2 on 188a4278", "verifier"),  # a commit is not the wait
        ("STILL WORKING: worker fixing R3 on 68cafc1a", "worker"),
        ("STILL WORKING: rebased on 188a4278 and running the gate", "unknown"),
        ("STILL WORKING: waiting on it", "unknown"),
    ],
)
def test_a_wait_named_after_waiting_on_or_for_is_that_wait(text: str, wait: str) -> None:
    assert portfolio.wait_of(text) == wait


def test_a_pr_or_issue_reference_after_waiting_on_is_a_named_wait() -> None:
    """`#N`, `owner/repo#N`, or either as a markdown link's text: the wait is that reference."""
    wait_of = portfolio.wait_of
    assert wait_of("STILL WORKING: waiting on #916 and #908") == "#916"
    assert wait_of("STILL WORKING: waiting on [#916](https://github.com/o/r/pull/916)") == "#916"
    assert wait_of("STILL WORKING: waiting on [owner/repo#12](url)") == "owner/repo#12"
    assert wait_of("STILL WORKING: this waits for owner/repo#12") == "owner/repo#12"
    assert (
        wait_of("STILL WORKING: waiting on the/repo#12") == "the/repo#12"
    )  # an owner named like a pronoun
    assert wait_of("STILL WORKING: on it") == "unknown"


def test_standing_decisions_are_their_section_else_the_whole_file_else_none(
    tmp_path: Path,
) -> None:
    board = tmp_path / "board.md"
    board.write_text("# Board\n## Standing decisions (owner's)\n- merge on green\n## Next\nx\n")
    assert portfolio.standing(board) == "- merge on green"
    board.write_text("- approve reversible progress\n")
    assert portfolio.standing(board) == "- approve reversible progress"
    assert portfolio.standing(None) == "" == portfolio.standing(tmp_path / "gone.md")


def test_a_project_managers_board_adds_the_root_boards_standing_decisions(tmp_path: Path) -> None:
    (tmp_path / "board.md").write_text("## Standing decisions\n- merge on green\n## Next\nx\n")
    node = tmp_path / "projects" / "app"
    node.mkdir(parents=True)
    (node / "board.md").write_text("## Standing decisions (app only)\n- ship nightly\n")
    assert portfolio.standing(node / "board.md") == "- merge on green\n\n- ship nightly"
    assert portfolio.standing(tmp_path / "board.md") == "- merge on green"  # the root alone
    (node / "board.md").unlink()  # its own unread: the root's still apply
    assert portfolio.standing(node / "board.md") == "- merge on green"
    (node / "notes.md").write_text("- local\n")  # another file there is not a manager's board
    assert portfolio.standing(node / "notes.md") == "- local"


def test_a_failed_small_model_call_names_what_it_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    said = "API Error: Claude's response exceeded the 1000 output token maximum."
    monkeypatch.setattr(
        portfolio.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, said + "\n", ""),
    )
    assert portfolio.triage("an event", "", "{decisions}") == (
        "unsure",
        f"small model: exit 1: {said}",
    )
    monkeypatch.setattr(
        portfolio.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 2, "", ""),
    )
    assert portfolio.triage("an event", "", "{decisions}") == ("unsure", "small model: exit 2")
