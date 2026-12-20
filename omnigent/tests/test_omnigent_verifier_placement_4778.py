"""omnigent_agent.py starts a verifier (and any other child) where it would start without the repo's `land.needs`
(#4778): the needs place only a session that may land. A verifier session that never received its brief is no pass on
the head, and a host that had to wait for capacity takes a start only once its room holds."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (fixtures apply by name)
    FakeOmnigent,
    no_model,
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
    ("harness", "named"),
    [("codex", "a second codex pass"), ("", "a second pass (its harness unknown)")],
)
def test_a_briefed_verifier_session_still_refuses_naming_the_harness_it_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: str, named: str
) -> None:
    og = base.Posting()
    listing(og, earlier(**({"harness": harness} if harness else {})))
    og.sessions["first"] = [{"type": "resource_event"}, BRIEF]
    with pytest.raises(omnigent_agent.Fail) as refused:
        begin(og, tmp_path, HEAD, monkeypatch=monkeypatch)
    assert named in str(refused.value) and "Codex" not in str(refused.value)
    assert not og.bodies


def readings(monkeypatch: pytest.MonkeyPatch, *rooms: bool) -> list[bool]:
    """`host_capacity` answering `rooms` in turn (then room); the answers it gave."""
    given: list[bool] = []
    left = iter(rooms)

    def host_capacity(*_a, **_k) -> tuple[bool, str]:
        given.append(next(left, True))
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
