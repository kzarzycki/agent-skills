"""approvals.py: a land a merge queue merges, with no `pre_land`, runs only forge calls, so it needs no `env:loop-work`
of its host; a local merge or a `pre_land` keeps the need (#4493)."""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import approvals


def policy(needs: str, extra: str = "") -> str:
    return f"land:\n  needs: [{needs}]\n{extra}practice:\n  spec: to-spec\n"


@pytest.fixture
def bare_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """An orchestration host `orch-1` with no ~/.agents/loop.local.yml: it offers no `env:loop-work`."""
    monkeypatch.setenv(approvals.HOST_NAME_VAR, "orch-1")
    monkeypatch.delenv(approvals.CLOUD_KIND_VAR, raising=False)
    monkeypatch.setattr(approvals, "in_cloud", lambda: False)
    monkeypatch.setattr(approvals, "platform_tag", lambda: "os:linux")
    monkeypatch.setattr(approvals, "repo_slug", lambda: "owner/repo-a")


def lands(loop: str, queue: bool) -> None:
    with approvals.placed(loop, queue):
        pass


def test_a_queued_land_needs_no_env_loop_work(bare_host: Any) -> None:
    lands(policy("env:loop-work", "  queue: mergify\n"), queue=True)


def test_a_local_merge_still_needs_env_loop_work(bare_host: Any) -> None:
    with pytest.raises(approvals.Refused, match="land needs env:loop-work: host orch-1 lacks"):
        lands(policy("env:loop-work"), queue=False)


def test_a_queued_land_with_pre_land_still_needs_env_loop_work(bare_host: Any) -> None:
    loop = policy("env:loop-work", "  queue: mergify\nloop:\n  pre_land: mise run check\n")
    with pytest.raises(approvals.Refused, match="land needs env:loop-work: host orch-1 lacks"):
        lands(loop, queue=True)


def test_a_queued_land_keeps_every_other_need(bare_host: Any) -> None:
    with pytest.raises(
        approvals.Refused, match="land needs tool:xcode: host orch-1 lacks tool:xcode"
    ):
        lands(policy("env:loop-work, tool:xcode", "  queue: mergify\n"), queue=True)
