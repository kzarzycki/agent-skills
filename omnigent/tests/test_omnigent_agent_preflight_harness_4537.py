"""omnigent_agent.py start refuses, before creating a session, a host whose `configured_harnesses`
reports the requested harness as needing auth, missing its binary or not ready (#4537), and fails
open when the host names no harnesses or not this one."""

from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    FakeOmnigent,
    no_model,
    no_sleep,
    trusted_folders,
)

omnigent_agent = base.omnigent_agent


NATIVE = "claude-native"


def host(og: FakeOmnigent, configured: object) -> None:
    og.harnesses["claude-native-ui"] = NATIVE
    row = {"host_id": og.host_id, "name": "box", "status": "online"}
    if configured is not None:
        row["configured_harnesses"] = configured
    og.host_rows = [row]


def begin(og: FakeOmnigent, tmp_path: Path) -> str:
    return omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)[0]


@pytest.mark.parametrize(
    ("state", "words"),
    [
        ("needs-auth", ("needs-auth", "omni setup")),
        ("binary-missing", ("binary-missing", "omni setup")),
        (False, ("not ready", "omni setup")),
    ],
)
def test_start_refuses_an_unready_harness_without_creating_a_session(
    tmp_path: Path, state: object, words: tuple[str, ...]
) -> None:
    og = FakeOmnigent()
    host(og, {NATIVE: state})
    with pytest.raises(omnigent_agent.Fail) as refused:
        begin(og, tmp_path)
    assert all(w in str(refused.value) for w in words)
    assert refused.value.code != 0 and not og.sessions


@pytest.mark.parametrize(
    "configured",
    [lambda h: {h: True}, lambda h: {"other-harness": "needs-auth"}, lambda h: {}, None],
)
def test_start_proceeds_when_the_harness_is_ready_or_unlisted(
    tmp_path: Path, configured: object
) -> None:
    og = FakeOmnigent()
    host(og, configured(NATIVE) if configured else None)
    assert begin(og, tmp_path) == "s0"


def test_start_proceeds_when_the_host_list_cannot_be_read(tmp_path: Path) -> None:
    og = FakeOmnigent()
    og.fail.add("call")
    assert begin(og, tmp_path) == "s0"
