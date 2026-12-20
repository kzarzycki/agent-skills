"""scripts/loop.py brief: the verifier's first prompt carries the diff stat, the changed files and a tool-call budget, and
drops the PR body's spend lines (#2870). The gatekeeper's ports are a stand-in; the diff is a real one in a real clone."""

from __future__ import annotations

import contextlib
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_loop import loop


def git(where: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str, str]:
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    for key, value in (("user.email", "t@example.com"), ("user.name", "t")):
        git(work, "config", key, value)
    (work / "keep.txt").write_text("same\n")
    (work / "edit.py").write_text("a = 1\n")
    (work / "gone.md").write_text("bye\n")
    git(work, "add", "."), git(work, "commit", "-qm", "base")
    base = git(work, "rev-parse", "HEAD")
    (work / "edit.py").write_text("a = 2\nb = 3\n")
    (work / "new.py").write_text("c = 4\n")
    git(work, "rm", "-q", "gone.md"), git(work, "add", "."), git(work, "commit", "-qm", "change")
    monkeypatch.chdir(work)
    return work, base, git(work, "rev-parse", "HEAD")


def stand_in(
    monkeypatch: pytest.MonkeyPatch,
    base: str,
    head: str,
    body: str,
    base_ref: str = "main",
    reusable: object = lambda head: None,
    narrowing: object = lambda: None,
) -> None:
    pull = {
        "baseRefName": base_ref,
        "headRefOid": head,
        "title": "Change it",
        "body": body,
        "baseRepository": {"defaultBranchRef": {"name": "main"}},
        "closingIssuesReferences": {"nodes": [{"number": 2870}]},
        "labels": {"nodes": []},
    }
    fake = SimpleNamespace(
        __file__=str(Path(loop.gatekeeper.__file__)),
        Refused=loop.gatekeeper.Refused,
        Policy=loop.gatekeeper.Policy,
        yaml=loop.gatekeeper.yaml,
        yaml12=loop.gatekeeper.yaml12,
        pull_request=lambda number: pull,
        policy_from=lambda ref: contextlib.nullcontext(),
        project=lambda: (None, ""),
        toplevel=Path.cwd,
        conflicted=lambda number, ref, sha: [],
        passes=lambda found: [],
        merge_base=lambda ref, sha: base if ref == pull["baseRefName"] else "wrong-base",
        named=lambda text: [],
        check_setting=loop.gatekeeper.check_setting,
        read=loop.gatekeeper.read,
        section=lambda text, name: "",
        levels=lambda policy: {},
        no_ci=lambda policy: False,
        unforced=lambda found: None,
        overlaps=lambda number: [],
        reusable=reusable,
        narrowing=narrowing,
        merge_base_of=lambda ref, sha: base if ref == pull["baseRefName"] else "wrong-base",
        narrowed_to=lambda point, sha: contextlib.nullcontext(),
    )
    monkeypatch.setattr(loop, "gatekeeper", fake)


def test_the_brief_lists_the_changed_files_and_the_diff_stat(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    stand_in(monkeypatch, base, head, "Closes #2870\nSpec deviations: none\n")
    assert loop.brief(7, None, []) == 0
    out = capsys.readouterr().out
    assert "- Changed files (3, status then path):" in out
    assert "  M\tedit.py" in out and "  A\tnew.py" in out and "  D\tgone.md" in out
    assert "keep.txt" not in out  # a file the PR leaves alone is no part of its diff
    assert "- Diff stat (base to head):" in out and "3 files changed" in out


def test_the_brief_carries_a_tool_call_budget_and_drops_the_pr_bodys_spend_lines(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    body = "Closes #2870\nSpec deviations: none\nToken estimate: ~2M (two passes)\nTokens spent: 1.9M\n## Evidence\nran it\n"
    stand_in(monkeypatch, base, head, body)
    assert loop.brief(7, None, []) == 0
    out = capsys.readouterr().out
    assert f"- Budget: {loop.TOOL_CALL_BUDGET} tool calls" in out
    assert "Token estimate" not in out and "Tokens spent" not in out
    assert "Closes #2870" in out and "## Evidence" in out  # what a criterion can be about stays


def test_a_head_this_clone_lacks_is_fetched_and_a_failure_is_said_not_hidden(
    clone: tuple[Path, str, str],
) -> None:
    assert loop.diff_summary(clone[1], "0" * 40)[0].startswith("- Diff: not available here")


def test_the_brief_refuses_while_the_body_has_no_spec_deviations_line(
    clone: tuple[Path, str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, base, head = clone
    stand_in(monkeypatch, base, head, "Closes #629\n")
    with pytest.raises(loop.gatekeeper.Refused, match="Spec deviations:"):
        loop.brief(7, None, [])


def test_a_deviation_without_a_link_is_refused_and_one_with_a_link_or_none_passes(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    stand_in(monkeypatch, base, head, "Spec deviations:\n- drops the tracker's children\n")
    with pytest.raises(loop.gatekeeper.Refused, match="no link"):
        loop.brief(7, None, [])
    for body in (
        "Spec deviations:\n- drops the children, owner agreed in #630\n",
        "Spec deviations: none\n",
    ):
        stand_in(monkeypatch, base, head, body)
        assert loop.brief(7, None, []) == 0
    capsys.readouterr()


def test_a_stacked_pr_brief_names_the_merge_base_with_its_own_base_branch(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    stand_in(monkeypatch, base, head, "Spec deviations: none\n", base_ref="stack-base")
    assert loop.brief(7, None, []) == 0
    assert f"- Base: {base}" in capsys.readouterr().out


def test_the_brief_says_whether_the_head_has_a_recorded_gate_pass(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    stand_in(monkeypatch, base, head, "Spec deviations: none\n")
    loop.brief(7, None, [])
    assert "- Gates: no recorded pass on the head" in capsys.readouterr().out
    stand_in(monkeypatch, base, head, "Spec deviations: none\n", reusable=lambda h: {"time": "T1"})
    loop.brief(7, None, [])
    assert (
        "- Gates: passed on the head's tree at T1, recorded: don't rerun" in capsys.readouterr().out
    )


def test_the_gates_line_finds_a_narrowed_record_when_the_head_has_no_full_one(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """#4441: under `checks.affected` the worker's one record is the narrowed run `affected-tests --record` writes,
    keyed against the PR's merge base; the brief reads it there rather than saying the head has no recorded pass."""
    _, base, head = clone
    narrowed: list[tuple[str, str] | None] = [None]

    @contextlib.contextmanager
    def narrowed_to(point: str, sha: str) -> object:
        narrowed[0] = (point, sha)
        try:
            yield
        finally:
            narrowed[0] = None

    def reusable(sha: str) -> dict[str, str] | None:
        # only the narrowed record exists: against the merge base, of the head
        return {"time": "T2"} if narrowed[0] == (base, sha) else None

    stand_in(
        monkeypatch,
        base,
        head,
        "Spec deviations: none\n",
        reusable=reusable,
        narrowing=lambda: "mise run check-affected",
    )
    monkeypatch.setattr(loop.gatekeeper, "narrowed_to", narrowed_to)
    loop.brief(7, None, [])
    out = capsys.readouterr().out
    assert "- Gates: passed on the head's tree at T2, recorded: don't rerun" in out
    assert "no recorded pass" not in out


@pytest.mark.parametrize(
    ("body", "refused"),
    [
        ("Spec deviations:\n", True),  # a bare line lists nothing
        ("Spec deviations: drops the children\n", True),  # inline, no link
        ("Spec deviations: drops the children, see #630\n", False),
        (
            "Spec deviations:\n- drops it, owner said so at https://github.com/o/r/issues/1#issuecomment-2\n",
            False,
        ),  # a comment URL with no `#n` is a link too
        (
            "Spec deviations:\n- first, see #630\n- second has no link\n",
            True,
        ),  # one bad bullet refuses
        ("Spec deviations:\n- first, see #630\n- second, see #631\n", False),
        ("Spec deviations: none\n", False),
    ],
)
def test_deviations_gap_reads_inline_empty_url_and_multi_bullet_deviations(
    body: str, refused: bool
) -> None:
    assert (loop.deviations_gap(body) is not None) is refused


def test_the_gates_line_is_read_under_the_prs_own_base_policy(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    stand_in(monkeypatch, base, head, "Spec deviations: none\n", base_ref="stack-base")
    seen: list[str | None] = []
    active: list[str | None] = [None]

    @contextlib.contextmanager
    def policy_from(ref: str) -> object:
        active[0] = ref
        try:
            yield
        finally:
            active[0] = None

    monkeypatch.setattr(loop.gatekeeper, "policy_from", policy_from)
    monkeypatch.setattr(loop.gatekeeper, "reusable", lambda h: seen.append(active[0]) or None)
    loop.brief(7, None, [])
    capsys.readouterr()
    assert seen == ["stack-base"]


@pytest.mark.parametrize(
    ("body", "refused"),
    [
        (
            "Spec deviations: none\n- an unrelated list item\n",
            False,
        ),  # inline none ends the line (#3967)
        ("Spec deviations: none\n\n- an unrelated list item\n", False),
        (
            "Spec deviations:\n\n- an unrelated list item\n",
            True,
        ),  # a blank line ends the list: it lists nothing
        ("**Spec deviations:** none\n", False),  # the template's other labels' bold style
        ("**Spec deviations**: none\n", False),
        ("__Spec deviations:__ none\n", False),
        ("- Spec deviations: none\n", False),  # a bulleted label
        ("- **Spec deviations:** none\n- **Door:** two-way\n", False),
        ("- Spec deviations:\n  - narrows it, owner agreed in #630\n- Door: two-way\n", False),
        (
            "- Spec deviations:\n  - narrows it\n- Door: two-way\n",
            True,
        ),  # a nested bullet is a deviation
        (
            "- Spec deviations:\n- Door: two-way\n",
            True,
        ),  # a sibling bullet is no deviation: it lists nothing
        ("**Spec deviations:**\n- narrows it, see #630\n", False),
        ("Spec deviations: `none`\n", False),
        ("Spec deviations: the amendment the owner re-approved\n", True),
        ("```diff\n+  Spec deviations: none   # the template\n```\nSpec deviations: none\n", False),
        (
            "```diff\n Spec deviations: none\n```\n",
            True,
        ),  # a line quoted in a code block is not the body's
        ("~~~\nSpec deviations: none\n~~~\nSpec deviations: drops it\n", True),
        ("+ Spec deviations: none\n", True),  # a `+` line is a diff's, not a bullet
    ],
)
def test_deviations_gap_reads_inline_none_and_bold_or_bulleted_labels(
    body: str, refused: bool
) -> None:
    assert (loop.deviations_gap(body) is not None) is refused


def test_each_refusal_names_the_pr_body_and_the_last_approved_spec() -> None:
    missing = loop.deviations_gap("Closes #1\n")
    assert "PR body" in missing and "the report's line doesn't count" in missing
    assert "`Spec deviations: none`" in missing and "re-approved is `none`" in missing
    assert "PR body" in loop.deviations_gap("Spec deviations:\n")
    unlinked = loop.deviations_gap("Spec deviations: the amendment\n")
    assert "PR body" in unlinked and "re-approved in the spec is no deviation" in unlinked
    # inline none followed by bullets is never quoted back as a deviation called "none"
    assert loop.deviations_gap("Spec deviations: none\n- Door: two-way\n") is None


def test_the_deviations_command_checks_the_live_body_as_brief_will(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    stand_in(monkeypatch, base, head, "Closes #3967\n**Spec deviations:** none\n")
    assert loop.deviations(7) == 0
    assert "PR #7: the body's `Spec deviations:` line holds" in capsys.readouterr().out
    stand_in(monkeypatch, base, head, "Closes #3967\n")
    with pytest.raises(
        loop.gatekeeper.Refused, match=r"PR #7: the PR body has no `Spec deviations:`"
    ):
        loop.deviations(7)


def test_the_deviations_command_is_wired_and_exits_1_on_a_refusal(
    clone: tuple[Path, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, base, head = clone
    stand_in(monkeypatch, base, head, "Closes #3967\n")
    monkeypatch.setattr(loop.gatekeeper, "one_repo", lambda: None, raising=False)
    assert loop.main(["deviations", "7"]) == 1
    assert "no `Spec deviations:` line" in capsys.readouterr().out
    stand_in(monkeypatch, base, head, "Spec deviations: none\n")
    monkeypatch.setattr(loop.gatekeeper, "one_repo", lambda: None, raising=False)
    assert loop.main(["deviations", "7"]) == 0
