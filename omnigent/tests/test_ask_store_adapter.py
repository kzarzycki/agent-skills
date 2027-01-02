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
    monkeypatch.delenv("OMNIGENT_QUESTION_SESSION_ID", raising=False)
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


class LineageServer:
    """Fake Omnigent client with configurable question responses and session info graph."""

    def __init__(
        self,
        questions: dict[str, dict[str, Any] | Exception] | None = None,
        infos: dict[str, dict[str, Any] | Exception] | None = None,
    ) -> None:
        self.questions = questions or {}
        self.infos = infos or {}
        self.called: list[str] = []
        self.info_called: list[str] = []

    def call(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        assert method == "GET"
        sid = path.split("/")[3]
        self.called.append(sid)
        resp = self.questions.get(sid, {"status": "unknown"})
        if isinstance(resp, Exception):
            raise resp
        return resp

    def info(self, sid: str) -> dict[str, Any]:
        self.info_called.append(sid)
        resp = self.infos.get(sid, {})
        if isinstance(resp, Exception):
            raise resp
        return resp


def _clear_card_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "OMNIGENT_SESSION_ID",
        "OMNIGENT_SESSION_URL",
        "LOOP_SESSION_URL",
        "OMNIGENT_QUESTION_SESSION_ID",
        "OMNIGENT_RUNNER_PRIMARY_SESSION_ID",
    ):
        monkeypatch.delenv(name, raising=False)


def test_card_fast_path_skips_info_when_self_has_status(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    og = LineageServer(questions={ME: {"status": "answered"}})
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "answered"})
    assert og.called == [ME]
    assert og.info_called == []


def test_card_walks_parent_session_id(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    parent = "b" * 32
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    og = LineageServer(
        questions={ME: {"status": "unknown"}, parent: {"status": "answered"}},
        infos={ME: {"parent_session_id": parent}},
    )
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "answered"})
    assert og.called == [ME, parent]
    assert og.info_called == [ME]


def test_card_walks_creator_label(adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_card_env(monkeypatch)
    creator = "c" * 32
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    og = LineageServer(
        questions={ME: {"status": "unknown"}, creator: {"status": "answered"}},
        infos={ME: {"labels": {"omnigent.created_by_session_id": creator}}},
    )
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "answered"})
    assert og.called == [ME, creator]


def test_card_walks_multi_hop_and_survives_cycles(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    s1, s2, s3 = "1" * 32, "2" * 32, "3" * 32
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    og = LineageServer(
        questions={s3: {"status": "answered"}},
        infos={
            ME: {"parent_session_id": s1},
            s1: {"parent_session_id": ME, "labels": {"omnigent.created_by_session_id": s2}},
            s2: {"parent_session_id": s1, "labels": {"omnigent.created_by_session_id": s3}},
        },
    )
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "answered"})
    assert og.called == [ME, s1, s2, s3]


def test_card_exhausted_lineage_and_cycle_return_unknown(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    parent = "b" * 32
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    og = LineageServer(
        infos={
            ME: {"parent_session_id": parent},
            parent: {"parent_session_id": ME},
        }
    )
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "unknown"})
    assert og.called == [ME, parent]


def test_card_lineage_walk_is_bounded(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", "s0")
    infos = {f"s{i}": {"parent_session_id": f"s{i + 1}"} for i in range(30)}
    og = LineageServer(infos=infos)
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "unknown"})
    assert len(og.called) == adapter.MAX_LINEAGE_SESSIONS


def test_card_falls_back_to_runner_primary_session_id(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    primary = "d" * 32
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    monkeypatch.setenv("OMNIGENT_RUNNER_PRIMARY_SESSION_ID", primary)
    og = LineageServer(questions={primary: {"status": "answered"}})
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "answered"})
    assert og.called == [ME, primary]


def test_card_question_session_id_override_without_own_session(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    override = "e" * 32
    monkeypatch.setenv("OMNIGENT_QUESTION_SESSION_ID", override)
    og = LineageServer(questions={override: {"status": "answered"}})
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "answered"})
    assert og.called == [override]
    assert og.info_called == []


def test_card_question_session_id_override_falls_back_to_own_and_lineage(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    override, parent = "e" * 32, "b" * 32
    monkeypatch.setenv("OMNIGENT_QUESTION_SESSION_ID", override)
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    og = LineageServer(
        questions={parent: {"status": "answered"}},
        infos={ME: {"parent_session_id": parent}},
    )
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "answered"})
    assert og.called == [override, ME, parent]


def test_card_skips_failing_ancestors_and_continues_walk(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clear_card_env(monkeypatch)
    broken_call = "1" * 32
    broken_info = "2" * 32
    good = "3" * 32
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    og = LineageServer(
        questions={
            broken_call: RuntimeError("403 forbidden"),
            good: {"status": "answered"},
        },
        infos={
            ME: {
                "parent_session_id": broken_call,
                "labels": {"omnigent.created_by_session_id": broken_info},
            },
            broken_call: {"parent_session_id": good},
            broken_info: RuntimeError("404 not found"),
        },
    )
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": "answered"})
    assert og.called == [ME, broken_call, broken_info, good]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ({"status": "answered", "resolved_by": "f" * 32}, "resolved_by_session"),
        ({"status": "waiting"}, "waiting"),
        ({"status": "cancelled"}, "cancelled"),
    ],
)
def test_card_returns_non_answered_ancestor_status_accurately(
    adapter: Any, capsys, monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any], expected: str
) -> None:
    _clear_card_env(monkeypatch)
    parent = "b" * 32
    monkeypatch.setenv("OMNIGENT_SESSION_ID", ME)
    og = LineageServer(
        questions={ME: {"status": "unknown"}, parent: answer},
        infos={ME: {"parent_session_id": parent}},
    )
    monkeypatch.setattr(adapter, "client", lambda: og)
    assert run(adapter, capsys, "card", "question_1") == (0, {"status": expected})
