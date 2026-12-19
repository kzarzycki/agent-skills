"""#4721: the `approved:spec` watch raises no issue held by `loop:hold`, by a standing claim, or by a spec approval
made on another Omnigent server, even when this server has no active lead; a local approval still raises."""

import tempfile
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_model, no_sleep  # noqa: F401
from test_omnigent_queue_rejects import acts, fleet, omnigent_agent, run
from test_omnigent_supervise_3195 import RepoGitHub, _issue

SPEC = ("approved:spec",)
SID = "0123456789abcdef0123456789abcdef"


def _comment(body: str) -> dict:
    return {"body": body, "updated_at": "2026-12-01T00:00:00Z"}


def _raised(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    labels: tuple[str, ...] = SPEC,
    comments: list[str] = (),  # type: ignore[assignment]
    base_url: str = "https://local.example",
) -> bool:
    """Whether the watch raises issue 7 of o/r, given its labels and comments, on a server at ``base_url``."""
    tmp_path = Path(tempfile.mkdtemp(dir=tmp_path))  # each call a fresh registry and memo
    registry, og = fleet(tmp_path)
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(7, labels=labels)]
    gh.pr_comments = {7: [_comment(c) for c in comments]}
    og.base = base_url
    run(og, registry, monkeypatch, 2)
    return bool(acts(og, "approved:spec"))


def approval(server: str) -> str:
    return f"Approved: spec\n\n<details>\nSession: {server}/c/{SID}\n</details>"


def test_approved_spec_claim_a_loop_hold_label_is_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not _raised(tmp_path, monkeypatch, labels=(*SPEC, "loop:hold"))


def test_approved_spec_claim_a_plain_issue_is_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _raised(tmp_path, monkeypatch)


@pytest.mark.parametrize("kind", ["Assigned", "Handover"])
def test_approved_spec_claim_a_standing_claim_holds_it_until_released(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    claim = f"{kind}: @someone"  # names no session: still a claim, with no local lead
    assert not _raised(tmp_path, monkeypatch, comments=[claim])
    assert _raised(tmp_path, monkeypatch, comments=[claim, "Released: @someone"])


def test_approved_spec_claim_a_claim_naming_a_foreign_session_holds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claim = f"Assigned: @someone\n\nSession: https://other.example/c/{SID}"
    assert not _raised(tmp_path, monkeypatch, comments=[claim])


def test_approved_spec_claim_a_foreign_server_approval_holds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not _raised(tmp_path, monkeypatch, comments=[approval("https://other.example")])


def test_approved_spec_claim_a_local_server_approval_with_no_lead_is_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _raised(tmp_path, monkeypatch, comments=[approval("https://local.example")])
    slashed = _raised(
        tmp_path,
        monkeypatch,
        comments=[approval("https://local.example")],
        base_url="https://local.example/",
    )
    assert slashed


def test_approved_spec_claim_a_newer_approval_replaces_an_older_foreign_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    older, newer = approval("https://other.example"), approval("https://local.example")
    assert _raised(tmp_path, monkeypatch, comments=[older, newer])


def test_approved_spec_claim_a_loop_hold_label_matches_in_any_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not _raised(tmp_path, monkeypatch, labels=(*SPEC, "Loop:Hold"))


def test_approved_spec_claim_a_link_with_no_server_is_not_a_foreign_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative `Session: /c/<id>` names no origin, so it is not another server's and the issue still raises."""
    assert _raised(tmp_path, monkeypatch, comments=[approval("")])


def test_approved_spec_claim_record_marks_reads_origin_and_claim() -> None:
    claimed, marks = omnigent_agent.record_marks(
        [_comment(approval("https://a.example")), _comment("Assigned: @x")]
    )
    assert claimed and marks == [("https://a.example", SID)]
    assert omnigent_agent.record_sessions([_comment(approval("https://a.example"))]) == {SID}
    assert omnigent_agent.record_marks([_comment("Assigned: @x"), _comment("Released: @x")]) == (
        False,
        [],
    )


def test_approved_spec_claim_approved_specs_skips_a_hold_label() -> None:
    held = _issue(1, labels=(*SPEC, "loop:hold"))
    events = omnigent_agent.approved_specs(
        "o/r", {}, issues=[held, _issue(2, labels=SPEC)], open_prs=[]
    )
    assert [line for _, line in events] == [
        "o/r: issue #2 has `approved:spec` with no open PR or active lead: dispatch its build"
    ]


_ = base  # the harness's autouse fixtures come in with this import
