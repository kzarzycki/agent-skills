"""#5300: Sessions & Hosts expands what runs or fails, and folds idle sessions and offline hosts with their counts."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_factory import SCRIPT, configured, factory, page_data, render, session  # noqa: F401

sys.path.insert(0, str(SCRIPT.parent))


def group(html: str, title: str) -> tuple[bool, str]:
    """Whether the group titled so is open, and its body up to the next group."""
    m = re.search(
        r"<details[^>]*?( open)?><summary>" + re.escape(title) + r"</summary>(.*?)</details>", html
    )
    assert m, f"no group {title!r}"
    return bool(m[1]), m[2]


def tab(**k: object) -> str:
    html = render(page_data(**k))
    return html[html.index('id="pulse"') :]


def test_running_and_failed_are_expanded_and_idle_and_offline_are_folded_with_counts() -> None:
    sessions = [
        session("r1", title="t-run", status="running"),
        session("f1", title="t-fail", status="failed"),
        session("i1", title="t-idle-1", cards=1),
        session("i2", title="t-idle-2", repo=None),
        session("n1", title="t-none", status=None),
        session("w1", title="t-odd", status="waiting"),
    ]
    hosts = [
        {"name": "up", "status": "online", "running": 1},
        {"name": "down-1", "status": "offline", "running": 0},
        {"name": "down-2", "status": None, "running": 0},
    ]
    html = tab(sessions=sessions, hosts=hosts)
    top = html[: html.index('id="tree"')]

    assert "Running now (1)" in top
    before_groups = top[: top.index("<details")]
    assert "t-run" in before_groups and "t-idle" not in before_groups
    opened, body = group(top, "Failed sessions (1)")
    assert opened and "t-fail" in body
    opened, body = group(top, "Other sessions (1)")
    assert opened and "t-odd" in body
    opened, body = group(top, "Idle sessions (3)")
    assert not opened and all(t in body for t in ("t-idle-1", "t-idle-2", "t-none", "1 card"))
    opened, body = group(top, "Offline hosts (2)")
    assert not opened and "down-1" in body and "down-2" in body
    assert "Hosts online (1)" in top
    for s in sessions:  # each session once, outside the tree that repeats them all
        assert len(re.findall(re.escape(s["title"]) + "<", top)) == 1
    assert re.search(
        r'id="tree"><summary>Session tree \(6\)', html
    )  # folded: it lists idle ones too


def test_empty_groups_are_left_out() -> None:
    html = tab()
    assert "Nothing running." in html
    assert not re.search(r"(Failed|Idle|Other) sessions|Offline hosts|Failing scheduled", html)


def test_failing_tasks_are_expanded_and_escaped() -> None:
    tasks = [{"name": "nightly <b>", "at": 1, "link": "https://a.invalid/c/x"}]
    opened, body = group(tab(failing_tasks=tasks), "Failing scheduled tasks (1)")
    assert opened and "nightly &lt;b&gt;" in body and "https://a.invalid/c/x" in body


def test_only_active_tasks_whose_last_run_failed_are_listed_without_their_prompt(
    tmp_path: Path,
    factory,  # noqa: F811
) -> None:
    import factory_sessions

    configured(tmp_path, factory)
    t = lambda name, at=1, state="active", status="failed", run="c1": {
        "name": name,
        "state": state,
        "last_run_status": status,
        "last_run_at": at,
        "last_run_conversation_id": run,
        "prompt": "private text",
    }
    tasks = [
        t("older acme"),
        t("newer", at=2, run=None),
        t("paused", state="paused"),
        t("fine", status="succeeded"),
        t("new", status=None, at=None),
    ]
    og = SimpleNamespace(call=lambda method, path: {"scheduled_tasks": tasks})
    assert factory_sessions.failing_tasks(og, factory.LINK, factory.clean) == [
        {"name": "newer", "at": 2, "link": ""},
        {"name": "older [private]", "at": 1, "link": "https://a.invalid/c/c1"},
    ]


def test_an_unreadable_task_list_keeps_the_last_one_and_says_so(
    tmp_path: Path,
    factory,  # noqa: F811
    monkeypatch,
) -> None:
    configured(tmp_path, factory)
    kept = [{"name": "nightly", "at": 1, "link": ""}]
    monkeypatch.setattr(factory, "STATE", {"failing_tasks": kept})
    monkeypatch.setattr(factory, "gh_repo", lambda full: (_ for _ in ()).throw(OSError("no gh")))
    monkeypatch.setattr(factory.factory_asks, "store", lambda home: factory.factory_asks.CARDS)

    def call(method: str, path: str) -> dict:
        if "scheduled-tasks" in path:
            raise OSError("tasks down")
        return {"data": [], "hosts": []}

    snap = factory.collect(SimpleNamespace(call=call), str, {}, 0)
    assert snap["failing_tasks"] == kept and snap["errors"]["scheduled tasks"] == "tasks down"
