"""omnigent_agent.py starts a verifier (and any other child) where it would start without the repo's `land.needs`
(#4778): the needs place only a session that may land. A verifier session that never received its brief is no pass on
the head, and a host that had to wait for capacity takes a start only once its room holds.

What an earlier verifier session on the same head does to a Codex start, by its history:
- only its opening `resource_event` (never briefed): no pass; the start goes ahead.
- archived in `awaiting_approval`, or archived without a completed assistant turn (no assistant reply, only `phase="commentary"`, or only an unphased mid-turn preamble before a tool call; #5468): no pass; the start goes ahead.
- a brief (a user message), harness Codex, live (or archived with a completed assistant turn: `phase="final_answer"` or a turn-ending unphased reply): refused, "a second codex pass".
- a brief, harness unknown, live (or archived with a completed assistant turn: `phase="final_answer"` or a turn-ending unphased reply): refused, "a second pass (its harness unknown)".
- a brief, another family (agy): no refusal, since that is #4566's cross-family pass.
- a history that can't be read: refused before any session is made.
- still being briefed when the start's own session appears: the later start abandons its session.
A new case adds a row here and a test for it, run live and archived where its row says so."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    FakeOmnigent,
    no_sleep,
)
from test_omnigent_agent_needs_3133 import args, og_with, row
from test_omnigent_second_codex_pass_2987 import HEAD, SESSIONS, begin, earlier, listing

omnigent_agent = base.omnigent_agent
VERIFIER = "loop/skills/engineering-loop/verifier.md"
WORKER = "loop/skills/engineering-loop/worker.md"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A checkout whose policy needs a capability no host offers."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gatekeeper.yml").write_text("land:\n  needs: [net:forge-direct]\n")
    return tmp_path


@pytest.mark.parametrize("role", [VERIFIER, WORKER, None])
def test_land_needs_do_not_place_a_child_that_never_lands(repo: Path, role: str | None) -> None:
    a = args(role=role, workspace=repo)
    omnigent_agent.place_by_needs(og_with(row("h1", "here", 1, ["os:linux"])), a)
    assert a.host is None and a.host_needs == []


def test_land_needs_do_not_refuse_a_cloud_child(repo: Path) -> None:
    a = args(agent="claude-cloud", role=WORKER, workspace=repo)
    omnigent_agent.place_by_needs(og_with(row("h1", "here", 1, [])), a)
    assert a.host_needs == []


def test_land_needs_still_place_a_lead(repo: Path) -> None:
    a = args(role="loop/skills/engineering-loop/lead.md", top_level=True, workspace=repo)
    with pytest.raises(
        omnigent_agent.Fail,
        match=r"no host automatic placement may pick offers net:forge-direct \(land.needs in .*\.gatekeeper\.yml\)",
    ):
        omnigent_agent.place_by_needs(og_with(row("h1", "here", 1, ["os:linux"])), a)


BRIEF = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "go"}]}
REPLY = {
    "type": "message",
    "role": "assistant",
    "content": [{"type": "output_text", "text": "VERDICT: PASS"}],
}


@pytest.mark.parametrize(
    "history",
    [
        [{"type": "resource_event"}],  # archived with no messages: the brief never arrived
        [{"type": "resource_event"}, {"type": "error"}],  # its runner failed to launch
    ],
)
def test_a_verifier_session_that_never_got_its_brief_is_no_pass_on_the_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, history: list[dict]
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=True))  # its harness unread, as the session list may show it
    og.sessions["first"] = history
    assert begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)[0]


@pytest.mark.parametrize(
    "archived", [False, True]
)  # live, or finished and archived after its brief
@pytest.mark.parametrize(
    ("harness", "named"),
    [("codex", "a second codex pass"), ("", "a second pass (its harness unknown)")],
)
def test_a_briefed_verifier_session_still_refuses_naming_the_harness_it_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: str, named: str, archived: bool
) -> None:
    og = base.Posting()
    listing(og, earlier(archived=archived, **({"harness": harness} if harness else {})))
    og.sessions["first"] = (
        [{"type": "resource_event"}, BRIEF, REPLY]
        if archived
        else [{"type": "resource_event"}, BRIEF]
    )
    with pytest.raises(omnigent_agent.Fail) as refused:
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)
    assert named in str(refused.value) and "Codex" not in str(refused.value)
    assert not og.bodies


def test_a_codex_start_after_a_briefed_agy_pass_on_the_head_is_briefed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cross-family pass (#4566) the amended line 3 keeps: an archived agy verifier session that got its brief is
    no earlier Codex pass, so the Codex session is made and briefed."""
    og = base.Posting()
    listing(og, earlier(archived=True, harness="agy"))
    og.sessions["first"] = [{"type": "resource_event"}, BRIEF]
    sid = begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)[0]
    assert sid != "first" and len(og.bodies) == 1
    assert any(i.get("role") == "user" for i in og.sessions[sid])  # the brief landed


def readings(monkeypatch: pytest.MonkeyPatch, *rooms: bool | None) -> list[bool | None]:
    """`host_capacity` answering `rooms` in turn (then room; None unreadable); the answers it gave."""
    given: list[bool | None] = []
    left = iter(rooms)

    def host_capacity(*_a, **_k) -> tuple[bool | None, str]:
        given.append(next(left, True))
        if given[-1] is None:
            return None, "no live session there"
        return given[-1], f"cpu {'40' if given[-1] else '0'}% idle (min 10)"

    monkeypatch.setattr(omnigent_agent, "host_capacity", host_capacity)
    return given


def test_one_reading_with_room_on_a_host_that_was_over_capacity_is_no_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    given = readings(monkeypatch, False, True, False, True, True)
    og = FakeOmnigent()
    omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert given == [False, True, False, True, True] and list(og.sessions) == ["s0"]
    assert "host has room again: cpu 40% idle (min 10)" in capsys.readouterr().err


def test_a_host_with_room_at_once_takes_the_start_on_one_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = readings(monkeypatch, True)
    omnigent_agent.start(FakeOmnigent(), "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert given == [True]


def test_a_retry_after_a_missed_brief_waits_for_capacity_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The host that could not take the first brief gets no second session while it is over capacity."""
    readings(monkeypatch, True, False)
    monkeypatch.setattr(omnigent_agent, "CAPACITY_WAIT_SECONDS", 0)
    og = FakeOmnigent(deaf={0})
    with pytest.raises(
        omnigent_agent.Fail,
        match=r"start failed: s0: brief not in history after 0s; .* over capacity for 0s: cpu 0% idle",
    ):
        omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert list(og.sessions) == ["s0"] and og.archived == ["s0"]


def test_a_start_whose_session_came_first_keeps_the_head_beside_a_later_briefed_rival(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both passed the first check; this start's session was made first, so the rival made after it is no earlier
    pass, briefed or not."""
    og = base.Posting()
    me = {**earlier(status="running", created_at="2026-12-03T10:00:00Z"), "id": "s1"}
    rival = {**earlier(status="running", created_at="2026-12-03T10:00:01Z"), "id": "later"}
    og.sessions["later"] = [{"type": "resource_event"}, BRIEF]  # so this start makes s1
    real = og.call

    def call(method: str, path: str, *a):
        if (
            method == "GET" and path == SESSIONS
        ):  # a check before the create sees none, one after sees both
            return {"data": [me, rival] if "s1" in og.sessions else []}
        return real(method, path, *a)

    og.call = call
    monkeypatch.setattr(omnigent_agent, "running_twin", lambda *_: "")
    assert begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)[0] == "s1"
    assert og.archived == []


@pytest.mark.parametrize("role", [VERIFIER, WORKER])
def test_start_through_main_starts_a_child_in_a_repo_whose_land_needs_no_host_offers(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], role: str
) -> None:
    """The CLI a lead runs: no --host, no --needs, in a checkout whose policy needs what no host offers."""
    og = og_with(row("h1", "here", 1, ["os:linux"]))
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(repo)
    (repo / "brief.md").write_text(
        "do X\n- Budget: 50 tool calls\n"
    )  # a verifier brief names its budget
    (repo / role).parent.mkdir(parents=True)
    (repo / role).write_text("# role")
    argv = ["start", "claude", "t", "brief.md", "r.md", "--role", role, "--confirm-seconds", "0"]
    assert omnigent_agent.main(argv) == 0, capsys.readouterr().err
    assert list(og.sessions) == ["s0"]


def test_start_through_main_starts_a_cloud_child_in_a_repo_whose_land_needs_no_host_offers(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A claude-cloud worker with no --needs, its cloud route offering no net:forge-direct, through the CLI a lead runs:
    the session is made, past placement and the cloud start's own checks."""
    og = og_with(row("h1", "here", 1, ["os:linux"]))
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(repo)  # its current branch is the cloud start's ref
    (repo / "brief.md").write_text("do X\n- Budget: 50 tool calls\n")
    (repo / WORKER).parent.mkdir(parents=True)
    (repo / WORKER).write_text("# role")
    argv = [
        "start",
        "claude-cloud",
        "t",
        "brief.md",
        "r.md",
        "--role",
        WORKER,
        "--cloud-env",
        "env_a",
    ]
    assert omnigent_agent.main([*argv, "--confirm-seconds", "0"]) == 0, capsys.readouterr().err
    assert list(og.sessions) == ["s0"] and og.clouds[-1]


def test_a_verifier_session_whose_history_cannot_be_read_still_refuses_before_any_session_is_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard fails closed: an unread history counts as a delivered brief."""
    og = base.Posting()
    listing(og, earlier(archived=True))
    og.sessions["first"] = [{"type": "resource_event"}]

    def older(sid: str, after: str = "") -> dict:
        raise omnigent_agent.Fail(f"GET /v1/sessions/{sid}/items: timed out")

    og.older = older
    with pytest.raises(omnigent_agent.Fail, match=r"already has a verifier session"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)
    assert not og.bodies


def test_a_later_start_abandons_its_session_beside_an_earlier_one_still_being_briefed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two starts both passed the first check; the rival's session was made first and holds only its opening event,
    its brief still on the way: that live start keeps the head and this one abandons its own session."""
    og = base.Posting()
    rival = {**earlier(status="running", created_at="2026-12-03T10:00:00Z"), "id": "rival"}
    me = {**earlier(status="running", created_at="2026-12-03T10:00:01Z"), "id": "s1"}
    og.sessions["rival"] = [{"type": "resource_event"}]  # so this start makes s1
    real = og.call

    def call(method: str, path: str, *a):
        if (
            method == "GET" and path == SESSIONS
        ):  # a check before the create sees none, one after sees both
            return {"data": [rival, me] if "s1" in og.sessions else []}
        return real(method, path, *a)

    og.call = call
    monkeypatch.setattr(omnigent_agent, "running_twin", lambda *_: "")
    with pytest.raises(omnigent_agent.Fail, match=r"already has a verifier session, .*/c/rival"):
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)
    assert og.archived == ["s1"]


def test_a_retry_judges_capacity_by_the_hosts_own_limits_not_the_session_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The host's 4000 MB floor holds for the retry too: 5000 MB takes the first session, 3000 MB refuses the second."""
    left = iter([5000, 3000])
    floors: list[float] = []

    def capacity(min_mb: float | None = None, max_load: float | None = None, cpu: bool = True):
        floors.append(min_mb)
        free = next(left, 3000)
        return free >= min_mb, f"{free} MB available (min {min_mb:g})"

    monkeypatch.setattr(omnigent_agent, "capacity", capacity)
    monkeypatch.setitem(omnigent_agent.HOST_LIMITS, "host", {"min_mb": 4000})
    monkeypatch.setattr(omnigent_agent, "CAPACITY_WAIT_SECONDS", 0)
    og = FakeOmnigent(deaf={0})
    with pytest.raises(
        omnigent_agent.Fail, match=r"host over capacity for 0s: 3000 MB available \(min 4000\)"
    ):
        omnigent_agent.start(og, "claude", "verify", "do X", tmp_path / "r.md", None, 0)
    assert floors == [4000, 4000] and list(og.sessions) == ["s0"]


@pytest.mark.parametrize(
    "rooms",
    [
        (False, None, True, True),  # over, then unreadable: no room yet
        (
            False,
            True,
            None,
            True,
            True,
        ),  # one reading with room, then unreadable: the streak starts again
    ],
)
def test_a_host_that_was_over_capacity_and_then_cannot_be_read_keeps_waiting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    rooms: tuple[bool | None, ...],
) -> None:
    given = readings(monkeypatch, *rooms)
    og = FakeOmnigent()
    omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert given == list(rooms) and list(og.sessions) == ["s0"]
    err = capsys.readouterr().err
    assert "host not readable since it was over capacity, waiting: no live session there" in err
    assert (
        "host over capacity, waiting: no live session there" not in err
    )  # never told as a measured overload


def test_a_host_unreadable_on_its_first_reading_starts_at_once_unchecked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    given = readings(monkeypatch, None)
    og = FakeOmnigent()
    omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert given == [None] and list(og.sessions) == ["s0"]
    err = capsys.readouterr().err
    assert "host: load and memory not readable (no live session there); starting unchecked" in err


def test_a_host_unreadable_after_overload_past_the_deadline_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    readings(monkeypatch, False, None, None)
    clock = iter(range(100))
    monkeypatch.setattr(
        omnigent_agent.time, "monotonic", lambda: next(clock)
    )  # one second per look
    monkeypatch.setattr(omnigent_agent, "CAPACITY_WAIT_SECONDS", 1.5)
    og = FakeOmnigent()
    with pytest.raises(omnigent_agent.Fail, match=r"host over capacity for 2s"):
        omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert og.sessions == {}
