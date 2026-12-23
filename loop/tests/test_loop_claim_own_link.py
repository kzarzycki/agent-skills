"""The claiming session is never refused as another one (#5118): its link matches the claim's whichever of the
session-link variables holds it, with or without a trailing slash."""

from __future__ import annotations

import pytest
from loop_claims import claim_harness, claims, session_fields  # noqa: F401  (fixtures)
from test_loop import loop
from test_loop_claim import (  # noqa: F401
    LINK,
    LOOP,
    THEIRS,
    build,
    claim_args,
    held,
    omnigent,
    posted,
)

AMBIENT = "https://omnigent.example.com/c/ambient"


@pytest.mark.usefixtures("omnigent")
@pytest.mark.parametrize("recorded", [LINK, f"{LINK}/"])
def test_claim_pr_passes_and_assigns_for_the_holder_beside_an_ambient_link(
    monkeypatch: pytest.MonkeyPatch,
    posted: list[tuple[int, str]],
    recorded: str,
) -> None:
    monkeypatch.setenv("OMNIGENT_SESSION_URL", AMBIENT)  # wins over OMNIGENT_SESSION_LINK
    assigned: list[int] = []
    monkeypatch.setattr(
        loop.gatekeeper, "assign", lambda number, _login, add: assigned.append(number)
    )
    assert build(monkeypatch, LOOP, held(recorded)) == 0
    assert assigned == [1, 7]
    # the PR's `Owner:` record names the claim's session, not the ambient one
    assert [b for n, b in posted if n == 7] == [f"Owner: {LINK}\n"]


@pytest.mark.usefixtures("omnigent")
def test_claim_pr_still_refuses_when_no_variable_holds_the_claims_link(
    monkeypatch: pytest.MonkeyPatch,
    posted: list[tuple[int, str]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("OMNIGENT_SESSION_URL", AMBIENT)
    assert build(monkeypatch, LOOP, held(THEIRS)) == 1
    assert f"claimed by @owner (session {THEIRS})" in capsys.readouterr().out
    assert posted == []


@pytest.mark.usefixtures("omnigent")
def test_the_holder_releases_its_claim_beside_an_ambient_link(
    monkeypatch: pytest.MonkeyPatch,
    posted: list[tuple[int, str]],
) -> None:
    monkeypatch.setenv("OMNIGENT_SESSION_URL", AMBIENT)
    claim_args(monkeypatch, LOOP, held(f"{LINK}/"))
    assert loop.main(["claim", "1", "--release"]) == 0
    assert [b.split("\n")[0] for _n, b in posted] == ["Released: @owner"]
