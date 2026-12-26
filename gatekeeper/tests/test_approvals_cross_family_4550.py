"""approvals.py: `verifier.cross_family: preferred | required` is the opt-in way to ask for a verifier of another model
family (#4550); `preferred` holds a same-family verdict unless no other family could run (#5171), omitted and `off` ask
nothing, and the legacy `verifier.same_family` reads as it."""

from __future__ import annotations

import pytest
from approvals_harness import (
    HEAD,
    add,
    approvals,
    approved,
    lands,  # noqa: F401
    loop_md,
    pull,
    verdict_on,
    writers,  # noqa: F401
)
from test_approvals import risk_rows

SAME = "claude, same-family"
AUTHOR = "## Evidence\n\nlog line\n\nImpl: cc/sonnet-5.5/high · Session: https://x/c/1\n"
UNAVAILABLE = "codex=unavailable (usage limit); agy=unavailable (quota); claude=selected"
AVAILABLE = "codex=available; agy=unavailable (quota); claude=selected"


def policy(setting: str) -> str:
    judged = loop_md("spec:\n  auto: true\n" + risk_rows(high_when="verifier: true"))
    return add(judged, "verifier", setting) if setting else judged


def proofs(
    setting: str, family: str, monkeypatch: pytest.MonkeyPatch, record: str = ""
) -> list[str]:
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    heading = f"Verifier ({family}), pass 1"
    tail = f"Harnesses: {record}\n" if record else ""
    review = verdict_on(HEAD, "0 blocker, 0 major, 0 minor", heading=heading) | {
        "body": (
            f"{heading} on {HEAD[:7]}.\n\nVERDICT: 0 blocker, 0 major, 0 minor\n"
            f"SATISFIED: yes\nRisk: low\n{tail}"
        )
    }
    return approvals.proofs(
        "merge",
        pull(reviews=(review,), labels=("approved:merge",), body=AUTHOR, files=("app.py",)),
        [approved(1, "kind:bug", "area:web")],
        policy(setting),
    )


def test_omitted_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    assert proofs("", SAME, monkeypatch) == []


def test_required_refuses_a_same_family_verdict_naming_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = proofs("cross_family: required\n", SAME, monkeypatch)
    assert any("verifier.cross_family: required" in line for line in found)


def test_required_lands_another_family(monkeypatch: pytest.MonkeyPatch) -> None:
    assert proofs("cross_family: required\n", "codex/terra-6.1/med", monkeypatch) == []


@pytest.mark.parametrize(
    ("record", "said"),
    [
        ("", "carries no `Harnesses:` record"),
        (AVAILABLE, "codex was available"),
        ("claude=selected", "no candidate of another model family"),
        ("codex=nonsense; claude=selected", "record is invalid"),
    ],
)
def test_preferred_holds_a_same_family_verdict_without_proof_of_unavailability(
    record: str, said: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = proofs("cross_family: preferred\n", SAME, monkeypatch, record)
    assert any("verifier.cross_family: preferred" in line and said in line for line in found)


def test_preferred_lands_when_every_other_family_was_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert proofs("cross_family: preferred\n", SAME, monkeypatch, UNAVAILABLE) == []


@pytest.mark.parametrize(("go", "held"), [("owner", False), ("", True), (None, True)])
def test_preferred_is_overridden_only_by_an_approvers_go_on_the_head(
    go: str | None, held: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(approvals, "go_on", lambda _pull, _head, _loop: go)
    assert bool(proofs("cross_family: preferred\n", SAME, monkeypatch, AVAILABLE)) == held
    assert proofs("cross_family: required\n", SAME, monkeypatch, AVAILABLE) != []


@pytest.mark.parametrize("record", ["", UNAVAILABLE, AVAILABLE])
def test_off_asks_nothing(record: str, monkeypatch: pytest.MonkeyPatch) -> None:
    assert proofs("cross_family: off\n", SAME, monkeypatch, record) == []


def test_omitted_needs_no_harnesses_record_and_required_still_gates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert proofs("", SAME, monkeypatch, AVAILABLE) == []
    assert proofs("cross_family: required\n", SAME, monkeypatch, UNAVAILABLE) != []


def test_preferred_lands_another_family_without_a_record(monkeypatch: pytest.MonkeyPatch) -> None:
    assert proofs("cross_family: preferred\n", "codex/terra-6.1/med", monkeypatch) == []


@pytest.mark.parametrize("legacy", ["never", "when_unavailable"])
def test_the_legacy_name_judges_as_its_cross_family_one(
    legacy: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = {"never": "required", "when_unavailable": "preferred"}[legacy]
    for record in ("", UNAVAILABLE, AVAILABLE):
        old = proofs(f"same_family: {legacy}\n", SAME, monkeypatch, record)
        now = proofs(f"cross_family: {new}\n", SAME, monkeypatch, record)
        assert bool(old) == bool(now)


def test_legacy_allow_is_omitted(monkeypatch: pytest.MonkeyPatch) -> None:
    assert proofs("same_family: allow\n", SAME, monkeypatch) == []


def test_legacy_low_and_high_still_cap_by_risk(monkeypatch: pytest.MonkeyPatch) -> None:
    assert proofs("same_family: low\n", SAME, monkeypatch) == []


def test_both_keys_together_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(approvals.Refused, match="both `cross_family`"):
        proofs("cross_family: preferred\nsame_family: never\n", SAME, monkeypatch)


@pytest.mark.parametrize(
    "setting", ["cross_family: never\n", "cross_family: true\n", "same_family: sometimes\n"]
)
def test_an_invalid_value_is_refused(setting: str, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(approvals.Refused):
        proofs(setting, SAME, monkeypatch)


def test_the_legacy_name_says_what_to_write(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    approvals.DEPRECATED.discard("verifier.same_family: never")
    proofs("same_family: never\n", "codex/terra-6.1/med", monkeypatch)
    assert "verifier.cross_family: required" in capsys.readouterr().err
