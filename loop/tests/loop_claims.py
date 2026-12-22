"""The shared harness of loop.py's agent-tracking tests (claims, the `Owner:` record, waits and the `Session` field,
#4679), which moved here from the gatekeeper's tests with the verbs.

loop.py reads the forge through the gatekeeper's module; here it reads the one the gatekeeper's tests build
(approvals_harness's `approvals`), under the same stubs every test of approvals.py runs under (AUTOUSE), so the tests
kept their fixtures and their assertions when they moved. A test module imports `claim_harness`, `claims` and
`session_fields` by name: `claim_harness` is autouse, so both run before any fixture a test names, as AUTOUSE ones do. Nothing here starts with `test_`, so pytest collects no test twice.
"""

from __future__ import annotations

from typing import Any

import pytest
from approvals_harness import AUTOUSE, approvals
from test_loop import loop

SESSION_VARIABLES = (
    "LOOP_SESSION_URL",
    "OMNIGENT_SESSION_URL",
    "OMNIGENT_RUNNER_PRIMARY_SESSION_ID",
    "OMNIGENT_SESSION_ID",
    "OMNIGENT_SESSION_LINK",
    "RUNNER_SERVER_URL",
)


@pytest.fixture
def claims(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """loop.py runs against the gatekeeper's test module, under its stubs, with no forge preflight."""
    for name in AUTOUSE:
        request.getfixturevalue(name)
    monkeypatch.setattr(loop, "gatekeeper", approvals)
    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    # no stage skills, whatever this checkout's or this machine's loop.yml names: a test that owes a plan says so
    monkeypatch.setattr(loop, "stage_skills", dict)


@pytest.fixture
def session_fields(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Every test starts outside Omnigent, with a run that has looked up no `Session` field; the field's lookups, over
    GraphQL and REST, answer that the account has it, and each lookup and write is recorded here instead of reaching
    GitHub."""
    calls: list[tuple[Any, ...]] = []
    for name in SESSION_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(loop, "unfielded", None)
    monkeypatch.setattr(loop, "rest_field", None)

    def lookup(number: int, name: str) -> tuple[str | None, str]:
        calls.append(("lookup", number, name))
        return "FIELD", f"ISSUE_{number}"

    monkeypatch.setattr(loop, "issue_field", lookup)
    monkeypatch.setattr(
        loop,
        "set_issue_field",
        lambda issue, field, text: calls.append(("set", issue, field, text)),
    )

    def exists(name: str) -> bool:
        calls.append(("rest exists", name))
        return True

    def field_id(name: str) -> int | None:
        calls.append(("rest id", name))
        return 42

    monkeypatch.setattr(loop, "rest_has_issue_field", exists)
    monkeypatch.setattr(loop, "rest_issue_field_id", field_id)
    monkeypatch.setattr(
        loop,
        "rest_set_issue_field",
        lambda number, field, text: calls.append(("rest set", number, field, text)),
    )
    return calls


@pytest.fixture(autouse=True)
def claim_harness(claims: None, session_fields: list[tuple[Any, ...]]) -> None:
    """Both fixtures above, first, for the module that imports this one."""


def check_build(pr: int = 7) -> int:
    """The gatekeeper's `check build <pr>`, which reads no claim since #4679."""
    return int(approvals.main(["check", "build", str(pr)]))


def build(pr: int = 7) -> int:
    """What a lead runs as building starts: `check build <pr>`, which must pass, then `loop.py claim --pr <pr>`, whose
    exit code is returned. The gatekeeper's check passing whatever the claims hold is the move's point (#4679)."""
    assert check_build(pr) == 0
    return loop.main(["claim", "--pr", str(pr)])
