"""`omnigent_agent.py question <id>` (#4454): the question card as Omnigent's GET /v1/questions/<id> holds it, printed as
JSON for the gatekeeper's `approve merge --question-id`, which judges it; an unreadable card is exit 1 with one line,
so that caller fails closed."""

from __future__ import annotations

import json
from typing import Any

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent
CARD = {"question_id": "question_1", "status": "answered", "answers": {"Merge PR #7?": "Approve"}}


class Questions:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def call(self, method: str, path: str, *_: Any, **__: Any) -> dict[str, Any]:
        self.asked.append((method, path))
        return CARD


def test_question_prints_the_card_as_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = Questions()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "sess_1")
    assert omnigent_agent.main(["question", "question_1"]) == 0
    out, err = capsys.readouterr()
    assert (json.loads(out), err) == (CARD, "")
    assert og.asked == [("GET", "/v1/sessions/sess_1/questions/question_1")]


def test_question_session_flag_beats_the_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = Questions()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "sess_env")
    assert omnigent_agent.main(["question", "question_1", "--session", "sess_flag"]) == 0
    assert og.asked == [("GET", "/v1/sessions/sess_flag/questions/question_1")]


def test_question_without_a_session_exits_1_and_reads_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("OMNIGENT_SESSION_ID", raising=False)
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: pytest.fail("no read without it"))
    assert omnigent_agent.main(["question", "question_1"]) == 1
    assert "--session" in capsys.readouterr().err


def test_question_exits_1_with_one_line_when_the_server_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def down(*_: object) -> None:
        raise omnigent_agent.Fail("GET /v1/questions/question_1: HTTP 404 Not Found")

    monkeypatch.setattr(omnigent_agent, "Omnigent", down)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "sess_1")
    assert omnigent_agent.main(["question", "question_1"]) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1
    assert err.startswith(
        "question: question_1 can't be read: GET /v1/questions/question_1: HTTP 404"
    )


def test_question_refuses_an_id_that_is_no_path_segment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: pytest.fail("no read for a bad id"))
    assert omnigent_agent.main(["question", "../sessions"]) == 1
    assert "is no question id" in capsys.readouterr().err
