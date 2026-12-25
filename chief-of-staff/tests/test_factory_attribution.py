"""factory.py: a project manager's session shows its own repo, and cards sort by the time the server gives them."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
NOW = 1_700_000_000.0
CONFIG = """server: https://a.invalid
board: boards/root.md
managers:
  - {scope: [o/app], registry: a.registry, board: projects/node-a/board.md, session: pm-a}
  - {scope: [old/lib, o/app], registry: b.registry, board: projects/node-b/board.md}
  - {scope: [acme], registry: c.registry, board: projects/node-c/board.md}
  - {scope: [app], registry: d.registry, board: boards/d.md, session: pm-d}
  - {scope: [app], registry: e.registry, board: projects/both/e.md}
  - {scope: [lib], registry: f.registry, board: projects/both/f.md}
  - {scope: [], registry: g.registry, board: projects/node-g/board.md}
dashboard:
  repos: {o/app: App, o/lib: Lib, o/cos: chief-of-staff}
  aliases: {old/lib: o/lib}
  projects: {p-cos: chief-of-staff}
  redact: [acme]
"""


@pytest.fixture
def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sys.path.insert(0, str(SCRIPTS))
    import cos_values
    import factory as module

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    (tmp_path / "cos.yml").write_text(CONFIG)
    module.configure(cos_values.load(home=tmp_path))
    return module


@pytest.mark.parametrize(
    "sid, folder, repo",
    [
        ("s", "projects/node-a", "App"),
        ("s", "projects/node-a/", "App"),
        ("pm-a", "elsewhere", "App"),  # its `session`, wherever it runs
        ("s", "projects/node-b", "Lib"),  # an older name, and the first repo of its scope
        ("s", "projects/node-c", "[private]"),  # a repo off the page keeps the setup's redaction
        ("pm-d", "boards", "App"),
        ("s", "boards", "chief-of-staff"),  # beside the root board: no manager's own folder
        ("s", "projects/both", "chief-of-staff"),  # two managers' folder
        ("s", "projects/node-g", "chief-of-staff"),  # a manager with no repo
        ("s", "", "chief-of-staff"),  # the chief of staff's own session
    ],
)
def test_a_managers_session_shows_its_own_repo(
    tmp_path: Path, factory, sid: str, folder: str, repo: str
) -> None:
    session = {"id": sid, "project_id": "p-cos", "workspace": f"{tmp_path}/{folder}"}
    assert factory.repo_of(session) == repo


def test_a_session_with_no_workspace_is_no_managers(factory) -> None:
    assert factory.repo_of({"id": "s", "workspace": None}) is None


def card(eid: str, **k: object) -> dict:
    question = {"question": f"{eid}?", "options": [{"label": "Yes"}]}
    return {
        "elicitation_id": f"question_{eid}",
        "params": {"ask_user_question": {"questions": [question]}},
        **k,
    }


class Server:
    """One manager session with these cards open; the session was last active long before any of them."""

    def __init__(self, workspace: Path, cards: list[dict]) -> None:
        self.cards, self.row = (
            cards,
            {
                "id": "s1",
                "title": "PM",
                "status": "idle",
                "project_id": "p-cos",
                "workspace": str(workspace),
                "updated_at": NOW - 9000,
                "pending_elicitations_count": len(cards),
            },
        )

    def call(self, method: str, path: str) -> dict:
        return {"hosts": []} if path == "/v1/hosts" else {"data": [self.row]}

    def info(self, sid: str) -> dict:
        return {**self.row, "pending_elicitations": self.cards}


def rows(factory, tmp_path: Path, cards: list[dict]) -> list[dict]:
    og = Server(tmp_path / "projects/node-a", cards)
    _, found, _, _ = factory.collect_omnigent(og, lambda e: "", NOW)
    asks, _ = factory.factory_asks.card_asks(found, og, NOW, False)
    return factory.build_action_queue(found, [], asks, [], {})["asks"]


def test_one_sessions_cards_sort_longest_waiting_first_and_unknown_times_last(
    tmp_path: Path, factory
) -> None:
    cards = [
        card("none"),
        card("bad", created_at="soon"),
        card("new", created_at=NOW - 60),
        card("iso", created_at="2023-11-14T21:00:00Z"),
        card("old", created_at=NOW - 8000),
    ]
    got = [(r["id"], r["created_at"], r["repo"]) for r in rows(factory, tmp_path, cards)]
    assert got == [
        ("question_old", NOW - 8000, "App"),
        ("question_iso", factory.ts("2023-11-14T21:00:00Z"), "App"),
        ("question_new", NOW - 60, "App"),
        ("question_none", None, "App"),
        ("question_bad", None, "App"),
    ]


def test_a_card_with_no_time_still_needs_the_owner(factory) -> None:
    live = {"id": "s1", "link": "l", "title": "t", "repo": "App", "role": "lead", "status": "idle"}
    live |= {"items": [], "updated": NOW, "created": NOW, "line": "", "mine": True, "cards": 1}
    live |= {"keep": False, "direct": True, "initiative": None, "progress_label": None}
    live |= {"paused_ending": False, "scheduled": False, "parent": None}

    def asked(*times: float | None) -> list[tuple]:
        asks = [
            {"ref": "session", "session": "s1", "urgency": "normal", "created_at": t} for t in times
        ]
        work, _ = factory.partition_work([], [], [live], asks, NOW)
        return [(r["state"], r["asks"], r["asked_at"]) for r in work["main"]]

    assert asked(None) == [("needs_you", 1, None)]
    assert asked(None, NOW - 90) == [("needs_you", 2, NOW - 90)]


def test_the_page_says_an_unknown_time_is_unknown() -> None:
    page = (SCRIPTS / "factory.html").read_text()
    assert 't ? ago(t) : "time unknown"' in page
    assert "opened(x.created_at)" in page and "opened(p.created_at)" in page
