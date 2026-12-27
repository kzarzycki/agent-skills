"""verifier_pass.py: the one predicate of a Codex verifier pass the repeat-pass guards share, with gatekeeper's rules (#3003)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills" / "engineering-loop" / "scripts")
)
sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "gatekeeper" / "skills" / "gatekeeper" / "scripts")
)
import folding
import verifier_pass as vp

HEAD = "a" * 40
HEADING = "Verifier (codex/terra-6.1/med), pass 1 on abc"
WRITERS = {"writer"}


def writes(login: str) -> bool:
    return login in WRITERS


def review(body: str, login: str = "writer", head: str = HEAD) -> dict:
    return {"commit_id": head, "body": body, "user": {"login": login}}


def found(reviews: list, comments: list = (), logins=(), head: str = HEAD):
    return vp.earlier_codex_pass(list(reviews), list(comments), head, logins, writes)


def test_a_review_that_only_quotes_a_verdict_is_no_pass() -> None:
    assert found([review(f"Looks fine to me.\n\n{HEADING}\n")]) is None
    assert found([review(f"> {HEADING}\n")]) is None
    assert (
        found([review(f"**{HEADING}**")]) is None
    )  # gatekeeper's passes() reads a bare heading too


def test_an_untrusted_account_with_the_heading_is_no_pass() -> None:
    assert found([review(HEADING, login="stranger")]) is None
    assert found([review(HEADING, login="reader")]) is None  # an org member who only reads


def test_a_real_pass_from_a_writer_the_pr_author_or_the_runner_counts() -> None:
    assert found([review(HEADING)]) == ("codex/terra-6.1/med", "1")
    mine = review(HEADING, login="me")
    assert found([mine], logins={"me"}) == ("codex/terra-6.1/med", "1")
    assert found([mine], logins={"you"}) is None
    assert found([review(HEADING)], head="b" * 40) is None  # a fix was pushed


def test_a_comment_counts_only_in_the_scripts_own_format_from_a_trusted_author() -> None:
    own = f"Head: {HEAD}\nVERDICT: 0 blocker\n\nVerifier: codex/sol-6.1/high, pass 2\n"
    assert found([], [review(own)]) == ("codex/sol-6.1/high", "2")
    assert found([], [review(own, login="stranger")]) is None
    folded = (
        f"## Verifier report\nHead: {HEAD}\nVERDICT: 0 blocker\n\n<details><summary>Details</summary>\n\n"
        f"Head: {HEAD}\nVerifier: codex/sol-6.1/high, pass 2\n\n</details>\n"
    )
    assert found([], [review(folded)]) == ("codex/sol-6.1/high", "2")
    late = f"I reran it.\nHead: {HEAD}\n\nVerifier: codex/sol-6.1/high, pass 2\n"
    assert found([], [review(late)]) is None


def test_another_family_is_no_codex_pass() -> None:
    assert found([review("Verifier (claude, same-family), pass 1")]) is None


def test_can_write_reads_collaborator_permissions() -> None:
    assert [vp.can_write(p) for p in ("admin\n", "maintain", "write", "triage", "read", "")] == [
        True,
        True,
        True,
        False,
        False,
        False,
    ]


def _verdict_review(
    satisfied: str,
    submitted_at: str | None,
    pass_num: int = 1,
    login: str = "writer",
    head: str = HEAD,
) -> dict:
    item: dict = {
        "commit_id": head,
        "body": f"Verifier (codex/terra-6.1/med), pass {pass_num} on abc\n\nVERDICT: 0 blocker\nSATISFIED: {satisfied}\n",
        "user": {"login": login},
    }
    if submitted_at is not None:
        item["submitted_at"] = submitted_at
    return item


def _evidence_comment(
    created_at: str | None,
    body: str = "Manual: verified on device.",
    login: str = "writer",
    updated_at: str | None = None,
    user_type: str | None = None,
) -> dict:
    user: dict = {"login": login}
    if user_type is not None:
        user["type"] = user_type
    item: dict = {"body": body, "user": user}
    if created_at is not None:
        item["created_at"] = created_at
    if updated_at is not None:
        item["updated_at"] = updated_at
    return item


def test_evidence_reverify_allowed_after_satisfied_no_and_newer_comment_5470() -> None:
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    proof = _evidence_comment("2026-12-27T01:05:00Z", login="author")
    assert found([v1], [proof], logins={"author"}) is None
    assert vp.evidence_reverify_at([v1], [proof], HEAD, {"author"}, writes) is not None


def test_evidence_reverify_allowed_for_folded_verifier_comment_5470() -> None:
    folded = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:00:00Z",
        "body": (
            f"## Verifier report\nHead: {HEAD}\nVERDICT: 0 blocker\nSATISFIED: no\n\n"
            f"<details><summary>Details</summary>\n\n"
            f"Head: {HEAD}\nSATISFIED: no\nVerifier: codex/sol-6.1/high, pass 1\n\n</details>\n"
        ),
    }
    proof = _evidence_comment("2026-12-27T01:05:00Z", login="writer")
    assert found([], [folded, proof]) is None


def test_evidence_reverify_refused_without_strictly_newer_trusted_comment_5470() -> None:
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    # no comment at all
    assert found([v1], []) == ("codex/terra-6.1/med", "1")
    # comment before or equal to verdict timestamp
    before = _evidence_comment("2026-12-27T00:59:59Z")
    same_ts = _evidence_comment("2026-12-27T01:00:00Z")
    assert found([v1], [before, same_ts]) == ("codex/terra-6.1/med", "1")
    # untrusted commenter after verdict
    stranger = _evidence_comment("2026-12-27T01:05:00Z", login="stranger")
    assert found([v1], [stranger]) == ("codex/terra-6.1/med", "1")
    # another verifier's report comment does not count as new evidence
    other_verifier = _evidence_comment(
        "2026-12-27T01:05:00Z",
        body="Verifier (claude/sonnet/med), pass 1 on abc\nSATISFIED: yes\n",
    )
    assert found([v1], [other_verifier]) == ("codex/terra-6.1/med", "1")


def test_evidence_reverify_refused_after_satisfied_yes_even_with_newer_comment_5470() -> None:
    v1 = _verdict_review("yes", "2026-12-27T01:00:00Z", pass_num=1)
    proof = _evidence_comment("2026-12-27T01:05:00Z")
    assert found([v1], [proof]) == ("codex/terra-6.1/med", "1")
    assert vp.evidence_reverify_at([v1], [proof], HEAD, (), writes) is None


def test_evidence_reverify_refused_when_verdict_timestamp_missing_or_ambiguous_5470() -> None:
    proof = _evidence_comment("2026-12-27T01:05:00Z")
    missing_ts = _verdict_review("no", None, pass_num=1)
    naive_ts = _verdict_review("no", "2026-12-27T01:00:00", pass_num=1)
    assert found([missing_ts], [proof]) == ("codex/terra-6.1/med", "1")
    assert found([naive_ts], [proof]) == ("codex/terra-6.1/med", "1")


def test_evidence_reverify_compares_against_latest_verdict_on_head_5470() -> None:
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    proof1 = _evidence_comment("2026-12-27T01:05:00Z")
    v2 = _verdict_review("no", "2026-12-27T01:10:00Z", pass_num=2)
    # no new comment after v2 -> refused, naming pass 2
    assert found([v1, v2], [proof1]) == ("codex/terra-6.1/med", "2")
    # new comment strictly after v2 -> allowed again
    proof2 = _evidence_comment("2026-12-27T01:15:00Z")
    assert found([v1, v2], [proof1, proof2]) is None


def test_evidence_reverify_rejects_status_edits_verifier_questions_and_untrusted_bots_5470() -> (
    None
):
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    # plain status update with no evidence marker
    status = _evidence_comment("2026-12-27T01:05:00Z", body="Still waiting for the simulator.")
    assert found([v1], [status]) == ("codex/terra-6.1/med", "1")
    # blank text
    blank = _evidence_comment("2026-12-27T01:05:00Z", body="   \n")
    assert found([v1], [blank]) == ("codex/terra-6.1/med", "1")
    # empty heading or quoted marker
    empty_heading = _evidence_comment("2026-12-27T01:05:00Z", body="## Evidence\n   ")
    quoted = _evidence_comment("2026-12-27T01:05:00Z", body="> Manual: quoted from issue")
    assert found([v1], [empty_heading, quoted]) == ("codex/terra-6.1/med", "1")
    # edited comment: created_at <= verdict, updated_at > verdict
    edited = _evidence_comment(
        "2026-12-27T00:50:00Z",
        body="Manual: edited after verdict.",
        updated_at="2026-12-27T01:05:00Z",
    )
    assert found([v1], [edited]) == ("codex/terra-6.1/med", "1")
    # cloud verifier question (even if it mentions Manual:)
    question = _evidence_comment(
        "2026-12-27T01:05:00Z",
        body=(
            "## Verifier question\nManual: can you confirm?\n\n"
            "<details><summary>Details</summary>\n\nManual: can you confirm?\n\n</details>\n"
        ),
    )
    assert found([v1], [question]) == ("codex/terra-6.1/med", "1")
    # bot matching PR author's login without write permission
    bot = _evidence_comment(
        "2026-12-27T01:05:00Z",
        body="Evidence: bot comment.",
        login="pr-bot[bot]",
        user_type="Bot",
    )
    assert found([v1], [bot], logins={"pr-bot[bot]"}) == ("codex/terra-6.1/med", "1")
    # valid documented markers are accepted
    for body in (
        "## Evidence\nSimulator pass log attached.",
        "Evidence: screenshot attached.",
        "Proof: run log 12345.",
        f"Head: {HEAD}\nManual: device passed. Log attached.",
    ):
        ok = _evidence_comment("2026-12-27T01:05:00Z", body=body, login="author")
        assert found([v1], [ok], logins={"author"}) is None


def test_evidence_reverify_folded_details_cannot_override_visible_satisfied_yes_5470() -> None:
    review_with_folded_example = {
        "commit_id": HEAD,
        "submitted_at": "2026-12-27T01:00:00Z",
        "user": {"login": "writer"},
        "body": (
            "Verifier (codex/terra-6.1/med), pass 1 on abc\n"
            "VERDICT: 0 blocker\nSATISFIED: yes\n\n"
            "<details><summary>Details</summary>\n\n"
            "Example failure line:\nSATISFIED: no\n\n"
            "</details>\n"
        ),
    }
    proof = _evidence_comment("2026-12-27T01:05:00Z")
    assert found([review_with_folded_example], [proof]) == ("codex/terra-6.1/med", "1")
    assert vp.evidence_reverify_at([review_with_folded_example], [proof], HEAD, (), writes) is None


def test_evidence_reverify_recognizes_same_family_and_earlier_yes_veto_5470() -> None:
    v1_no = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    v2_same_family_yes = {
        "commit_id": HEAD,
        "submitted_at": "2026-12-27T01:02:00Z",
        "user": {"login": "writer"},
        "body": "Verifier (codex/test/high, same-family), pass 2 on abc\nVERDICT: 0 blocker\nSATISFIED: yes\n",
    }
    proof = _evidence_comment("2026-12-27T01:05:00Z")
    assert found([v1_no, v2_same_family_yes], [proof]) == ("codex/test/high, same-family", "2")
    assert vp.evidence_reverify_at([v1_no, v2_same_family_yes], [proof], HEAD, (), writes) is None

    # cloud comment signature with `, same-family` also vetoes
    cloud_same_family_yes = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:02:00Z",
        "body": (
            f"## Verifier report\nHead: {HEAD}\nVERDICT: 0 blocker\nSATISFIED: yes\n\n"
            f"<details><summary>Details</summary>\n\n"
            f"Head: {HEAD}\nSATISFIED: yes\nVerifier: codex/test/high, same-family, pass 2\n\n</details>\n"
        ),
    }
    assert found([v1_no], [cloud_same_family_yes, proof]) == ("codex/test/high, same-family", "2")

    # earlier SATISFIED: yes followed by later SATISFIED: no + proof still vetoes
    v1_yes = _verdict_review("yes", "2026-12-27T01:00:00Z", pass_num=1)
    v2_no = _verdict_review("no", "2026-12-27T01:02:00Z", pass_num=2)
    assert found([v1_yes, v2_no], [proof]) == ("codex/terra-6.1/med", "2")
    assert vp.evidence_reverify_at([v1_yes, v2_no], [proof], HEAD, (), writes) is None


def test_evidence_reverify_refuses_ambiguous_ordering_or_undated_sibling_verdict_5470() -> None:
    # pass 2 at 01:01, proof at 01:05, folded pass 1 at 01:10 -> proof is older than pass 1
    v2_early = _verdict_review("no", "2026-12-27T01:01:00Z", pass_num=2)
    proof_mid = _evidence_comment("2026-12-27T01:05:00Z")
    v1_late_folded = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:10:00Z",
        "body": (
            f"## Verifier report\nHead: {HEAD}\nVERDICT: 0 blocker\nSATISFIED: no\n\n"
            f"<details><summary>Details</summary>\n\n"
            f"Head: {HEAD}\nSATISFIED: no\nVerifier: codex/sol-6.1/high, pass 1\n\n</details>\n"
        ),
    }
    assert found([v2_early], [proof_mid, v1_late_folded]) == ("codex/terra-6.1/med", "2")
    assert (
        vp.evidence_reverify_at([v2_early], [proof_mid, v1_late_folded], HEAD, (), writes) is None
    )
    # proof strictly after EVERY verdict timestamp (01:15 > 01:10) is permitted
    proof_late = _evidence_comment("2026-12-27T01:15:00Z")
    assert found([v2_early], [proof_mid, v1_late_folded, proof_late]) is None

    # same-number undated negative review beside a dated record fails closed
    v1_dated = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    v1_undated = _verdict_review("no", None, pass_num=1)
    assert found([v1_dated, v1_undated], [proof_late]) == ("codex/terra-6.1/med", "1")
    assert vp.evidence_reverify_at([v1_dated, v1_undated], [proof_late], HEAD, (), writes) is None


def test_evidence_reverify_rejects_partial_headings_empty_sections_and_multiline_labels_5470() -> (
    None
):
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    for bad_body in (
        "## Evidence pending\nStill running tests.",
        "## Evidence\n## Status\ntext",
        "## Evidence\n   \n## Status\ntext",
        "## Evidence\n\n  ## Status\nStill waiting.",
        "## Evidence\n\n##\nStill waiting.",
        "Manual:\n## Status\ntext",
        "Evidence:   \n## Status\ntext",
        "Proof:\n## Status\ntext",
        "- Manual:\n  next line only",
        "Template:\n```markdown\nManual: <paste simulator output here>\n```",
        "Template:\n~~~text\nEvidence: <placeholder>\n~~~",
        "Template:\n````markdown\n```\nManual: placeholder inside 4-backtick fence\n````",
        "```markdown\n## Evidence\nPlaceholder log\n```",
        "## Evidence\n```\n```\n## Status\nStill waiting.",
        "## Evidence\n<!-- paste result here -->",
        "## Evidence\n<!--\npaste simulator output here\n-->",
        "## Evidence\nManual: <!-- placeholder -->",
        "## Evidence\nManual:",
        "## Evidence\n- Evidence:   ",
        "## Evidence\n* Proof:",
        "## Evidence\n  - Manual: <!--\npaste simulator output here\n-->",
        "## Evidence\nManual:\u00a0<!-- hint -->",
        "## Evidence\n+ Proof: <!-- hint -->",
        "## Evidence\n1. Manual: <!-- hint -->",
        "## Evidence\n2) Evidence:\u00a0",
        "## Evidence\n\u00a0",
        f"## Evidence\nHead: {HEAD}",
        f"## Evidence\nHead: `{HEAD[:7]}`",
    ):
        c = _evidence_comment("2026-12-27T01:05:00Z", body=bad_body, login="author")
        assert found([v1], [c], logins={"author"}) == ("codex/terra-6.1/med", "1"), bad_body
        assert vp.evidence_reverify_at([v1], [c], HEAD, {"author"}, writes) is None

    # Complete ## Evidence heading with non-blank text or fenced log content IS accepted
    for good_body in (
        "## Evidence\nLog attached.\n## Status\nready for re-verify",
        "  ## Evidence\nSimulator pass log attached.",
        "## Evidence\nManual: checked output",
        "## Evidence\n+ Proof: run log 12345",
        "## Evidence\n1. Manual: verified on device",
        "+ Proof: passed",
        "1) Evidence: passed",
        "Manual:\u00a0passed",
        "## Evidence\n<!-- template -->\nManual: device passed",
        "## Evidence\n- Manual: <!-- hint -->\nSimulator passed.",
        "## Evidence\n1. Manual: <!-- hint -->\nSimulator passed.",
        "## Evidence\nManual:\u00a0<!-- hint -->\n```text\nPASS 12/12\n```",
        "## Evidence\nManual: <!-- hint -->\n```text\nPASS 12/12\n```",
        "## Evidence\n```text\nPASS 12/12\n```",
        "## Evidence\n```html\n<!-- log output -->\n```",
        "## Evidence\n~~~\nPASS 12/12\n~~~",
        "```foo`bar\nManual: verified on device.",
    ):
        good = _evidence_comment("2026-12-27T01:05:00Z", body=good_body, login="author")
        assert found([v1], [good], logins={"author"}) is None, good_body
        assert vp.evidence_reverify_at([v1], [good], HEAD, {"author"}, writes) is not None


def test_evidence_reverify_nested_and_unclosed_details_cannot_override_satisfied_yes_5470() -> None:
    proof = _evidence_comment("2026-12-27T01:05:00Z")
    # Real gatekeeper folding.fold() with a nested <details><summary>Log</summary>...</details>
    # followed by a fenced SATISFIED: no example inside Criteria
    folded_nested_body = folding.fold(
        "Verifier (codex/terra-6.1/med), pass 1 on abc",
        summary="VERDICT: 0 blocker\nSATISFIED: yes",
        details=(
            "### Criteria\n\n"
            "<details><summary>Log</summary>\n\ninner log output\n\n</details>\n\n"
            "Example failure:\n```\nSATISFIED: no\n```\n"
        ),
    )
    nested_review = {
        "commit_id": HEAD,
        "submitted_at": "2026-12-27T01:00:00Z",
        "user": {"login": "writer"},
        "body": folded_nested_body,
    }
    assert found([nested_review], [proof]) == ("codex/terra-6.1/med", "1")
    assert vp.evidence_reverify_at([nested_review], [proof], HEAD, (), writes) is None

    unclosed_review = {
        "commit_id": HEAD,
        "submitted_at": "2026-12-27T01:00:00Z",
        "user": {"login": "writer"},
        "body": (
            "Verifier (codex/terra-6.1/med), pass 1 on abc\n"
            "VERDICT: 0 blocker\nSATISFIED: yes\n\n"
            "<details><summary>Unclosed</summary>\nSATISFIED: no\n"
        ),
    }
    assert found([unclosed_review], [proof]) == ("codex/terra-6.1/med", "1")
    assert vp.evidence_reverify_at([unclosed_review], [proof], HEAD, (), writes) is None

    # Inline-coded </details> and fenced HTML </details> inside Criteria cannot close the fold
    for details_body in (
        "### Criteria\n\nClose tags like `</details>` must stay folded.\n\n```\nSATISFIED: no\n```\n",
        "### Criteria\n\n```html\n</details>\n```\n\nSATISFIED: no\n",
    ):
        folded_review = {
            "commit_id": HEAD,
            "submitted_at": "2026-12-27T01:00:00Z",
            "user": {"login": "writer"},
            "body": folding.fold(
                "Verifier (codex/terra-6.1/med), pass 1 on abc",
                summary="VERDICT: 0 blocker\nSATISFIED: yes",
                details=details_body,
            ),
        }
        assert found([folded_review], [proof]) == ("codex/terra-6.1/med", "1"), details_body
        assert vp.evidence_reverify_at([folded_review], [proof], HEAD, (), writes) is None


def test_evidence_reverify_rejects_mismatched_head_stamp_and_accepts_matching_or_unstamped_5470() -> (
    None
):
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    other_head = "b" * 40
    # Conflicting Head: stamp (full, short, backticked, or after proof) is ignored even with valid evidence markers
    for bad_body in (
        f"Head: {other_head}\nManual: verified on device.",
        f"Head: `{other_head}`\n## Evidence\nSimulator log attached.",
        f"Head: {other_head[:7]}\n## Evidence\nSimulator log attached.",
        f"Head: `{other_head[:7]}`\nManual: verified on device.",
        f"  Head: {other_head[:12]}\nProof: run log 12345.",
        f"Manual: verified on device.\nHead: {other_head[:7]}",
    ):
        c = _evidence_comment("2026-12-27T01:05:00Z", body=bad_body, login="author")
        assert found([v1], [c], logins={"author"}) == ("codex/terra-6.1/med", "1"), bad_body
        assert vp.evidence_reverify_at([v1], [c], HEAD, {"author"}, writes) is None

    # Matching full/short/backticked Head:, unstamped proof, and fenced Head: inside log are accepted
    for good_body in (
        "Manual: verified on device.",
        f"Head: {HEAD}\nManual: verified on device.",
        f"Head: `{HEAD}`\nManual: verified on device.",
        f"Head: {HEAD[:12]}\nManual: verified on device.",
        f"Head: `{HEAD[:7]}`\nManual: verified on device.",
        f"Head: {HEAD[:7].upper()}\nEvidence: screenshot attached.",
        f"## Evidence\n```text\nHead: {other_head}\nPASS\n```",
        f"## Evidence\n```text\nHead: `{other_head[:7]}`\nPASS\n```",
    ):
        c = _evidence_comment("2026-12-27T01:05:00Z", body=good_body, login="author")
        assert found([v1], [c], logins={"author"}) is None, good_body
        assert vp.evidence_reverify_at([v1], [c], HEAD, {"author"}, writes) is not None


def test_parse_json_arrays_rejects_partial_or_malformed_pagination_5470() -> None:
    assert vp.parse_json_arrays("[]") == []
    assert vp.parse_json_arrays('[{"a": 1}][{"b": 2}]') == [{"a": 1}, {"b": 2}]
    for bad in ("", "   ", "not-json", "{}", '[{"a": 1}] not-json', '[{"a": 1}]{}'):
        with pytest.raises((ValueError, TypeError)):
            vp.parse_json_arrays(bad)


def test_evidence_reverify_extreme_iso_timestamps_fail_closed_without_overflow_5470() -> None:
    for extreme in ("0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"):
        assert vp.parse_timestamp(extreme) is None
        bad_verdict = _verdict_review("no", extreme, pass_num=1)
        proof = _evidence_comment("2026-12-27T01:05:00Z")
        assert found([bad_verdict], [proof]) == ("codex/terra-6.1/med", "1")
        assert vp.evidence_reverify_at([bad_verdict], [proof], HEAD, (), writes) is None

        v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
        bad_proof = _evidence_comment(extreme)
        assert found([v1], [bad_proof]) == ("codex/terra-6.1/med", "1")
        assert vp.evidence_reverify_at([v1], [bad_proof], HEAD, (), writes) is None


def test_evidence_reverify_refuses_absent_or_unknown_satisfied_verdict_5470() -> None:
    proof = _evidence_comment("2026-12-27T01:05:00Z")
    absent = {
        "commit_id": HEAD,
        "submitted_at": "2026-12-27T01:00:00Z",
        "user": {"login": "writer"},
        "body": "Verifier (codex/terra-6.1/med), pass 1 on abc\nVERDICT: 0 blocker\n",
    }
    unknown = _verdict_review("maybe", "2026-12-27T01:00:00Z", pass_num=1)
    for review_item in (absent, unknown):
        assert found([review_item], [proof]) == ("codex/terra-6.1/med", "1")
        assert vp.evidence_reverify_at([review_item], [proof], HEAD, (), writes) is None


def test_evidence_reverify_inline_code_and_escaped_html_comment_openers_5470() -> None:
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    other_head = "b" * 40

    # Inline backtick code spans (including spans wrapped across soft line breaks within a paragraph
    # and multi-backtick spans containing an unmatched shorter interior backtick run) and escaped `\<!--`
    # must NOT open a multiline HTML comment that hides a conflicting Head: stamp on a following line (F17/F19).
    for bad_body in (
        f"Manual: checked rendering of `<!--` in the preview\n\nHead: {other_head[:7]}",
        f"Manual: checked rendering of `` `<!--` `` in the preview\n\nHead: {other_head[:7]}",
        f"Manual: checked `` literal ` <!-- `` in preview\n\nHead: {other_head[:7]}",
        f"Manual: checked `<!--\nexample` in preview\n\nHead: {other_head[:7]}",
        f"Manual: checked `example\nliteral <!--` in preview\n\nHead: {other_head[:7]}",
        f"Manual: checked `first line\nlonger prefix before <!-- middle\nx` in preview\n\nHead: {other_head[:7]}",
        f"Manual: checked `example\nliteral <!-- not a comment -->` in preview\n\nHead: {other_head[:7]}",
        f"Manual: checked rendering of `<!--` and `-->`\n\nHead: {other_head[:7]}",
        f"Manual: checked rendering of \\<!-- in the preview\n\nHead: {other_head[:7]}",
        f"Manual: preview passed\n\n> Checked `first\n> literal <!--` in preview\n\nHead: {other_head[:7]}",
        f"Manual: preview passed\n\n> Checked `first\n> literal <!-- middle\n> third` in preview\n\nHead: {other_head[:7]}",
        f"Manual: preview passed\n~~~<!-- info\nplaceholder\n~~~\nHead: {other_head[:7]}",
        "Unfinished `note\n\nliteral <!-- template for `device`\nManual: passed\n-->",
        "Unfinished `note\n## Checklist\nliteral <!-- template for `device`\nManual: passed\n-->",
        "## Notes about `device\nliteral <!-- template for `device`\nManual: passed\n-->",
        "Unfinished `note\n***\nliteral <!-- template for `device`\nManual: passed\n-->",
        "Unfinished `note\n===\nliteral <!-- template for `device`\nManual: passed\n-->",
        "Unfinished `note\n> quote\nliteral <!-- template for `device`\nManual: passed\n-->",
        "Unfinished `note\n- item\n  literal <!-- template for `device`\nManual: passed\n-->",
        "Unfinished `note\n1. item\n   literal <!-- template for `device`\nManual: passed\n-->",
        "- Unfinished `note\n    ## Checklist\n  literal <!-- template for `device`\nManual: passed\n-->",
        "- Unfinished `note\n    <!-- template for `device`\nManual: passed\n-->",
        "- first line\n  second `note\n    ## Checklist\n  literal <!-- template for `device`\nManual: passed\n-->",
        "10. Unfinished `note\n       ## Checklist\n    literal <!-- template for `device`\nManual: passed\n-->",
        "> - Unfinished `note\n>     ## Checklist\n>   literal <!-- template for `device`\nManual: passed\n-->",
        "> - First\n>\n>   Unfinished `note\n>     ## Checklist\n>   literal <!-- template for `device`\nManual: passed\n-->",
        "- First\n\n  Unfinished `note\n    ## Checklist\n  literal <!-- template for `device`\nManual: passed\n-->",
        "> 1. Unfinished `note\n> 2. literal <!-- template for `device`\nManual: passed\n-->",
        "> 1) Unfinished `note\n> 2) literal <!-- template for `device`\nManual: passed\n-->",
        "9. First\n10. Unfinished `note\n       ## Checklist\n    literal <!-- template for `device`\nManual: passed\n-->",
        "9. Unfinished `note\n10. literal <!-- template for `device`\nManual: passed\n-->",
        "> - Unfinished `note\n>\t  ## Checklist\n>   literal <!-- template for `device`\nManual: passed\n-->",
        "> -\tUnfinished `note\n>\t  ## Checklist\n>   literal <!-- template for `device`\nManual: passed\n-->",
        "- Unfinished `note\n\t## Checklist\n  literal <!-- template for `device`\nManual: passed\n-->",
        "- Unfinished `note\n\t<!-- template for `device`\n  Manual: passed\n  -->",
        "> First line\n> - Unfinished `note\n>     ## Checklist\n>   literal <!-- template for `device`\nManual: passed\n-->",
        "- First line\n  - Unfinished `note\n      ## Checklist\n    literal <!-- template for `device`\nManual: passed\n-->",
        "First line\n> 2. Unfinished `note\n>      ## Checklist\n>    literal <!-- template for `device`\nManual: passed\n-->",
        "- first line\nlazy second `note\n    ## Checklist\n  literal <!-- template for `device`\nManual: passed\n-->",
        "- first line\n===\nlazy `note\n    ## Checklist\n  literal <!-- template for `device`\nManual: passed\n-->",
        "-   \n  Unfinished `note\n    ## Checklist\n  literal <!-- template for `device`\nManual: passed\n-->",
        "-     code\n  Unfinished `note\n    ## Checklist\n  literal <!-- template for `device`\nManual: passed\n-->",
        f"Manual: OK\n> Unfinished `note\n===\n> literal <!--` in preview\n\nHead: {other_head[:7]}",
        f"Manual: OK\nFirst line\n2. Unfinished `note\n    ## Checklist\nliteral <!-- hidden `stale`\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\n- - -\n  Unfinished `note\n    ## Checklist\n  literal <!-- hidden `stale`\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\nUnfinished `note\n2. literal <!-- hidden `stale`\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\n1. outer `note\n   2. inside <!-- hidden `stale`\nHead: {other_head[:7]}\n-->",
        "> Unfinished `note\n> > literal <!-- template for `device`\nManual: passed\n-->",
        "> Unfinished `note\n> ## Checklist\n> literal <!-- template for `device`\nManual: passed\n-->",
        "Unfinished `note\n<!-- template for `device`\nManual: passed\n-->",
        "Unfinished `note\n~~~text\nManual: placeholder\nExample `device`\n~~~",
        "~~~<!-- info -->\nManual: placeholder\n~~~",
        "<!-- hint -->~~~text\nManual: placeholder\n~~~",
    ):
        c = _evidence_comment("2026-12-27T01:05:00Z", body=bad_body, login="author")
        assert found([v1], [c], logins={"author"}) == ("codex/terra-6.1/med", "1"), bad_body
        assert vp.evidence_reverify_at([v1], [c], HEAD, {"author"}, writes) is None

    # Inline code span (single-line or wrapped across soft line breaks) or escaped `\<!--` in introductory prose
    # must NOT hide a real proof line below, while real multiline HTML comments (including after an escaped
    # backslash or an unclosed backtick in an earlier paragraph or before a block-interrupting construct) still
    # strip hidden text.
    for good_body in (
        "Checked rendering of `<!--` in the preview\n\nManual: preview passed",
        "Checked rendering of `` `<!--` `` in the preview\n\nManual: preview passed",
        "Checked `<!--\nexample` in preview\n\nManual: preview passed",
        "Checked `example\nliteral <!--` in preview\n\nManual: preview passed",
        "Checked `first line\nlonger prefix before <!-- middle\nx` in preview\n\nManual: preview passed",
        "Checked `example\nliteral <!-- not a comment -->` in preview\n\nManual: preview passed",
        "Checked rendering of \\<!-- in the preview\n\nManual: preview passed",
        "> Checked `first\n> literal <!--` in preview\n\nManual: preview passed",
        "> Checked `first\n> literal <!-- middle\n> third` in preview\n\nManual: preview passed",
        "> Checked `first\nliteral <!--` in preview\n\nManual: preview passed",
        "> Unfinished `note\n===\n> literal <!--` in preview\n\nManual: preview passed",
        "Unfinished `note\n2. literal <!-- hidden `stale`\nManual: preview passed\n-->",
        "1. outer `note\n   2. inside <!-- hidden `stale`\nManual: preview passed\n-->",
        "> - First\n\n  Unfinished `note\n    ## Checklist\n  literal <!-- hidden `stale`\nManual: preview passed\n-->",
        "First line\n2. Unfinished `note\n    ## Checklist\nliteral <!-- hidden `stale`\nManual: preview passed\n-->",
        "- - -\n  Unfinished `note\n    ## Checklist\n  literal <!-- hidden `stale`\nManual: preview passed\n-->",
        "~~~<!-- info\nplaceholder\n~~~\nManual: preview passed",
        "## Evidence\nManual: `<!--` <!-- trailing hint -->",
        f"Manual: checked \\\\<!-- hidden stale stamp\nHead: {other_head[:7]}\n-->",
        f"Manual: unmatched ` backtick <!-- hidden stale stamp\nHead: {other_head[:7]}\n-->",
        f"Manual: unmatched ` backtick in paragraph 1\n\nliteral <!-- hidden `stale` stamp\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\nUnfinished `note\n## Checklist\nliteral <!-- hidden `stale` stamp\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\n## Notes about `device\nliteral <!-- hidden `stale` stamp\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\nUnfinished `note\n***\nliteral <!-- hidden `stale` stamp\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\nUnfinished `note\n===\nliteral <!-- hidden `stale` stamp\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\nUnfinished `note\n> quote\nliteral <!-- hidden `stale` stamp\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\nUnfinished `note\n- item\n  literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n- Unfinished `note\n    ## Checklist\n  literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n- Unfinished `note\n    <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n- first line\n  second `note\n    ## Checklist\n  literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n> - First\n>\n>   Unfinished `note\n>     ## Checklist\n>   literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n> 1. Unfinished `note\n> 2. literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n> - Unfinished `note\n>\t  ## Checklist\n>   literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n> Unfinished `note\n> > literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n> Unfinished `note\n> ## Checklist\n> literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\n> ## Notes about `device\n> literal <!-- hidden `stale` stamp\n  Head: {other_head[:7]}\n  -->",
        f"Manual: OK\nUnfinished `note\n<!-- hidden `stale` stamp\nHead: {other_head[:7]}\n-->",
    ):
        c = _evidence_comment("2026-12-27T01:05:00Z", body=good_body, login="author")
        assert found([v1], [c], logins={"author"}) is None, good_body
        assert vp.evidence_reverify_at([v1], [c], HEAD, {"author"}, writes) is not None


def test_evidence_reverify_hidden_stamps_verdict_ordering_and_comment_edits_5470() -> None:
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    other_head = "b" * 40

    # F13-hidden-stamp: a stale Head: stamp inside an HTML comment beside real proof must be ignored.
    for body in (
        f"<!-- Head: {other_head[:7]} -->\nManual: verified on device.",
        f"<!--\nHead: {other_head}\n-->\nManual: verified on device.",
    ):
        c = _evidence_comment("2026-12-27T01:05:00Z", body=body, login="author")
        assert found([v1], [c], logins={"author"}) is None, body
        assert vp.evidence_reverify_at([v1], [c], HEAD, {"author"}, writes) is not None

    proof = _evidence_comment("2026-12-27T01:05:00Z")

    # missing-state: latest-timestamp verdict has unknown/absent SATISFIED beside higher-numbered `no` pass.
    v2_no_early = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=2)
    v1_unknown_late = _verdict_review("maybe", "2026-12-27T01:02:00Z", pass_num=1)
    v1_absent_late = {
        "commit_id": HEAD,
        "submitted_at": "2026-12-27T01:02:00Z",
        "user": {"login": "writer"},
        "body": "Verifier (codex/terra-6.1/med), pass 1 on abc\nVERDICT: 0 blocker\n",
    }
    for bad_late in (v1_unknown_late, v1_absent_late):
        assert found([v2_no_early, bad_late], [proof]) == ("codex/terra-6.1/med", "2")
        assert vp.evidence_reverify_at([v2_no_early, bad_late], [proof], HEAD, (), writes) is None

    # highest-pass: highest-numbered verdict has unknown/absent SATISFIED beside later `no` pass.
    v2_unknown_early = _verdict_review("maybe", "2026-12-27T01:00:00Z", pass_num=2)
    v2_absent_early = {
        "commit_id": HEAD,
        "submitted_at": "2026-12-27T01:00:00Z",
        "user": {"login": "writer"},
        "body": "Verifier (codex/terra-6.1/med), pass 2 on abc\nVERDICT: 0 blocker\n",
    }
    v1_no_late = _verdict_review("no", "2026-12-27T01:02:00Z", pass_num=1)
    for bad_high in (v2_unknown_early, v2_absent_early):
        assert found([bad_high, v1_no_late], [proof]) == ("codex/terra-6.1/med", "2")
        assert vp.evidence_reverify_at([bad_high, v1_no_late], [proof], HEAD, (), writes) is None

    # Control for missing-state and highest-pass: two out-of-order `SATISFIED: no` verdicts allow proof after both.
    assert found([v2_no_early, v1_no_late], [proof]) is None
    assert vp.evidence_reverify_at([v2_no_early, v1_no_late], [proof], HEAD, (), writes) is not None

    # comment-edited: proof predating or equal to a verifier comment's `updated_at` is refused;
    # proof strictly after `updated_at` is allowed.
    edited_verdict = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:00:00Z",
        "updated_at": "2026-12-27T01:10:00Z",
        "body": (
            f"## Verifier report\nHead: {HEAD}\nVERDICT: 0 blocker\nSATISFIED: no\n\n"
            f"<details><summary>Details</summary>\n\n"
            f"Head: {HEAD}\nSATISFIED: no\nVerifier: codex/sol-6.1/high, pass 1\n\n</details>\n"
        ),
    }
    proof_before_edit = _evidence_comment("2026-12-27T01:05:00Z")
    proof_at_edit = _evidence_comment("2026-12-27T01:10:00Z")
    proof_after_edit = _evidence_comment("2026-12-27T01:15:00Z")
    assert found([], [edited_verdict, proof_before_edit]) == ("codex/sol-6.1/high", "1")
    assert (
        vp.evidence_reverify_at([], [edited_verdict, proof_before_edit], HEAD, (), writes) is None
    )
    assert found([], [edited_verdict, proof_at_edit]) == ("codex/sol-6.1/high", "1")
    assert vp.evidence_reverify_at([], [edited_verdict, proof_at_edit], HEAD, (), writes) is None
    assert found([], [edited_verdict, proof_after_edit]) is None
    assert (
        vp.evidence_reverify_at([], [edited_verdict, proof_after_edit], HEAD, (), writes)
        is not None
    )


def test_evidence_reverify_non_ascii_digits_and_container_edge_cases_5470() -> None:
    v1 = _verdict_review("no", "2026-12-27T01:00:00Z", pass_num=1)
    other_head = "b" * 40

    # F27: CommonMark ordered list markers allow only ASCII digits 0-9; non-ASCII digits (e.g. Arabic-Indic
    # `٢.` or fullwidth `２.`) must continue a paragraph rather than interrupting it or opening a list container.
    for good_body in (
        "1. Unfinished `note\n٢. literal <!-- hidden `stale`\nManual: preview passed\n-->",
        "1. Unfinished `note\n２. literal <!-- hidden `stale`\nManual: preview passed\n-->",
        "２. Unfinished `note\n    ## Checklist\nliteral <!-- hidden `stale`\nManual: preview passed\n-->",
    ):
        c = _evidence_comment("2026-12-27T01:05:00Z", body=good_body, login="author")
        assert found([v1], [c], logins={"author"}) is None, good_body
        assert vp.evidence_reverify_at([v1], [c], HEAD, {"author"}, writes) is not None

    for bad_body in (
        f"Manual: OK\n1. Unfinished `note\n٢. literal <!-- hidden `stale`\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\n1. Unfinished `note\n２. literal <!-- hidden `stale`\nHead: {other_head[:7]}\n-->",
        f"Manual: OK\n２. Unfinished `note\n    ## Checklist\nliteral <!-- hidden `stale`\nHead: {other_head[:7]}\n-->",
        "٢. Manual: preview passed",
        "２. Manual: preview passed",
    ):
        c = _evidence_comment("2026-12-27T01:05:00Z", body=bad_body, login="author")
        assert found([v1], [c], logins={"author"}) == ("codex/terra-6.1/med", "1"), bad_body
        assert vp.evidence_reverify_at([v1], [c], HEAD, {"author"}, writes) is None

    # F28 (blank-end & blank-quote): a blank line with an active list closes the open paragraph while keeping
    # the list container (without an enclosing quote), and an unquoted blank line closes an enclosing quote.
    assert vp._advance_containers("", [("list", 2)], True) == ([("list", 2)], "", False)
    assert vp._advance_containers("", [("quote", 0), ("list", 2)], True) == ([], "", False)
    assert vp._advance_containers(">", [("quote", 0), ("list", 2)], True) == (
        [("quote", 0), ("list", 2)],
        "",
        False,
    )

    # End-to-end blank-end: after `- First\n\n`, `  2. ` starts a nested list (indent 3) so `       ## Checklist`
    # has 2 inner spaces and interrupts the paragraph; keeping in_paragraph=True would block `2. ` from opening.
    blank_end_bad = (
        "- First\n\n  2. Unfinished `note\n       ## Checklist\n"
        "     literal <!-- template for `device`\nManual: passed\n-->"
    )
    c_blank_end = _evidence_comment("2026-12-27T01:05:00Z", body=blank_end_bad, login="author")
    assert found([v1], [c_blank_end], logins={"author"}) == ("codex/terra-6.1/med", "1")
    assert vp.evidence_reverify_at([v1], [c_blank_end], HEAD, {"author"}, writes) is None

    # End-to-end blank-quote: an unquoted blank line after `> - First` closes the quote and its list, so a new
    # `>   Unfinished` quote has no active list and `>     ## Checklist` (4 spaces) does NOT interrupt the paragraph.
    blank_quote_good = (
        "> - First\n\n>   Unfinished `note\n>     ## Checklist\n"
        ">   literal <!-- hidden `stale`\nManual: preview passed\n-->"
    )
    c_blank_quote = _evidence_comment("2026-12-27T01:05:00Z", body=blank_quote_good, login="author")
    assert found([v1], [c_blank_quote], logins={"author"}) is None
    assert vp.evidence_reverify_at([v1], [c_blank_quote], HEAD, {"author"}, writes) is not None

    # F28 (tab-consume & tab-residual): consuming 1 column of a tab after `>` at column 1 advances to column 2
    # with exactly 2 virtual spaces remaining (not 3 as if every tab were 4 columns, and not 0).
    assert vp._consume_columns(">\tx", 1, 1, 0, 1) == (2, 2, 2)
    assert vp._match_blockquote_prefix(">\tx", 0, 0, 0) == (2, 2, 2)

    # End-to-end tab-consume: `>\t ## Checklist` expands to 2 virtual + 1 literal = 3 spaces (ATX heading).
    tab_consume_bad = "> Unfinished `note\n>\t ## Checklist\n> literal <!-- template for `device`\nManual: passed\n-->"
    c_tab_consume = _evidence_comment("2026-12-27T01:05:00Z", body=tab_consume_bad, login="author")
    assert found([v1], [c_tab_consume], logins={"author"}) == ("codex/terra-6.1/med", "1")
    assert vp.evidence_reverify_at([v1], [c_tab_consume], HEAD, {"author"}, writes) is None

    # End-to-end tab-residual: `>\t  ## Checklist` expands to 2 virtual + 2 literal = 4 spaces (not ATX heading).
    tab_residual_good = (
        "> Unfinished `note\n>\t  ## Checklist\n"
        "> literal <!-- hidden `stale`\nManual: preview passed\n-->"
    )
    c_tab_residual = _evidence_comment(
        "2026-12-27T01:05:00Z", body=tab_residual_good, login="author"
    )
    assert found([v1], [c_tab_residual], logins={"author"}) is None
    assert vp.evidence_reverify_at([v1], [c_tab_residual], HEAD, {"author"}, writes) is not None
