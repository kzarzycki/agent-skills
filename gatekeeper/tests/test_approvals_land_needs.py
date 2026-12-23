"""approvals.py: `land.needs` against what the environment offers (~/.agents/loop.local.yml's `host:`, #4040; no
host list, #4683), replacing `land.where` (#3133). `match-hosts` moved to the agent runner's tests with the verb
(#4680)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals

REPO = "owner/repo-a"


def policy(needs: str | None = None, extra: str = "") -> str:
    land = f"land:\n  needs: [{needs}]\n" if needs is not None else ""
    return f"{land}{extra}plan:\n  always: false\n"


@pytest.fixture
def config(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Write this host's ~/.agents/loop.local.yml (the harness's own, approvals.machine_file()) as host `mac-1`."""
    monkeypatch.setenv(approvals.HOST_NAME_VAR, "mac-1")
    monkeypatch.delenv(approvals.CLOUD_KIND_VAR, raising=False)
    monkeypatch.setattr(approvals, "in_cloud", lambda: False)
    # the fleets below name their own platforms, so the host running the tests must not add its own
    monkeypatch.setattr(approvals, "platform_tag", lambda: "os:linux")
    monkeypatch.setattr(approvals, "repo_slug", lambda: REPO)

    def write(text: str | None) -> Path:
        path = approvals.machine_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            path.write_text(text)
        return path

    return write


def lands(loop: str) -> None:
    with approvals.placed(loop):
        pass


def test_a_host_offering_what_land_needs_lands(config: Any) -> None:
    config("host:\n  capabilities: [env:loop-work, net:forge-direct]\n")
    lands(policy("env:loop-work"))


def test_a_host_with_no_config_file_fails_closed_for_env_loop_work(config: Any) -> None:
    with pytest.raises(approvals.Refused) as refused:
        lands(policy("env:loop-work"))
    message = str(refused.value)
    assert message.startswith(
        "land needs env:loop-work: host mac-1 lacks env:loop-work (runtime defaults"
    )
    assert "~/.agents/loop.local.yml" in message
    # no list of other environments; the fix and where MIGRATING.md explains it (#4683)
    assert message.endswith(
        "(runtime defaults; no host.capabilities in ~/.agents/loop.local.yml): list it in host.capabilities of"
        ' ~/.agents/loop.local.yml (MIGRATING.md, "The gatekeeper reads no host list (#4683)")'
    )


def test_an_empty_capabilities_list_offers_only_the_platform_and_the_host_default(
    config: Any,
) -> None:
    config("host:\n  capabilities: []\n")
    with pytest.raises(approvals.Refused, match="lacks env:loop-work"):
        lands(policy("env:loop-work"))
    lands(policy(f"{approvals.platform_tag()}, net:forge-direct"))


def test_the_proxy_case_lands_on_a_host_and_refuses_in_a_cloud_session(
    config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    lands(policy("net:forge-direct"))  # a host with no config file offers it
    monkeypatch.setattr(approvals, "in_cloud", lambda: True)
    with pytest.raises(
        approvals.Refused, match="land needs net:forge-direct: cloud route claude-cloud lacks"
    ):
        lands(policy("net:forge-direct"))
    # a host's file never adds to a cloud route's offers
    config("host:\n  capabilities: [net:forge-direct]\n")
    with pytest.raises(approvals.Refused, match="cloud route claude-cloud lacks"):
        lands(policy("net:forge-direct"))


def test_a_cloud_session_offers_loop_work_and_linux_by_default(
    config: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "in_cloud", lambda: True)
    lands(policy("env:loop-work"))
    lands(policy("os:linux"))


@pytest.mark.parametrize(
    ("offers", "cloud", "lacks"),
    [
        ("env:loop-work, net:forge-direct", False, None),
        ("os:linux", False, "env:loop-work"),  # a production host
        ("env:loop-work", True, "net:forge-direct"),  # a cloud session
    ],
)
def test_combined_needs_land_only_where_every_tag_is_offered(
    config: Any, monkeypatch: pytest.MonkeyPatch, offers: str, cloud: bool, lacks: str | None
) -> None:
    config(f"host:\n  capabilities: [{offers}]\n")
    monkeypatch.setattr(approvals, "in_cloud", lambda: cloud)
    loop = policy("env:loop-work, net:forge-direct")
    if lacks is None:
        lands(loop)
        return
    with pytest.raises(
        approvals.Refused, match=f"land needs env:loop-work, net:forge-direct: .* lacks {lacks} "
    ):
        lands(loop)


def test_no_needs_matches_every_place_and_reads_no_config(config: Any) -> None:
    path = config(None)
    path.mkdir()  # a config that can't be read: no need, so it is never read
    lands(policy())
    lands(policy(""))


def test_land_where_is_gone_and_points_to_land_needs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for place in ("host", "cloud", "claude-cloud", "both"):
        with pytest.raises(approvals.Gone, match="`land.where` is gone \\(#3133\\).*`land.needs`"):
            approvals.settings(policy(None, f"land:\n  where: {place}\n"), strict=True)
        # the base's copy, every loop step's read, drops it saying so once per run (#3428)
        monkeypatch.setattr(approvals, "DEPRECATED", set())
        assert "where" not in approvals.settings(policy(None, f"land:\n  where: {place}\n")).get(
            "land", {}
        )
        assert "`land.where` is gone (#3133)" in capsys.readouterr().err
    assert not hasattr(approvals, "LAND_WHERE") and not hasattr(approvals, "PLACES")
    assert "where" not in approvals.SCHEMA["land"]


@pytest.mark.parametrize("tag", ["Env:loop-work", ":x", "env:", "env:a b", "1env:x", "env:a/b"])
def test_a_malformed_tag_in_land_needs_is_refused_naming_it(tag: str) -> None:
    with pytest.raises(
        approvals.Refused, match="no capability tag; write it as `<namespace>:<name>`"
    ) as refused:
        approvals.settings(policy(f"'{tag}'"))
    assert repr(tag) in str(refused.value)


def test_an_unreadable_host_file_is_refused_naming_the_file(config: Any) -> None:
    path = config(None)
    path.mkdir()
    with pytest.raises(approvals.Refused, match="can't be read") as refused:
        lands(policy("env:loop-work"))
    assert str(path) in str(refused.value)
