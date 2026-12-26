"""#5285: the Omnigent store of `ask.py`: `selected`, and `open`, `close`, `list` and `check` on question cards."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "omnigent/skills/omnigent-agents/scripts/ask_store_adapter.py"
ME = "a" * 32


def load() -> Any:
    spec = importlib.util.spec_from_file_location("ask_store_adapter_under_test", ADAPTER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def card(eid: str, ask: dict | None = None, **params: Any) -> dict:
    body = {
        "questions": [{"question": "Ship it?", "header": "Ship"}],
        **({"ask": ask} if ask else {}),
    }
    return {
        "elicitation_id": eid,
        "params": {"policy_name": "sys_ask_user_question", "ask_user_question": body, **params},
    }


class Server:
    """The session list, snapshots, the question post and the card resolve."""

    def __init__(self) -> None:
        self.cards: dict[str, list[dict]] = {ME: []}
        self.resolved: list[tuple[str, str, str]] = []
        self.posted: list[dict] = []

    def call(self, method: str, path: str, body: Any = None) -> dict:
        if method == "GET":
            return {
                "data": [
                    {"id": sid, "pending_elicitations_count": len(cards)}
                    for sid, cards in self.cards.items()
                ]
            }
        assert path == f"/v1/sessions/{ME}/questions"
        self.posted.append(body)
        eid = f"question_{len(self.posted)}"
        self.cards[ME].append(card(eid, body["ask"]))
        return {"question_id": eid, "status": "waiting"}

    def info(self, sid: str) -> dict:
        return {"pending_elicitations": self.cards[sid]}

    def resolve(self, sid: str, eid: str, action: str, content: Any = None) -> None:
        self.resolved.append((sid, eid, action))
        for cards in self.cards.values():
            cards[:] = [c for c in cards if c["elicitation_id"] != eid]


@pytest.fixture
def adapter(monkeypatch: pytest.MonkeyPatch) -> Any:
    module = load()
    server = Server()
    monkeypatch.setattr(module, "client", lambda: server)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    module.server = server
    return module


def run(adapter: Any, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, Any]:
    code = adapter.main(list(argv))
    out = capsys.readouterr().out
    return code, json.loads(out) if out else None


@pytest.mark.parametrize(
    "config, code", [("backend: omnigent\n", 0), ("backend: native\n", 10), ("", 10)]
)
def test_selected_follows_the_loop_configs_backend(tmp_path: Path, config: str, code: int) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path / "work")], check=True)
    (tmp_path / "work/.agents").mkdir()
    (tmp_path / "work/.agents/loop.yml").write_text(config)
    said = subprocess.run(
        [sys.executable, str(ADAPTER), "selected"],
        cwd=tmp_path / "work",
        env={**os.environ, "HOME": str(tmp_path / "home")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert said.returncode == code, said.stderr


@pytest.mark.parametrize(
    ("extra_env", "make_config", "loop_yml", "code"),
    [
        ({"OMNIGENT_SESSION_ID": ME}, False, "", 0),
        ({"OMNIGENT_RUNNER_PRIMARY_SESSION_ID": ME}, False, "", 0),
        ({"OMNIGENT_SERVER": "http://localhost:6767"}, False, "", 0),
        ({}, True, "", 0),
        ({"OMNIGENT_SESSION_ID": ME}, True, "backend: native\n", 10),
        ({"OMNIGENT_SERVER": "http://localhost:6767"}, True, "backend: herdr-link\n", 10),
    ],
)
def test_selected_detects_active_omnigent_when_backend_unset(
    tmp_path: Path,
    extra_env: dict[str, str],
    make_config: bool,
    loop_yml: str,
    code: int,
) -> None:
    work = tmp_path / "work"
    home = tmp_path / "home"
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    (work / ".agents").mkdir()
    (work / ".agents/loop.yml").write_text(loop_yml)
    if make_config:
        (home / ".omnigent").mkdir(parents=True)
        (home / ".omnigent/config.yaml").write_text("server: http://localhost:6767\n")
    said = subprocess.run(
        [sys.executable, str(ADAPTER), "selected"],
        cwd=work,
        env={**os.environ, "HOME": str(home), **extra_env},
        capture_output=True,
        text=True,
        check=False,
    )
    assert said.returncode == code, said.stderr


def test_open_posts_a_card_with_the_ask_and_list_reads_it_back(adapter: Any, capsys) -> None:
    code, opened = run(
        adapter, capsys, "open", "--kind", "owner_step", "--ref", "o/r#941",
        "--urgency", "urgent", "--done-check", "github_secret:TOKEN", "--question", "Set it?",
    )  # fmt: skip
    assert code == 0 and opened["id"] == "question_1"
    assert adapter.server.posted[0]["ask"] == {
        "kind": "owner_step",
        "blocked_ref": "o/r#941",
        "urgency": "urgent",
        "done_check": "github_secret:TOKEN",
    }
    code, [found] = run(adapter, capsys, "list", "--ref", "o/r#941")
    assert (found["id"], found["kind"], found["session"]) == ("question_1", "owner_step", ME)


def test_a_card_without_metadata_is_a_decision_and_an_ancestors_copy_counts_once(
    adapter: Any, capsys
) -> None:
    child = "b" * 32
    adapter.server.cards[ME] = [card("question_x", target_session_id=child)]
    adapter.server.cards[child] = [card("question_x")]
    adapter.server.cards[ME].append({"elicitation_id": "approval_1", "params": {}})
    _, [found] = run(adapter, capsys, "list")
    assert (found["kind"], found["blocked_ref"], found["session"]) == ("decision", "session", child)


def test_close_withdraws_the_card_and_never_answers_it(adapter: Any, capsys) -> None:
    adapter.server.cards[ME] = [card("question_x", {"kind": "approval", "blocked_ref": "o/r#1"})]
    code, closed = run(adapter, capsys, "close", "question_x", "--note", "said in chat")
    assert (code, closed["note"]) == (0, "said in chat")
    assert adapter.server.resolved == [(ME, "question_x", "cancel")]
    assert run(adapter, capsys, "list") == (0, [])


def test_check_closes_what_github_shows_over_and_exits_3_while_one_waits(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter.server.cards[ME] = [
        card("question_done", {"kind": "owner_step", "blocked_ref": "o/r#1"}),
        card("question_open", {"kind": "owner_step", "blocked_ref": "o/r#2"}),
    ]
    monkeypatch.setattr(
        adapter, "why_over", lambda a: "set" if a["id"] == "question_done" else None
    )
    code, said = run(adapter, capsys, "check")
    assert code == 3
    assert [a["id"] for a in said["closed"]] == ["question_done"]
    assert [a["id"] for a in said["open"]] == ["question_open"]
    assert adapter.server.resolved == [(ME, "question_done", "cancel")]


def test_open_outside_a_session_is_refused(adapter: Any, capsys, monkeypatch) -> None:
    for name in ("OMNIGENT_SESSION_ID", "OMNIGENT_SESSION_URL", "LOOP_SESSION_URL"):
        monkeypatch.delenv(name, raising=False)
    assert adapter.main(["open", "--kind", "decision", "--ref", "o/r#1"]) == 1
    assert "sys_ask_user_question" in capsys.readouterr().err
    assert adapter.server.posted == []


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        ({"status": "answered"}, "answered"),
        ({"status": "waiting"}, "waiting"),
        ({"status": "answered", "resolved_by": "b" * 32}, "resolved_by_session"),
        ({}, "unknown"),
    ],
)
def test_card_reads_the_status_of_a_card_this_session_posted(
    adapter: Any, capsys, monkeypatch, answer: dict, status: str
) -> None:
    asked = []
    monkeypatch.setattr(
        adapter.server, "call", lambda *args: asked.append(args) or answer, raising=False
    )
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": status})
    assert asked == [("GET", f"/v1/sessions/{ME}/questions/question_1")]


@pytest.mark.parametrize(
    ("env", "agent", "name"),
    [
        ({}, False, ""),
        ({"OMNIGENT_SESSION_ID": ME}, True, ME),
        ({"OMNIGENT_RUNNER_PRIMARY_SESSION_ID": ME}, True, ""),
        ({"OMNIGENT_SESSION_ID": ME, "OMNIGENT_SESSION_LINK": "l"}, True, "l"),
        (
            {"OMNIGENT_SESSION_ID": ME, "OMNIGENT_SESSION_URL": "u", "OMNIGENT_SESSION_LINK": "l"},
            True,
            "u",
        ),
    ],
)
def test_session_says_whether_omnigent_runs_this_process(
    adapter: Any, capsys, monkeypatch, env: dict[str, str], agent: bool, name: str
) -> None:
    monkeypatch.delenv("OMNIGENT_SESSION_ID")
    monkeypatch.setattr(adapter, "client", lambda: pytest.fail("no server is asked"))
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert run(adapter, capsys, "session") == (0, {"agent": agent, "name": name})


def test_card_outside_a_session_or_unread_says_so_and_prints_no_status(
    adapter: Any, capsys, monkeypatch
) -> None:
    def refused(*_args: Any) -> dict:
        raise OSError("no route")

    monkeypatch.setattr(adapter.server, "call", refused)
    assert run(adapter, capsys, "card", "question_1") == (1, None)
    monkeypatch.setattr(adapter.server, "call", lambda *_args: {"status": "answered"})
    monkeypatch.delenv("OMNIGENT_SESSION_ID")
    assert run(adapter, capsys, "card", "question_1") == (1, None)
