"""The cap counts only the verifier passes the repo's family policy can land (#4589): a pass of the author's own family
under `cross_family: required`, or under `preferred` with no valid `Harnesses:` proof, is not one of the cap's passes."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import BASE, HEAD, approvals, pull
from test_approvals import add, loop_md, verdict_on

AUTHOR = "Closes #12.\nSpec deviations: none\n\nImpl: cc/sonnet-5.5/high · Session: https://x/c/1\n"
UNAVAILABLE = "codex=unavailable (usage limit); agy=unavailable (quota); claude=selected"
CAP = approvals.cap(None)


def review(number: int, family: str, record: str = "") -> dict:
    heading = f"Verifier ({family}), pass {number}"
    made = verdict_on(HEAD, heading=heading)
    return made | {"body": made["body"] + (f"\nHarnesses: {record}\n" if record else "")}


def briefing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    setting: str,
    families: list[tuple[str, str]],
) -> int:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    loop = add(loop_md(), "verifier", setting) if setting else loop_md()
    reviews = tuple(review(n, f, r) for n, (f, r) in enumerate(families, 1))
    pr = pull(body=AUTHOR, reviews=reviews)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "merge_base", lambda base, head: BASE)
    monkeypatch.setattr(approvals, "project", lambda: (None, loop))
    return approvals.main(["brief", "7"])


SAME = ("claude, same-family", "")
OTHER = ("codex/terra-6.1/med", "")


def test_required_ignores_four_same_family_passes_and_starts_the_fifth(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert briefing(monkeypatch, tmp_path, "cross_family: required\n", [SAME] * (CAP + 1)) == 0
    assert f"pass {CAP + 2}" in capsys.readouterr().out


def test_legacy_never_reads_as_required(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert briefing(monkeypatch, tmp_path, "same_family: never\n", [SAME] * (CAP + 1)) == 0


def test_other_family_passes_still_count_under_required(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert briefing(monkeypatch, tmp_path, "cross_family: required\n", [OTHER] * (CAP + 1)) == 1
    assert f"pass {CAP + 2} is past the cap" in capsys.readouterr().out


def test_mixed_passes_count_only_the_landable_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ok = [SAME, OTHER, OTHER, OTHER]  # 3 count: the 5th pass may start
    assert briefing(monkeypatch, tmp_path, "cross_family: required\n", ok) == 0
    assert briefing(monkeypatch, tmp_path, "cross_family: required\n", [OTHER] * 4) == 1


def test_preferred_without_proof_ignores_same_family_passes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert briefing(monkeypatch, tmp_path, "cross_family: preferred\n", [SAME] * (CAP + 1)) == 0


def test_preferred_with_valid_proof_counts_as_today(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    proven = [("claude, same-family", UNAVAILABLE)] * (CAP + 1)
    assert briefing(monkeypatch, tmp_path, "cross_family: preferred\n", proven) == 1
    assert "past the cap" in capsys.readouterr().out


def test_no_family_setting_counts_as_today(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert briefing(monkeypatch, tmp_path, "", [SAME] * (CAP + 1)) == 1
