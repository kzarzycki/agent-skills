"""omnigent_agent.py: a Codex verifier start with no model or effort named sends none, and a second Codex
start on a head that already has a pass is refused, naming it (#2870)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent


def start(tmp_path: Path, role_file: Callable[[str], str], *more: str) -> list[str]:
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = [
        "start",
        "codex",
        "t",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    return [*argv, *more]


def test_a_codex_verifier_start_with_no_model_or_effort_sends_none(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    assert omnigent_agent.main(start(tmp_path, role_file)) == 0
    assert (og.overrides["s0"], og.efforts["s0"]) == (None, None)


def test_a_start_that_names_a_model_and_effort_keeps_them(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.chdir(tmp_path)
    argv = start(tmp_path, role_file, "--model", "gpt-6.1-sol", "--effort", "high")
    assert omnigent_agent.main(argv) == 0
    assert (og.overrides["s0"], og.efforts["s0"]) == ("gpt-6.1-sol", "high")


def test_a_pass_already_on_the_head_is_found_in_a_review_or_a_comment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(omnigent_agent, "_can_write", lambda login: login == "writer")
    head = "a" * 40
    review = {
        "user": {"login": "writer"},
        "commit_id": head,
        "body": "Verifier (codex/terra-6.1/med), pass 1",
    }
    comment = {
        "user": {"login": "writer"},
        "body": f"Head: {head}\n\nVerifier: codex/sol-6.1/high, pass 2\n",
    }
    assert omnigent_agent.earlier_codex_pass([review], [comment], head) == (
        "codex/sol-6.1/high",
        "2",
    )
    assert omnigent_agent.earlier_codex_pass([review], [], "b" * 40) is None  # a fix was pushed
    claude = {"commit_id": head, "body": "Verifier (claude, same-family), pass 1"}
    assert omnigent_agent.earlier_codex_pass([claude], [], head) is None


def test_the_refusal_names_the_earlier_pass_and_a_forge_that_cannot_answer_refuses_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = "c" * 40
    answers = {
        "repos/{owner}/{repo}/pulls/7": json.dumps({"head": {"sha": head}, "user": {"login": "a"}}),
        "user": json.dumps({"login": "b"}),
        "repos/{owner}/{repo}/pulls/7/reviews": json.dumps(
            [
                {
                    "user": {"login": "writer"},
                    "commit_id": head,
                    "body": "Verifier (codex/terra-6.1/med), pass 3",
                }
            ]
        ),
        "repos/{owner}/{repo}/issues/7/comments": "[]",
    }

    def gh(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, answers[cmd[-1]], "")

    monkeypatch.setattr(omnigent_agent.subprocess, "run", gh)
    monkeypatch.setattr(omnigent_agent, "_can_write", lambda login: login == "writer")
    why = omnigent_agent.codex_pass_on_head(7)
    assert why and "codex/terra-6.1/med, pass 3" in why and head[:12] in why
    assert omnigent_agent.codex_pass_on_head(None) is None

    def down(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(omnigent_agent.subprocess, "run", down)
    assert omnigent_agent.codex_pass_on_head(7) is None


def forge(monkeypatch: pytest.MonkeyPatch, head: str, reviews: list[dict]) -> None:
    answers = {
        "repos/{owner}/{repo}/pulls/7": json.dumps(
            {"head": {"sha": head}, "user": {"login": "author"}}
        ),
        "repos/{owner}/{repo}/pulls/7/reviews": json.dumps(reviews),
        "repos/{owner}/{repo}/issues/7/comments": "[]",
        "user": json.dumps({"login": "runner"}),
    }

    def gh(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            cmd, 0, answers[cmd[3] if cmd[-1] == ".permission" else cmd[-1]], ""
        )

    monkeypatch.setattr(omnigent_agent.subprocess, "run", gh)
    monkeypatch.setattr(omnigent_agent, "_can_write", lambda login: login == "writer")


def test_a_review_quoting_a_verdict_or_an_untrusted_heading_does_not_refuse_a_start_3003(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = "d" * 40
    heading = "Verifier (codex/terra-6.1/med), pass 1"
    by = lambda login, body: {"user": {"login": login}, "commit_id": head, "body": body}
    reviews = [
        by("author", f"Earlier run:\n\n{heading}\n"),
        by("author", f"> {heading}\n"),
        by("reader", heading),  # an org member who only reads
        by("stranger", heading),
    ]
    forge(monkeypatch, head, reviews)
    assert omnigent_agent.codex_pass_on_head(7) is None
    forge(monkeypatch, head, [*reviews, by("runner", heading)])  # the account running it is trusted
    why = omnigent_agent.codex_pass_on_head(7)
    assert why and "codex/terra-6.1/med, pass 1" in why


def test_the_start_guard_uses_the_shared_predicate_3003(monkeypatch: pytest.MonkeyPatch) -> None:
    head = "e" * 40
    forge(monkeypatch, head, [])
    shared = SimpleNamespace(earlier_codex_pass=lambda *a: ("codex/shared", "9"))
    monkeypatch.setattr(omnigent_agent, "_load_verifier_pass", lambda: shared)
    why = omnigent_agent.codex_pass_on_head(7)
    assert why and "codex/shared, pass 9" in why


def test_the_start_guard_loads_the_shared_predicate_from_the_loop_beside_it_4681(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The predicate is engineering-loop's (#4681), found where the host installed that skill, as the loop's other
    scripts this runner reads are; it reads the gatekeeper's folding.py, which both packages depend on."""
    monkeypatch.setattr(
        sys, "path", list(sys.path)
    )  # the loader puts the gatekeeper's folder on it
    root = Path(omnigent_agent.__file__).parents[4]
    for package in ("omnigent", "loop"):
        assert "kzarzycki/agent-skills/gatekeeper" in (root / package / "apm.yml").read_text()
    shared = omnigent_agent._load_verifier_pass()
    assert shared is not None
    assert Path(shared.__file__).parent.parent.name == "engineering-loop"
    assert shared.earlier_codex_pass([], [], "e" * 40) is None


def test_codex_pass_on_head_allows_evidence_reverify_after_satisfied_no_5470(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head = "f" * 40
    reviews = [
        {
            "user": {"login": "writer"},
            "commit_id": head,
            "submitted_at": "2026-12-27T01:00:00Z",
            "body": "Verifier (codex/terra-6.1/med), pass 1\nVERDICT: 0 blocker\nSATISFIED: no\n",
        }
    ]
    comments = [
        {
            "user": {"login": "author"},
            "created_at": "2026-12-27T01:05:00Z",
            "body": "Manual: simulator pass log.",
        }
    ]
    answers = {
        "repos/{owner}/{repo}/pulls/7": json.dumps(
            {"head": {"sha": head}, "user": {"login": "author"}}
        ),
        "repos/{owner}/{repo}/pulls/7/reviews": json.dumps(reviews),
        "repos/{owner}/{repo}/issues/7/comments": json.dumps(comments),
        "user": json.dumps({"login": "runner"}),
    }

    def gh(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, answers[cmd[-1]], "")

    monkeypatch.setattr(omnigent_agent.subprocess, "run", gh)
    monkeypatch.setattr(omnigent_agent, "_can_write", lambda login: login == "writer")
    assert omnigent_agent.codex_pass_on_head(7) is None

    # Earlier SATISFIED: yes followed by SATISFIED: no + proof still refuses
    answers["repos/{owner}/{repo}/pulls/7/reviews"] = json.dumps(
        [
            {
                "user": {"login": "writer"},
                "commit_id": head,
                "submitted_at": "2026-12-27T00:50:00Z",
                "body": "Verifier (codex/terra-6.1/med), pass 1\nVERDICT: 0 blocker\nSATISFIED: yes\n",
            },
            {
                "user": {"login": "writer"},
                "commit_id": head,
                "submitted_at": "2026-12-27T01:00:00Z",
                "body": "Verifier (codex/terra-6.1/med), pass 2\nVERDICT: 0 blocker\nSATISFIED: no\n",
            },
        ]
    )
    why_yes = omnigent_agent.codex_pass_on_head(7)
    assert why_yes and "codex/terra-6.1/med, pass 2" in why_yes

    # Removing the new comment restores the refusal
    answers["repos/{owner}/{repo}/pulls/7/reviews"] = json.dumps(reviews)
    answers["repos/{owner}/{repo}/issues/7/comments"] = "[]"
    why = omnigent_agent.codex_pass_on_head(7)
    assert why and "codex/terra-6.1/med, pass 1" in why


def test_codex_pass_on_head_validates_pr_metadata_and_verdict_value_5470(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PR-only `codex_pass_on_head` refuses blank reviews (vs literal []), empty `pull.user.login` even
    when the proof author has write permission, and absent/unknown `SATISFIED:` values (#5470)."""
    head = "f" * 40
    folded_no = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:00:00Z",
        "body": (
            f"## Verifier report\nHead: {head}\nVERDICT: 0 blocker\nSATISFIED: no\n\n"
            f"<details><summary>Details</summary>\n\n"
            f"Head: {head}\nSATISFIED: no\nVerifier: codex/sol-6.1/high, pass 1\n\n</details>\n"
        ),
    }
    proof = {
        "user": {"login": "writer"},
        "created_at": "2026-12-27T01:05:00Z",
        "body": "Manual: simulator pass log.",
    }

    def run_with(reviews_out: str, comments_out: str, author_login: str = "author") -> str | None:
        answers = {
            "repos/{owner}/{repo}/pulls/7": json.dumps(
                {"head": {"sha": head}, "user": {"login": author_login}}
            ),
            "repos/{owner}/{repo}/pulls/7/reviews": reviews_out,
            "repos/{owner}/{repo}/issues/7/comments": comments_out,
            "user": json.dumps({"login": "runner"}),
        }

        def gh(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(cmd, 0, answers[cmd[-1]], "")

        monkeypatch.setattr(omnigent_agent.subprocess, "run", gh)
        monkeypatch.setattr(omnigent_agent, "_can_write", lambda login: login == "writer")
        return omnigent_agent.codex_pass_on_head(7)

    # Blank reviews response with folded negative verdict in comments -> REFUSED
    why_blank = run_with("", json.dumps([folded_no, proof]))
    assert why_blank and "codex/sol-6.1/high, pass 1" in why_blank

    # Literal [] reviews response with folded negative verdict in comments -> ALLOWED
    assert run_with("[]", json.dumps([folded_no, proof])) is None

    # Empty pull.user.login with proof author having independent write permission -> REFUSED
    why_empty_author = run_with("[]", json.dumps([folded_no, proof]), author_login="")
    assert why_empty_author and "codex/sol-6.1/high, pass 1" in why_empty_author

    # Dated review with absent or unknown SATISFIED: value + newer proof -> REFUSED
    for body in (
        "Verifier (codex/terra-6.1/med), pass 1\nVERDICT: 0 blocker\n",
        "Verifier (codex/terra-6.1/med), pass 1\nVERDICT: 0 blocker\nSATISFIED: maybe\n",
    ):
        rev = {
            "user": {"login": "writer"},
            "commit_id": head,
            "submitted_at": "2026-12-27T01:00:00Z",
            "body": body,
        }
        why_bad = run_with(json.dumps([rev]), json.dumps([proof]))
        assert why_bad and "codex/terra-6.1/med, pass 1" in why_bad

    # Partial/malformed pagination after a usable first page or non-JSON reviews -> REFUSED
    for bad_reviews, bad_comments in (
        ("not-json", json.dumps([folded_no, proof])),
        ("{}", json.dumps([folded_no, proof])),
        ("[]", json.dumps([folded_no, proof]) + " not-json"),
        ("[]", json.dumps([folded_no, proof]) + "{}"),
    ):
        why_partial = run_with(bad_reviews, bad_comments)
        assert why_partial and "codex/sol-6.1/high, pass 1" in why_partial


def test_codex_pass_on_head_keeps_refusal_with_legacy_verifier_pass_signature_5470(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When an older `loop` package's `verifier_pass.earlier_codex_pass` lacks `allow_evidence_reverify`,
    incomplete metadata (e.g. blank comments) must not raise TypeError and swallow a recorded SATISFIED: yes pass."""
    head = "f" * 40
    sat_yes = {
        "user": {"login": "writer"},
        "commit_id": head,
        "submitted_at": "2026-12-27T01:00:00Z",
        "body": "Verifier (codex/terra-6.1/med), pass 1\nVERDICT: 0 blocker\nSATISFIED: yes\n",
    }
    answers = {
        "repos/{owner}/{repo}/pulls/7": json.dumps(
            {"head": {"sha": head}, "user": {"login": "author"}}
        ),
        "repos/{owner}/{repo}/pulls/7/reviews": json.dumps([sat_yes]),
        "repos/{owner}/{repo}/issues/7/comments": "",
        "user": json.dumps({"login": "runner"}),
    }

    def gh(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, answers[cmd[-1]], "")

    def legacy_earlier_codex_pass(reviews, comments, target_head, logins=(), writer=None):
        assert reviews and target_head == head
        return ("codex/terra-6.1/med", "1")

    legacy_shared = SimpleNamespace(
        earlier_codex_pass=legacy_earlier_codex_pass,
        can_write=lambda perm: perm.strip() in ("admin", "maintain", "write"),
    )
    monkeypatch.setattr(omnigent_agent.subprocess, "run", gh)
    monkeypatch.setattr(omnigent_agent, "_load_verifier_pass", lambda: legacy_shared)
    why = omnigent_agent.codex_pass_on_head(7)
    assert why and "codex/terra-6.1/med, pass 1" in why
