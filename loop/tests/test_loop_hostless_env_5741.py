"""A lead whose brief says `Session: /c/<id>` claims under it (#5741)."""

from __future__ import annotations

import pytest
from test_loop import loop

HOSTLESS = f"/c/{'0' * 32}"


@pytest.mark.parametrize("value", [HOSTLESS, f"{HOSTLESS}/"])
def test_a_hostless_link_names_the_session(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    for name in loop.SESSION_LINK_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LOOP_SESSION_URL", value)
    assert loop.session_link() == HOSTLESS


@pytest.mark.parametrize("value", ["/c/", "c/abc", "/x/c/abc", "box.tail0000.ts.net/c/abc"])
def test_another_shape_is_still_no_link(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    for name in loop.SESSION_LINK_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LOOP_SESSION_URL", value)
    assert loop.session_link() is None
