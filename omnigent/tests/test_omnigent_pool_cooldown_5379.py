"""Daily-quota cooldown and failover in the multi-cloud pool balancer (#5379)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import (
    FakeOmnigent,
    omnigent_agent,
    quick_grace,  # noqa: F401 - the fixture
)
from test_omnigent_cloud_pool_balance_5357 import (
    POOLS_YML,
    _run_cli,
    git_repo,  # noqa: F401 - the fixture
    make_og,
)

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

CloudPool = omnigent_agent.CloudPool
POOLS = (
    CloudPool("claude-cloud", "claude-cloud", "acp:claude-cloud", 5, priority=1),
    CloudPool("agy-cloud", "agy-cloud", "acp:agy-cloud", 5, priority=2),
)
ERROR = "HTTP 429: daily remote environment time allowance exhausted"
NOW = 1_800_000_000.0  # 2027-01-15 08:00Z
MIDNIGHT = 1_800_057_600.0


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    at = [NOW]
    monkeypatch.setattr(omnigent_agent.time, "time", lambda: at[0])
    return at


def pick(**kw: object) -> object:
    return omnigent_agent.CHOICE.select_cloud_pool(POOLS, {}, **kw)


def cool(name: str, text: str = ERROR) -> str:
    return omnigent_agent.record_pool_cooldown(POOLS, (name,), (text,))


@pytest.mark.parametrize(
    "text",
    [ERROR, "429 Too Many Requests (daily_limit)", "You have exceeded your daily quota."],
)
def test_a_spent_daily_quota_is_recognized(text: str) -> None:
    assert omnigent_agent.CHOICE.daily_quota_reset(text, NOW) == MIDNIGHT


@pytest.mark.parametrize(
    "text",
    [
        "HTTP 429: rate limit, retry shortly",
        "the daily quota is 100 sessions",
        "usage limit reached",
    ],
)
def test_other_errors_are_no_daily_quota(text: str) -> None:
    assert omnigent_agent.CHOICE.daily_quota_reset(text, NOW) is None


def test_a_named_reset_beats_midnight() -> None:
    assert omnigent_agent.CHOICE.daily_quota_reset(f"{ERROR}; resets in 2h", NOW) == NOW + 7200


@pytest.mark.parametrize("spillover_only", [False, True])
def test_a_cooled_preferred_pool_fails_over(clock: list[float], spillover_only: bool) -> None:
    assert "cooling down until 2027-01-16 00:00Z" in cool("acp:claude-cloud")
    got = pick(preferred="claude-cloud", spillover_only=spillover_only)
    assert got.pool.name == "agy-cloud"
    assert got.reason.startswith("failover from claude-cloud (cooling down until ")


def test_the_cooldown_expires(clock: list[float]) -> None:
    cool("claude-cloud")
    clock[0] = MIDNIGHT + 1
    assert pick(preferred="claude-cloud").pool.name == "claude-cloud"


def test_every_pool_cooling_down_fails_fast_with_each_expiry(clock: list[float]) -> None:
    cool("claude-cloud")
    cool("agy-cloud", f"{ERROR}; resets in 2h")
    with pytest.raises(omnigent_agent.Fail) as e:
        pick(preferred="claude-cloud", spillover_only=True)
    assert "claude-cloud until 2027-01-16 00:00Z" in str(e.value)
    assert "agy-cloud until 2027-01-15 10:00Z" in str(e.value)
    assert "pool-cooldown clear" in str(e.value)


def test_a_later_usage_limit_keeps_the_cooldown(clock: list[float]) -> None:
    cool("claude-cloud")
    omnigent_agent.record_harness_unavailable("claude-cloud", "usage limit", reset=NOW + 60)
    assert omnigent_agent.pool_cooldown("claude-cloud") == MIDNIGHT


@pytest.mark.parametrize("named", [["claude-cloud"], []])
def test_manual_clear(
    clock: list[float], capsys: pytest.CaptureFixture[str], named: list[str]
) -> None:
    cool("claude-cloud")
    assert omnigent_agent.main(["pool-cooldown", "show"]) == 0
    assert "claude-cloud: cooling down until" in capsys.readouterr().out
    assert omnigent_agent.main(["pool-cooldown", "clear", *named]) == 0
    assert "no cloud pool is cooling down" in capsys.readouterr().out
    assert pick(preferred="claude-cloud").pool.name == "claude-cloud"


@pytest.mark.parametrize("agent", ["claude-cloud", "auto"])
def test_a_refused_start_cools_the_pool_and_the_next_one_fails_over(
    tmp_path: Path,
    git_repo: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    role_file: Callable[[str], str],
    agent: str,
) -> None:
    args = ["start", agent, "t", "b.md", "r.md", "--role", role_file("worker.md")]
    # _run_cli's `start` refuses with "stop here"; reword it as the vendor's refusal
    monkeypatch.setattr(omnigent_agent.CHOICE, "daily_quota_reset", lambda *_: 9e9)
    assert _run_cli(tmp_path, git_repo, monkeypatch, make_og(), POOLS_YML, args)[0][0] == (
        "claude-cloud"
    )
    (tmp_path / "again").mkdir()
    got = _run_cli(tmp_path / "again", git_repo, monkeypatch, make_og(), POOLS_YML, args)
    assert got[0][0] == "agy-cloud"


def test_a_session_that_fails_on_the_daily_quota_cools_its_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent(status="failed")
    sid, _ = omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    info = og.info
    og.info = lambda s: {  # type: ignore[method-assign]
        **info(s),
        "harness": "acp:claude-cloud",
        "last_task_error": {"message": ERROR},
    }
    monkeypatch.setattr(omnigent_agent, "_known_cloud_pools", lambda *_: POOLS)
    with pytest.raises(omnigent_agent.Fail, match="daily remote environment"):
        omnigent_agent.wait(og, sid, tmp_path / "r.md")
    assert omnigent_agent.pool_cooldown("claude-cloud") is not None
    assert omnigent_agent.pool_cooldown("agy-cloud") is None
    assert og.posts == 1  # neither relaunched nor resumed


VENDOR = (
    "You've used today's allowance of remote agent environment time, so a new environment can't start"
    " right now."
)


@pytest.mark.parametrize("text", [VENDOR, VENDOR.replace("'", "\u2019")])
def test_the_vendors_own_refusal_cools_the_pool_and_fails_over(
    clock: list[float], text: str
) -> None:
    assert cool("claude-cloud", text)
    assert pick(preferred="claude-cloud", spillover_only=True).pool.name == "agy-cloud"


def failed_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: str
) -> tuple[FakeOmnigent, str]:
    og = FakeOmnigent(status="failed")
    sid, _ = omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    info = og.info
    og.info = lambda s: {  # type: ignore[method-assign]
        **info(s),
        "harness": "acp:claude-cloud",
        "last_task_error": {"message": error},
    }
    monkeypatch.setattr(omnigent_agent, "_known_cloud_pools", lambda *_: POOLS)
    return og, sid


def test_a_cooled_session_is_not_relaunched_where_it_otherwise_would_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    error = f"{omnigent_agent.SETUP_FAILED}: {VENDOR}"
    assert omnigent_agent.recovery(error, []) == "setup"
    og, sid = failed_session(tmp_path, monkeypatch, error)
    relaunched: list[str] = []
    with pytest.raises(omnigent_agent.Fail, match="ended \\(failed\\)"):
        omnigent_agent.wait(
            og,
            sid,
            tmp_path / "r.md",
            relaunch=lambda: relaunched.append(sid) or sid,  # type: ignore[func-returns-value]
        )
    assert relaunched == []
    assert og.posts == 1


def test_the_refusal_is_read_from_the_sessions_items(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og, sid = failed_session(tmp_path, monkeypatch, "boom")
    items = og.items
    og.items = lambda s: [*items(s), {"type": "error", "content": [{"text": VENDOR}]}]  # type: ignore[method-assign]
    with pytest.raises(omnigent_agent.Fail):
        omnigent_agent.wait(og, sid, tmp_path / "r.md")
    assert omnigent_agent.pool_cooldown("claude-cloud") is not None


def test_watch_records_a_failure_wait_never_saw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og, sid = failed_session(tmp_path, monkeypatch, VENDOR)
    info = og.info
    looks: list[str] = []
    # running at watch's first look, failed from then on
    og.info = lambda s: (  # type: ignore[method-assign]
        looks.append(s) or ({**info(s), "status": "running"} if len(looks) == 1 else info(s))
    )
    monkeypatch.setattr(omnigent_agent, "POLL_SECONDS", 0)
    assert "failed" in omnigent_agent.watch(og, [sid])[0]
    assert omnigent_agent.pool_cooldown("claude-cloud") is not None


def test_a_start_that_loses_its_brief_names_the_sessions_error(
    tmp_path: Path,
    quick_grace: None,  # noqa: F811
) -> None:
    og = FakeOmnigent(deaf={0, 1})
    info = og.info
    og.info = lambda s: {**info(s), "last_task_error": {"message": VENDOR}}  # type: ignore[method-assign]
    with pytest.raises(omnigent_agent.Fail, match="used today's allowance"):
        omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)


def test_the_record_file_is_replaced_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    cool("claude-cloud")
    path = omnigent_agent.CHOICE.harness_availability_path()
    before = path.read_text()

    def interrupted(*_: object) -> None:
        raise OSError("interrupted")

    monkeypatch.setattr(omnigent_agent.os, "replace", interrupted)
    cool("agy-cloud")
    assert path.read_text() == before
    assert list(path.parent.glob("*.tmp")) == []
