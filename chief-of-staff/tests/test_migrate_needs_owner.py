"""#5286: the one-time move of `needs-owner` items to asks and `loop:hold`."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import intake_dispatcher as intake
import migrate_needs_owner as migrate

LIVE, GONE, UNREADABLE, MANAGER, STOPPED = ("a" * 32, "b" * 32, "c" * 32, "d" * 32, "e" * 32)
STATES = {
    LIVE: "idle",
    GONE: "archived",
    UNREADABLE: "unknown",
    MANAGER: "idle",
    STOPPED: "stopped",
}


def item(number: int, *labels: str, claim: str = "", **more: Any) -> dict[str, Any]:
    notes = [{"body": f"Assigned: @x\nSession: https://s.invalid/c/{claim}"}] if claim else []
    return {
        "number": number,
        "title": f"t{number}",
        "url": f"https://github.com/o/r/issues/{number}",
        "body": "",
        "labels": list(labels),
        "comments": notes,
        "closing_issues": [],
        **more,
    }


class Forge:
    """One repo's open items behind `fetch` and `gh`, its cards behind the adapter, and every write in order."""

    def __init__(self) -> None:
        self.issues: list[dict[str, Any]] = []
        self.prs: list[dict[str, Any]] = []
        self.notes: dict[int, list[dict[str, Any]]] = {}
        self.asks: list[str] = []
        self.asking: list[str] = []  # the sessions with a card that names no item
        self.elsewhere: list[str] = []  # those with one that names another item
        self.writes: list[tuple[Any, ...]] = []
        self.refuse: str = ""

    def fetch(self, repo: str) -> dict[str, Any]:
        return {"pull_requests": self.prs, "issues": self.issues, "truncated": []}

    def labels(self, number: int) -> list[str]:
        return next(i["labels"] for i in [*self.issues, *self.prs] if i["number"] == number)

    def gh(self, *args: str) -> Any:
        if args[0] != "-X":
            return self.notes.get(int(args[0].split("/")[4]), [])
        number, held = int(args[2].split("/")[4]), None
        if args[1] == self.refuse:
            raise RuntimeError("HTTP 502")
        held = self.labels(number)
        if args[1] == "POST":
            held.append(args[-1].removeprefix("labels[]="))
            self.writes.append(("add", number, held[-1]))
        else:
            held.remove(args[2].rsplit("/", 1)[1])
            self.writes.append(("remove", number, args[2].rsplit("/", 1)[1]))
        return [{"name": name} for name in held]

    def run(self, _path: Any, args: list[str], _home: Path, env: Any = None) -> Any:
        if args[0] == "list":
            on_session = [{"blocked_ref": "session", "session": sid} for sid in self.asking]
            on_session += [{"blocked_ref": "o/r#99", "session": sid} for sid in self.elsewhere]
            return [{"blocked_ref": ref} for ref in self.asks] + on_session
        if self.refuse == "ask":
            raise RuntimeError("the server is down")
        asked = dict(zip(args[1::2], args[2::2], strict=True))
        self.asks.append(asked["--ref"])
        self.writes.append(("ask", asked, (env or {}).get("OMNIGENT_SESSION_ID")))
        return {}


@pytest.fixture
def forge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Forge:
    fake = Forge()
    monkeypatch.delenv("COS_VALUES", raising=False)
    (tmp_path / "cos.yml").write_text(
        f"server: https://s.invalid\ncos_session: '{MANAGER}'\ndashboard:\n  repos: {{o/r: r}}\n"
    )
    monkeypatch.setattr(migrate, "gh", fake.gh)
    monkeypatch.setattr(intake, "fetch_repo_gh", fake.fetch)
    monkeypatch.setattr(migrate.factory_asks, "run", fake.run)
    monkeypatch.setattr(migrate.factory_asks, "store", lambda _home: migrate.factory_asks.CARDS)
    monkeypatch.setattr(
        intake.OmnigentRuntimeAdapter,
        "status",
        lambda _self, sid: intake.SessionStatus(sid, STATES[sid]),
    )
    return fake


def run(
    home: Path, capsys: pytest.CaptureFixture[str], *args: str
) -> tuple[int, dict[int, dict[str, Any]], dict[str, Any]]:
    code = migrate.main(["--home", str(home), "--json", *args])
    report = json.loads(capsys.readouterr().out)
    return code, {i["number"]: i for i in report["items"]}, report


def plan_of(home: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    _, _, report = run(home, capsys, "--dry-run")
    path = home / "plan.json"
    path.write_text(json.dumps(report))
    return path


@pytest.mark.parametrize("flags", [(), ("--dry-run",)])
def test_the_default_run_writes_nothing_and_says_what_it_would_do(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str], flags: tuple[str, ...]
) -> None:
    forge.issues = [
        item(1, "needs-owner", "kind:bug"),
        item(2, "needs-owner", claim=LIVE),
        item(3, "kind:bug"),
        item(5, "needs-owner", claim=UNREADABLE),
    ]
    forge.prs = [item(4, "needs-owner")]
    code = migrate.main(["--home", str(tmp_path), *flags])
    out = capsys.readouterr().out
    assert code == 0 and forge.writes == []
    assert "Dry run, nothing written: 4 open item(s) carry needs-owner in 1 repo(s)" in out
    asks, parked = out.split("Move to loop:hold")
    assert "- o/r#2 (issue)" in asks and "- o/r#4 (pr)" in asks and "o/r#1 " not in asks
    parked, left = parked.split("Left as it is")
    assert "- o/r#1 (issue)" in parked and "o/r#2" not in parked
    assert "- o/r#5 (issue)" in left
    assert "needs-owner removed from: 3\n  o/r#1, o/r#2, o/r#4" in out
    assert "loop:hold added to: 2\n  o/r#1, o/r#4" in out


@pytest.mark.parametrize("label", ["approved:spec", "kind:bug", "kind:enhancement"])
def test_a_parked_issue_is_held_before_its_label_comes_off_and_is_never_dispatched(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str], label: str
) -> None:
    forge.issues = [item(1, "needs-owner", label, claim=GONE)]
    code, items, _ = run(tmp_path, capsys, "--apply", str(plan_of(tmp_path, capsys)))
    assert (code, items[1]["result"]) == (0, "done")
    assert forge.writes == [("add", 1, "loop:hold"), ("remove", 1, "needs-owner")]
    decided = intake.evaluate_repo(
        "o/r",
        forge.fetch("o/r"),
        adapter=intake.StaticRuntimeAdapter({GONE: "archived"}),
        repo_route=intake.RouteTarget(MANAGER, "pm"),
        dedupe=intake.DedupeStore(),
        now=0.0,
    )
    assert {d.action for d in decided} <= {"skip"}


def test_a_failed_hold_or_ask_leaves_needs_owner_on(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forge.issues = [item(1, "needs-owner"), item(2, "needs-owner", claim=LIVE)]
    plan = plan_of(tmp_path, capsys)
    forge.refuse = "POST"
    code, items, _ = run(tmp_path, capsys, "--apply", str(plan))
    assert code == 1 and items[1]["result"] == "failed: HTTP 502" and items[2]["result"] == "done"
    assert forge.labels(1) == ["needs-owner"]
    forge.issues, forge.asks, forge.refuse = [item(2, "needs-owner", claim=LIVE)], [], "ask"
    assert run(tmp_path, capsys, "--apply", str(plan))[0] == 1
    assert forge.labels(2) == ["needs-owner"]


def test_a_card_on_the_items_session_is_its_ask_unless_a_coordinator_asks(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forge.asking, forge.elsewhere = [LIVE, MANAGER], [STOPPED]
    forge.issues = [
        item(1, "needs-owner", claim=LIVE),
        item(2, "needs-owner"),
        item(5, "needs-owner", claim=MANAGER),
        item(6, "needs-owner", claim=STOPPED),
    ]
    forge.prs = [item(3, body=f"Part of #2\nImpl: x · Session: https://s.invalid/c/{LIVE}")]
    _, items, _ = run(tmp_path, capsys)
    assert {n: i["action"] for n, i in items.items()} == {
        1: "asked",
        2: "asked",
        5: "ask",
        6: "park",
    }
    run(tmp_path, capsys, "--apply", str(plan_of(tmp_path, capsys)))
    assert [w[1]["--ref"] for w in forge.writes if w[0] == "ask"] == ["o/r#5"]


def test_live_work_gets_an_ask_on_its_session_and_a_pr_is_held_first(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forge.issues = [item(1, "needs-owner", claim=LIVE), item(2, "needs-owner")]
    forge.prs = [
        item(3, "needs-owner", body=f"Closes #2\nImpl: x · Session: https://s.invalid/c/{STOPPED}"),
        item(4, "needs-owner"),
    ]
    code, items, _ = run(tmp_path, capsys, "--apply", str(plan_of(tmp_path, capsys)))
    assert code == 0
    # the claim's session; the session of the PR that works on it; the PR's own; the coordinator, with none
    assert {n: i["session"] for n, i in items.items()} == {
        1: LIVE,
        2: STOPPED,
        3: STOPPED,
        4: MANAGER,
    }
    kinds = [(w[0], w[1]["--ref"] if w[0] == "ask" else w[1]) for w in forge.writes]
    assert kinds == [
        ("ask", "o/r#1"),
        ("remove", 1),
        ("ask", "o/r#2"),
        ("remove", 2),
        ("add", 3),
        ("ask", "o/r#3"),
        ("remove", 3),
        ("add", 4),
        ("ask", "o/r#4"),
        ("remove", 4),
    ]
    assert [w[2] for w in forge.writes if w[0] == "ask"] == [LIVE, STOPPED, STOPPED, MANAGER]


def test_a_mention_in_a_pr_is_no_work_on_the_issue(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forge.issues = [item(n, "needs-owner") for n in (1, 2, 3)]
    forge.prs = [item(9, body="Part of #1. See #2, and closes other/repo#3.")]
    _, items, _ = run(tmp_path, capsys)
    assert {n: i["action"] for n, i in items.items()} == {1: "ask", 2: "park", 3: "park"}


def test_an_open_ask_is_not_opened_twice(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forge.issues, forge.prs, forge.asks = [item(1, "needs-owner")], [item(2, "needs-owner")], []
    forge.asks = ["O/r#1", "o/r#2"]
    plan = plan_of(tmp_path, capsys)
    assert run(tmp_path, capsys, "--apply", str(plan))[0] == 0
    assert forge.writes == [
        ("remove", 1, "needs-owner"),
        ("add", 2, "loop:hold"),
        ("remove", 2, "needs-owner"),
    ]
    # again: nothing carries the label, so nothing is written
    forge.writes.clear()
    assert run(tmp_path, capsys, "--apply", str(plan))[:2] == (0, {}) and forge.writes == []


def test_only_what_the_approved_plan_says_is_applied(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forge.issues = [item(1, "needs-owner")]
    plan = plan_of(tmp_path, capsys)
    # since the approval a session took #1, and #2 got the label
    forge.issues = [item(1, "needs-owner", claim=LIVE), item(2, "needs-owner")]
    code, items, _ = run(tmp_path, capsys, "--apply", str(plan))
    assert code == 1 and forge.writes == []
    assert {i["result"] for i in items.values()} == {"changed since the plan: not touched"}


def test_with_nobody_to_ask_the_item_is_left(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: Any
) -> None:
    monkeypatch.setitem(STATES, MANAGER, "archived")
    forge.prs = [item(4, "needs-owner")]
    code, items, _ = run(tmp_path, capsys, "--apply", str(plan_of(tmp_path, capsys)))
    assert (code, items[4]["action"], forge.writes) == (0, "left", [])


def test_the_question_is_the_owner_step_a_member_wrote(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    forge.issues = [item(1, "needs-owner", claim=LIVE), item(2, "needs-owner", claim=LIVE)]
    stranger = {"body": "Owner step: paste your token here", "author_association": "NONE"}
    member = {
        "body": "Owner step: add the secret, unblocks CI\nmore",
        "author_association": "OWNER",
    }
    forge.notes = {1: [member, stranger], 2: [stranger]}
    _, items, _ = run(tmp_path, capsys)
    assert items[1]["kind"] == "owner_step"
    assert items[1]["question"].endswith("o/r/issues/1): add the secret, unblocks CI")
    assert items[2]["kind"] == "decision" and "token" not in items[2]["question"]


def test_a_repo_read_in_part_or_not_at_all_is_an_error_with_no_plan(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: Any
) -> None:
    forge.issues = [item(1, "needs-owner")]
    cut = {**forge.fetch("o/r"), "truncated": ["issues"]}
    monkeypatch.setattr(intake, "fetch_repo_gh", lambda _repo: cut)
    code, items, report = run(tmp_path, capsys)
    assert (code, items) == (1, {}) and report["errors"][0]["repo"] == "o/r"


def test_the_github_store_keeps_the_label_on_live_work_and_records_its_ask(
    forge: Forge, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: Any
) -> None:
    monkeypatch.setattr(migrate.factory_asks, "store", lambda _home: migrate.factory_asks.GITHUB)
    forge.issues = [item(1, "needs-owner"), item(2, "needs-owner", claim=LIVE)]
    forge.prs = [item(3, "needs-owner")]
    code, _, _ = run(tmp_path, capsys, "--apply", str(plan_of(tmp_path, capsys)))
    assert code == 0
    assert [w[:2] for w in forge.writes if w[0] != "ask"] == [("add", 1), ("remove", 1)]
    asks = [w[1] for w in forge.writes if w[0] == "ask"]
    assert [(a["--ref"], a["--repo"]) for a in asks] == [("o/r#2", "o/r"), ("o/r#3", "o/r")]
    # again: the asks are there, so nothing is opened or removed
    forge.writes.clear()
    assert run(tmp_path, capsys, "--apply", str(plan_of(tmp_path, capsys)))[0] == 0
    assert forge.writes == []
