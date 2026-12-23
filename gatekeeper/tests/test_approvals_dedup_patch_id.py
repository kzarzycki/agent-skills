"""#5181: one verifier pass per head and family (`record verdict`), and a verdict carried to a head whose diff against
the base has the same `git patch-id` with the required checks green (`same_patch`)."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals

HEAD = "a" * 40
BODY = "".join(f"line {n}\n" for n in range(1, 11))
Repo = Callable[..., str]


def review(
    family: str,
    number: int,
    commit: str = HEAD,
    satisfied: str = "yes",
    majors: int = 0,
    unrun: str = "",
) -> dict[str, Any]:
    return {
        "body": f"Verifier ({family}), pass {number} on {commit[:7]}.\n\n{unrun}\n"
        f"VERDICT: 0 blocker, {majors} major, 0 minor\nSATISFIED: {satisfied}\nRisk: low",
        "commit": {"oid": commit},
        "author": {"login": "worker"},
        "submittedAt": "2026-01-01T00:00:00Z",
    }


def pull_with(*reviews: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "number": 7,
        "author": {"login": "worker"},
        "headRefOid": HEAD,
        "baseRefOid": "b" * 40,
        "baseRefName": "main",
        "reviews": {"totalCount": len(reviews), "nodes": list(reviews)},
        "reviewThreads": {"nodes": []},
        **extra,
    }


@pytest.fixture
def posting(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., tuple[int, int]]:
    """`posting(earlier reviews, heading, *flags)` records that report: (exit code, reviews posted)."""

    def record(earlier: tuple[dict[str, Any], ...], heading: str, *flags: str) -> tuple[int, int]:
        family, number = heading.split()
        report = tmp_path / "report.md"
        report.write_text(
            f"# Verifier report: PR #7, pass {number}\n\nVerifier: {family}, pass {number}\n\n"
            f"## Criteria\n\n- It works.\n\n## Correctness\n\nHead: {HEAD}\n"
            "VERDICT: 0 blocker, 0 major, 0 minor\nSATISFIED: yes\nRisk: low — a fixture\n"
        )
        posted: list[int] = []
        monkeypatch.setattr(approvals, "pull_request", lambda _n: pull_with(*earlier))
        monkeypatch.setattr(approvals, "viewer", lambda: "worker")
        monkeypatch.setattr(approvals, "diff_lines", lambda *_a: {})
        monkeypatch.setattr(approvals, "post_review", lambda pr, _r: posted.append(pr))
        monkeypatch.setattr(approvals, "hand_over", lambda _n: None)
        monkeypatch.setattr(approvals, "check_mutants", lambda *_a: None)
        code = approvals.main(["record", "verdict", "7", str(report), *flags])
        return code, len(posted)

    return record


def test_a_second_pass_of_a_family_on_one_head_is_refused_unless_forced(
    posting: Callable[..., tuple[int, int]], capsys: pytest.CaptureFixture[str]
) -> None:
    earlier = (review("claude", 1, satisfied="no", majors=1),)
    assert posting(earlier, "claude 2") == (1, 0)
    assert "pass 1 of the claude family already reviewed" in capsys.readouterr().out
    assert posting(earlier, "claude 2", "--force") == (0, 1)


@pytest.mark.parametrize(
    "earlier, heading",
    [
        ((review("codex", 1),), "claude 2"),  # another family
        ((review("claude", 1, commit="c" * 40),), "claude 2"),  # another head
        ((review("claude", 1),), "claude 1"),  # a rewrite of the same pass
        (
            (review("claude", 1, satisfied="no", unrun="Not run: e2e, owner action: plug it in"),),
            "claude 2",
        ),  # the gate asks for the next pass once the owner acted
    ],
)
def test_a_pass_that_repeats_nothing_is_posted(
    posting: Callable[..., tuple[int, int]], earlier: tuple[dict[str, Any], ...], heading: str
) -> None:
    assert posting(earlier, heading) == (0, 1)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repo:
    """`repo(*git args)` runs git in a fresh repo whose `main` holds app.py; required check `check` is green."""
    monkeypatch.chdir(tmp_path)
    who = ("-c", "commit.gpgsign=false", "-c", "user.name=T", "-c", "user.email=t@example.com")

    def run(*args: str) -> str:
        return subprocess.run(
            ["git", *who, *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def write(name: str, text: str, message: str) -> str:
        (tmp_path / name).write_text(text)
        run("add", "-A")
        run("commit", "-qm", message)
        return run("rev-parse", "HEAD")

    run("init", "-q", "-b", "main")
    write("app.py", BODY, "base")
    run.write = write  # type: ignore[attr-defined]
    monkeypatch.setattr(approvals, "viewer", lambda: "worker")
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"check"})
    monkeypatch.setattr(approvals, "ran", lambda *_a: [])
    return run


def squashed_onto_moved_main(repo: Repo, change: str = "b\n") -> tuple[str, str, str]:
    """A two-commit PR, then squashed into one on a moved main: (old head, new head, tip). `change` is what the
    squashed head writes where the old one wrote "b\\n"."""
    repo("switch", "-qc", "feature")
    repo.write("app.py", BODY.replace("line 10\n", "line 10, feature\n"), "one")  # type: ignore[attr-defined]
    old = repo.write("b.txt", "b\n", "two")  # type: ignore[attr-defined]
    repo("switch", "-q", "main")
    tip = repo.write("other.txt", "main moved\n", "main moves")  # type: ignore[attr-defined]
    repo("switch", "-qc", "squashed")
    repo("merge", "-q", "--squash", "feature")
    Path("b.txt").write_text(change)
    repo("add", "-A")
    repo("commit", "-qm", "both")
    return old, repo("rev-parse", "HEAD"), tip


def carried(old: str, head: str, tip: str, **verdict: Any) -> tuple[str, list[str]] | str | None:
    pull = pull_with(review("codex", 1, commit=old, **verdict), headRefOid=head, baseRefOid=tip)
    return approvals.carried(pull, None, old)


def test_an_unchanged_patch_carries_the_clean_verdict(repo: Repo) -> None:
    old, head, tip = squashed_onto_moved_main(repo)
    assert approvals.catch_up(pull_with(headRefOid=head, baseRefOid=tip), old) is None
    found = carried(old, head, tip)
    assert isinstance(found, tuple) and found[0] == old and "git patch-id" in found[1][0]


@pytest.mark.parametrize("change", ["b, edited\n", "  b\n"])
def test_a_modified_patch_carries_nothing(repo: Repo, change: str) -> None:
    assert carried(*squashed_onto_moved_main(repo, change)) is None


@pytest.mark.parametrize("verdict", [{"satisfied": "no"}, {"majors": 1}])
def test_an_unclean_verdict_carries_nothing(repo: Repo, verdict: dict[str, Any]) -> None:
    assert carried(*squashed_onto_moved_main(repo), **verdict) is None


@pytest.mark.parametrize("required, waiting", [(set(), []), ({"check"}, ["check is red"])])
def test_an_unchanged_patch_without_green_required_checks_carries_nothing(
    repo: Repo, monkeypatch: pytest.MonkeyPatch, required: set[str], waiting: list[str]
) -> None:
    shas = squashed_onto_moved_main(repo)
    monkeypatch.setattr(approvals, "required_checks", lambda _base: required)
    monkeypatch.setattr(approvals, "ran", lambda *_a: waiting)
    assert carried(*shas) is None


def test_a_changed_mode_or_binary_file_changes_the_fingerprint(repo: Repo) -> None:
    base = repo("rev-parse", "HEAD")
    Path("blob.bin").write_bytes(b"\0one")
    repo("add", "-A")
    repo("commit", "-qm", "one")
    one = repo("rev-parse", "HEAD")
    Path("blob.bin").write_bytes(b"\0two")
    repo("commit", "-qam", "two")
    two = repo("rev-parse", "HEAD")
    repo("update-index", "--chmod=+x", "app.py")
    repo("commit", "-qm", "mode")
    mode = repo("rev-parse", "HEAD")
    prints = [approvals.patch_fingerprint(base, head) for head in (one, two, mode)]
    assert len(set(prints)) == 3
    assert approvals.patch_fingerprint(base, base) is None
