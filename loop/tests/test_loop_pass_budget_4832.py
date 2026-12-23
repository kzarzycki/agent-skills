"""The loop's verifier pass budget (#4832): `workflow.max_passes` in .agents/loop.yml (default 3), enforced by `loop.py
brief`, which starts no pass past the budget's one scoped pass. It counts only the passes the repo's family policy can
land (#4589) and those on commits the head contains (#4629). The gatekeeper counts none and reads no loop.yml."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest
from approvals_harness import BASE, HEAD, pull
from test_approvals import add, loop_md, verdict_on
from test_loop import gk, loop, offline  # noqa: F401 - the loop tests' autouse fixture

BUDGET = loop.MAX_PASSES_DEFAULT
CAP = BUDGET  # the names the moved tests used
GONE = "d" * 40
AUTHOR = "Closes #12.\nSpec deviations: none\n\nImpl: cc/sonnet-5.5/high · Session: https://x/c/1\n"


@pytest.fixture(autouse=True)
def default_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(loop, "workflow", dict)


def test_the_default_budget_is_three_and_workflow_sets_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert loop.max_passes() == 3
    monkeypatch.setattr(loop, "workflow", lambda: {"max_passes": 5})
    assert loop.max_passes() == 5


@pytest.mark.parametrize("bad", ["3 passes", 0, -1, True, 2.5])
def test_a_budget_that_is_no_whole_number_of_at_least_one_is_refused(
    monkeypatch: pytest.MonkeyPatch, bad: object
) -> None:
    monkeypatch.setattr(loop, "workflow", lambda: {"max_passes": bad})
    with pytest.raises(gk.Refused, match=r"`workflow\.max_passes` must be a whole number"):
        loop.max_passes()


def test_the_budget_reads_the_checkouts_loop_yml_never_the_gatekeeper_policy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.undo()
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "loop.yml").write_text("workflow:\n  max_passes: 2\n")
    monkeypatch.setattr(gk, "toplevel", lambda: tmp_path)
    assert loop.max_passes() == 2


def test_the_loop_states_the_default_budget() -> None:
    skill = " ".join((Path(loop.__file__).resolve().parents[1] / "SKILL.md").read_text().split())
    assert f"{loop.MAX_PASSES_DEFAULT} passes by default" in skill


def briefing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, last: int, body: str, budget: int | None = None
) -> int:
    monkeypatch.chdir(tmp_path)
    if budget is not None:
        monkeypatch.setattr(loop, "workflow", lambda: {"max_passes": budget})
    reviews = tuple(
        verdict_on("c" * 40, heading=f"Verifier (codex), pass {n}") for n in range(1, last + 1)
    )
    pr = pull(body=body, reviews=reviews)
    monkeypatch.setattr(gk, "pull_request", lambda _n: pr)
    monkeypatch.setattr(gk, "policy_from", lambda _ref: contextlib.nullcontext())
    monkeypatch.setattr(gk, "conflicted", lambda _pr, _ref, _head: [])
    monkeypatch.setattr(gk, "merge_base", lambda base, head: BASE)
    monkeypatch.setattr(gk, "project", lambda: (None, loop_md()))
    return loop.main(["brief", "7"])


def test_a_pass_past_the_scoped_one_is_refused_and_no_cap_line_lifts_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = "Closes #12.\nSpec deviations: none\n"
    assert briefing(monkeypatch, tmp_path, BUDGET + 1, body) == 1
    assert "pass 5 is past `workflow.max_passes` (3)" in capsys.readouterr().out
    assert briefing(monkeypatch, tmp_path, BUDGET + 1, body + "\nCap: #99\n") == 1


@pytest.mark.parametrize("last", [0, BUDGET - 1, BUDGET])
def test_the_passes_up_to_the_one_past_the_budget_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, last: int
) -> None:
    assert briefing(monkeypatch, tmp_path, last, "Closes #12.\nSpec deviations: none\n") == 0


def test_a_configured_budget_moves_the_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = "Closes #12.\nSpec deviations: none\n"
    assert briefing(monkeypatch, tmp_path, 2, body, budget=1) == 1
    assert "pass 3 is past `workflow.max_passes` (1)" in capsys.readouterr().out
    assert briefing(monkeypatch, tmp_path, 4, body, budget=5) == 0


# --- the family policy's passes (#4589)


def review(number: int, family: str, record: str = "") -> dict:
    heading = f"Verifier ({family}), pass {number}"
    made = verdict_on(HEAD, heading=heading)
    return made | {"body": made["body"] + (f"\nHarnesses: {record}\n" if record else "")}


def families(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    setting: str,
    families: list[tuple[str, str]],
) -> int:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gk, "writer", lambda _login: False)
    policy = add(loop_md(), "verifier", setting) if setting else loop_md()
    reviews = tuple(review(n, f, r) for n, (f, r) in enumerate(families, 1))
    pr = pull(body=AUTHOR, reviews=reviews)
    monkeypatch.setattr(gk, "pull_request", lambda _n: pr)
    monkeypatch.setattr(gk, "merge_base", lambda base, head: BASE)
    monkeypatch.setattr(gk, "project", lambda: (None, policy))
    monkeypatch.setattr(gk, "policy_from", lambda _ref: contextlib.nullcontext())
    monkeypatch.setattr(gk, "conflicted", lambda _pr, _ref, _head: [])
    return loop.main(["brief", "7"])


SAME = ("claude, same-family", "")
OTHER = ("codex/terra-6.1/med", "")


def test_required_ignores_four_same_family_passes_and_starts_the_fifth(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert families(monkeypatch, tmp_path, "cross_family: required\n", [SAME] * (CAP + 1)) == 0
    assert f"pass {CAP + 2}" in capsys.readouterr().out


def test_legacy_never_reads_as_required(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert families(monkeypatch, tmp_path, "same_family: never\n", [SAME] * (CAP + 1)) == 0


def test_other_family_passes_still_count_under_required(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert families(monkeypatch, tmp_path, "cross_family: required\n", [OTHER] * (CAP + 1)) == 1
    assert f"pass {CAP + 2} is past `workflow.max_passes`" in capsys.readouterr().out


def test_mixed_passes_count_only_the_landable_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ok = [SAME, OTHER, OTHER, OTHER]  # 3 count: the 5th pass may start
    assert families(monkeypatch, tmp_path, "cross_family: required\n", ok) == 0
    assert families(monkeypatch, tmp_path, "cross_family: required\n", [OTHER] * 4) == 1


def test_preferred_ignores_held_passes_and_counts_the_landable_ones(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    setting = "cross_family: preferred\n"
    assert families(monkeypatch, tmp_path, setting, [SAME] * (CAP + 1)) == 0
    proven = ("claude, same-family", "codex=unavailable (usage limit); claude=selected")
    assert families(monkeypatch, tmp_path, setting, [proven] * (CAP + 1)) == 1


def test_no_family_setting_counts_as_today(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert families(monkeypatch, tmp_path, "", [SAME] * (CAP + 1)) == 1


# --- passes on replaced commits (#4629)

ANC = "c" * 40


def over(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    passes: list[tuple[str, str]],
    body: str = "",
    setting: str = "",
) -> str | None:
    """over_budget's answer for the pass after `passes` (each a reviewed commit and family): HEAD is the head, ANC one of its
    ancestors, GONE a commit a force-push replaced."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gk, "writer", lambda _login: False)
    behind = {ANC: 0, GONE: 2}
    monkeypatch.setattr(gk, "compare", lambda base, _head: {"behind_by": behind[base]})
    reviews = tuple(
        verdict_on(commit, heading=f"Verifier ({family}), pass {n}")
        for n, (commit, family) in enumerate(passes, 1)
    )
    policy = add(loop_md(), "verifier", setting) if setting else loop_md()
    return loop.over_budget(pull(body=AUTHOR + body, reviews=reviews), len(passes) + 1, policy)


CODEX = "codex/terra-6.1/med"


def test_over_budget_passes_on_replaced_commits_restart_the_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert over(monkeypatch, tmp_path, [(GONE, CODEX)] * CAP + [(HEAD, CODEX)]) is None


def test_over_budget_every_replaced_pass_leaves_the_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    replaced = [(GONE, CODEX)] * CAP
    assert over(monkeypatch, tmp_path, replaced + [(ANC, CODEX)] * CAP) is None
    assert "past `workflow.max_passes`" in (
        over(monkeypatch, tmp_path, replaced + [(ANC, CODEX)] * (CAP + 1)) or ""
    )


def test_over_budget_passes_on_the_heads_ancestors_still_hit_the_cap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ancestors = [(ANC, CODEX)] * (CAP + 1)
    assert "past `workflow.max_passes`" in (over(monkeypatch, tmp_path, ancestors) or "")
    assert "past `workflow.max_passes`" in (
        over(monkeypatch, tmp_path, ancestors, body="Cap: #9\n") or ""
    )  # no PR line lifts the budget


def test_over_budget_a_replaced_pass_is_not_discounted_twice(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Under `cross_family: required` a replaced same-family pass leaves the count once, not as a replaced and an unlandable one."""
    passes = [(GONE, "claude, same-family")] + [(ANC, CODEX)] * CAP + [(ANC, CODEX)]
    found = over(monkeypatch, tmp_path, passes, setting="cross_family: required\n")
    assert "past `workflow.max_passes`" in (found or "")


def test_over_budget_a_commit_github_cannot_compare_counts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def broken(*_a: object) -> dict:
        raise RuntimeError("404")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gk, "writer", lambda _login: False)
    monkeypatch.setattr(gk, "compare", broken)
    reviews = tuple(
        verdict_on(GONE, heading=f"Verifier (codex), pass {n}") for n in range(1, CAP + 2)
    )
    assert "past `workflow.max_passes`" in (
        loop.over_budget(pull(body="", reviews=reviews), CAP + 2, None) or ""
    )
