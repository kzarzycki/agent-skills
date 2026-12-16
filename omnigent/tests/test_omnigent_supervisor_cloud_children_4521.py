"""A lead idle on a wait that names no session wakes when the cloud workers it started end their
turns, and its stall is raised once they are quiet, not spent while they run (#4521)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from test_omnigent_agent import (
    COS,
    Leads,
    deadlines,
    ending,
    follows,
    omnigent_agent,
    skewed,
    supervised,
    told,
)

W1, W2 = "1" * 32, "2" * 32  # the lead's two claude-cloud workers
WAIT = "STILL WORKING: waiting on two cloud workers. Report: m.md"
HOUR = 3600.0


def lead_with_workers(
    tmp_path: Path, *, kin: bool = True, running: bool = False
) -> tuple[Path, Leads]:
    """A followed lead ``m``, idle 15 hours on ``WAIT`` (no session id in it), with workers ``W1`` and
    ``W2``: its children (``kin``), else the unfollowed sessions of its own ``leads=`` registry. Each
    is ``running``, else idle with a final report written 9 hours ago, after the lead's turn."""
    registry = follows(tmp_path, "m")
    if not kin:
        workers = tmp_path / "m-leads.registry"
        workers.write_text(f"{W1}={tmp_path / 'w1.md'}\n{W2}={tmp_path / 'w2.md'}\n")
        registry.write_text(registry.read_text().rstrip("\n") + f"\tleads={workers}\n")
    og = Leads(m=[told("brief", 16 * HOUR), ending(WAIT, 15 * HOUR)])
    og.kin_of["m"] = [W1, W2] if kin else []
    og.snaps["m"] = {"status": "idle", "updated_at": time.time() - 15 * HOUR}
    for w in (W1, W2):
        og.histories[w] = [told("brief", 15.5 * HOUR)]
        og.snaps[w] = {"parent_session_id": "m" if kin else "", "harness": "claude-cloud"}
        if running:
            og.snaps[w].update(status="running", updated_at=time.time() - 60)
        else:
            finish(og, w, 9 * HOUR)
    return registry, og


def finish(og: Leads, w: str, ago: float) -> None:
    """``w`` ends its turn ``ago`` seconds before the supervisor's clock with a final report."""
    now, turn = omnigent_agent.time.time(), len(og.histories[w])
    og.histories[w] += [
        {**told(f"go {turn}", 0), "created_at": now - ago - 1},
        {
            **ending(f"DONE: worker {w[:1]} pushed. Report: w.md", 0),
            "id": f"{w[:1]}-end-{turn}",
            "created_at": now - ago,
        },
    ]
    og.snaps[w].update(status="idle", updated_at=now - ago)


def woken(og: Leads) -> list[str]:
    return [t for s, t in og.inbox if s == "m" and "a session it started" in t]


def stalled(og: Leads) -> list[str]:
    return [t for s, t in og.inbox if s == COS and t.startswith("Supervisor: m t-m: no progress")]


@pytest.mark.parametrize("kin", [True, False], ids=["children", "leads-registry"])
def test_an_idle_lead_waiting_on_finished_cloud_workers_is_woken_once_per_worker_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kin: bool
) -> None:
    registry, og = lead_with_workers(tmp_path, kin=kin)
    offset = skewed(monkeypatch)
    step = lambda _: offset.__setitem__(0, offset[0] + omnigent_agent.PR_POLL_SECONDS + 5)
    supervised(og, registry, monkeypatch, 4, step, notify=COS, console=True, fyi="post")
    told_ = woken(og)
    assert len(told_) == 2  # one per worker turn, not one per poll
    assert any(f"{W1} ended DONE" in t and "worker 1 pushed" in t for t in told_)
    assert any(f"{W2} ended DONE" in t and "worker 2 pushed" in t for t in told_)


def test_a_workers_next_turn_wakes_the_lead_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, og = lead_with_workers(tmp_path, kin=False)
    offset = skewed(monkeypatch)

    def between(poll: int) -> None:
        offset[0] += omnigent_agent.PR_POLL_SECONDS + 5
        if poll == 1:
            finish(og, W1, 0)  # W1 ran another turn and ended it again

    supervised(og, registry, monkeypatch, 3, between, notify=COS, console=True, fyi="post")
    assert len([t for t in woken(og) if W1 in t]) == 2


@pytest.mark.parametrize("kin", [True, False], ids=["children", "leads-registry"])
def test_a_deadline_while_workers_run_does_not_silence_the_stall_once_they_are_quiet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kin: bool
) -> None:
    """The 15-hour case: the lead's deadline fell due while its cloud workers still ran. That is no
    stall and spends nothing; once they end and the lead still does not move for
    ``DEADLINE_SECONDS``, the manager hears of it, and once more after 4x ``DEADLINE_SECONDS``."""
    registry, og = lead_with_workers(tmp_path, kin=kin, running=True)
    offset = skewed(monkeypatch)
    seen: dict[int, tuple[int, int]] = {}

    def between(poll: int) -> None:
        seen[poll] = (len(stalled(og)), len(woken(og)))
        if poll == 1:  # the workers end their turns
            offset[0] += 60
            for w in (W1, W2):
                finish(og, w, 0)
        elif poll == 2:  # the lead, woken, still does not move
            offset[0] += omnigent_agent.DEADLINE_SECONDS + 60
        elif poll == 3:
            offset[0] += 4 * omnigent_agent.DEADLINE_SECONDS
        else:
            offset[0] += omnigent_agent.DEADLINE_SECONDS

    supervised(og, registry, monkeypatch, 6, between, notify=COS, console=True, fyi="post")
    assert seen[1] == (0, 0)  # running workers: no premature stall
    assert seen[2] == (0, 2)  # they ended: the lead is woken, the quiet counts from their end
    assert seen[3][0] == 1  # still no progress: the stall reaches --notify
    assert "no progress" in stalled(og)[0] and "(two)" in stalled(og)[0]
    ids = [e["id"] for e in deadlines(registry)]
    chain = f"deadline:m:two|{W1},{W2}"
    assert ids == [chain, f"{chain}:late"]  # once, then once more late, and no more
    assert len(stalled(og)) == 2


def test_a_deadline_settled_before_a_restart_does_not_silence_the_quiet_workers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An event keyed on the wait text alone (the old key, settled by an earlier sweep) is no
    longer the one raised, so the stall of a lead whose workers went quiet still reaches --notify."""
    registry, og = lead_with_workers(tmp_path)
    events = registry.with_suffix(".events.jsonl")
    events.write_text(
        '{"at": 1, "id": "deadline:m:two", "session": "m", "kind": "deadline", "line": "m t-m: no'
        ' progress", "settled": "rule", "action": "act", "why": "earlier sweep"}\n'
    )
    supervised(og, registry, monkeypatch, 1, notify=COS, console=True, fyi="post")
    assert len(stalled(og)) == 1
    assert f"deadline:m:two|{W1},{W2}" in [e["id"] for e in deadlines(registry)]
