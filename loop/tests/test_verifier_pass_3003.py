"""verifier_pass.py: the one predicate of a Codex verifier pass the repeat-pass guards share, with gatekeeper's rules (#3003)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "skills" / "engineering-loop" / "scripts")
)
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
    body: str = "Manual proof: verified on device.",
    login: str = "writer",
    updated_at: str | None = None,
) -> dict:
    item: dict = {"body": body, "user": {"login": login}}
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
