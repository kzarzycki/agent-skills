"""`gatekeeper.py lint-pr`, the `pr_lint` policy block, and `check merge`, `land` and `check ready` asking the one
pr_text() (#5775). pr_lint.py's rules are test_pr_lint.py's."""

from __future__ import annotations

import io
import json
import sys
from typing import Any

import pytest
from approvals_harness import approvals, approved, note, pull

# read before the harness's door_unasked turns it off for the modules that judge other rules
DEFAULTS = dict(approvals.PR_LINT_DEFAULTS)
GOOD = "## Evidence\n\nran it\n\nSpec deviations: none\n\n**Door:** two-way\n"
NO_DOOR = GOOD.replace("**Door:** two-way\n", "")
DOOR = "PR #7: its body has no `**Door:**` line"
LANE = "bot_lanes:\n  release:\n    branch: release/\n    paths: ['*.md']\n"


@pytest.fixture(autouse=True)
def door_asked(door_unasked: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "PR_LINT_DEFAULTS", DEFAULTS)


def policy(text: str = "") -> Any:
    return approvals.Policy(text)


def by(pr: dict[str, Any], login: str, kind: str = "Bot") -> dict[str, Any]:
    return pr | {"author": {"login": login, "__typename": kind}}


def merge_lines(pr: dict[str, Any], loop: str | None) -> list[str]:
    return [line for line in approvals.proofs("merge", pr, [approved(1)], loop) if "Door" in line]


def test_a_pr_with_no_door_is_refused_at_merge_with_no_policy_set() -> None:
    for loop in (None, policy()):
        (line,) = merge_lines(pull(body=NO_DOOR), loop)
        assert line.startswith(DOOR) and "write `**Door:** two-way`" in line
        assert merge_lines(pull(body=GOOD), loop) == []


def test_the_build_point_asks_no_door() -> None:
    assert not [
        x for x in approvals.proofs("build", pull(body=NO_DOOR), [], policy()) if "Door" in x
    ]


def test_an_unreadable_body_is_refused_at_merge() -> None:
    (line,) = merge_lines(pull() | {"body": None}, policy())
    assert "could not be read" in line


@pytest.mark.parametrize(("mode", "said"), [("warn", True), ("off", False)])
def test_warn_prints_and_passes_and_off_says_nothing_but_evidence_stays_held(
    mode: str, said: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    loop = policy(f"pr_lint:\n  mode: {mode}\n")
    assert merge_lines(pull(body=NO_DOOR), loop) == []
    assert ("PR #7: pr_lint error DOOR-001: its body has no" in capsys.readouterr().err) is said
    assert approvals.pr_text_gaps(pull(body="x"), loop, set()) == [
        "PR #7: its body has no `## Evidence` section with content"
    ]
    assert approvals.pr_text_gaps(pull(body="x"), loop, {"evidence"}) == []


def test_a_missing_deviations_line_is_printed_and_never_holds_the_merge(
    capsys: pytest.CaptureFixture[str],
) -> None:
    body = GOOD.replace("Spec deviations: none\n", "")
    assert approvals.pr_text_gaps(pull(body=body), policy(), set()) == []
    assert "pr_lint warning DEV-001" in capsys.readouterr().err
    assert (
        approvals.pr_text_gaps(pull(body=body), policy("spec:\n  required: false\n"), set()) == []
    )
    assert "DEV-001" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "login", "kind", "held"),
    [
        ("", "dependabot", "Bot", False),
        ("", "renovate[bot]", "User", False),
        ("", "dependabot", "User", True),  # a person's account of a bot's name
        ("pr_lint:\n  exempt_bots: ['Dependabot[bot]']\n", "dependabot", "Bot", False),
        ("pr_lint:\n  exempt_bots: [dependabot]\n", "renovate", "Bot", True),
        ("pr_lint:\n  exempt_bots: []\n", "dependabot", "Bot", True),
    ],
)
def test_a_bots_pr_is_exempt_unless_the_policy_names_the_others(
    text: str, login: str, kind: str, held: bool
) -> None:
    assert bool(merge_lines(by(pull(body=NO_DOOR), login, kind), policy(text))) is held


def test_a_deleted_accounts_pr_is_held() -> None:
    assert merge_lines(pull(body=NO_DOOR) | {"author": None}, policy())


def release(*files: str, branch: str = "release/1", fork: bool = False) -> dict[str, Any]:
    return pull(body=NO_DOOR, files=files) | {"headRefName": branch, "isCrossRepository": fork}


@pytest.mark.parametrize(
    ("pr", "held"),
    [
        (release("CHANGELOG.md", "a/CHANGELOG.md"), False),
        (release("CHANGELOG.md", "app.py"), True),  # a file outside the lane's paths
        (release("CHANGELOG.md", branch="fix/release/1"), True),
        (release("CHANGELOG.md", fork=True), True),  # a fork may name any branch
        (release(), True),  # the files can't be read, or there are none
    ],
)
def test_a_branch_lanes_pr_is_exempt_inside_its_paths(pr: dict[str, Any], held: bool) -> None:
    assert bool(merge_lines(pr, policy(LANE))) is held


@pytest.mark.parametrize(
    ("old", "held"),
    [
        ("docs/CHANGELOG.md", False),  # moved inside the lane's paths
        ("src/critical.py", True),  # moved into them from outside
        (None, True),  # GitHub gives no old name
    ],
)
def test_a_branch_lanes_pr_is_judged_on_a_moved_files_old_name_too(
    old: str | None, held: bool
) -> None:
    pr = release("CHANGELOG.md")
    pr["files"]["nodes"][0]["changeType"] = "RENAMED"
    pr["changes"] = [{"filename": "CHANGELOG.md", "previous_filename": old, "status": "renamed"}]
    assert bool(merge_lines(pr, policy(LANE))) is held


def test_a_lane_named_by_login_exempts_no_person() -> None:
    lane = "bot_lanes:\n  worker:\n    paths: ['*.md']\n"
    assert merge_lines(release("CHANGELOG.md"), policy(lane))


def test_lint_pr_proves_no_release_tag_to_exempt_a_lane(live, monkeypatch) -> None:
    """A tag pin's proof takes minutes, and a text rule's exemption needs none."""
    monkeypatch.setattr(approvals, "laning", lambda *_a: pytest.fail("a lane was proven"))
    live["policy"], live["pr"] = LANE, release("CHANGELOG.md")
    assert approvals.main(["lint-pr", "7"]) == 0


def test_merge_land_and_ready_ask_the_one_function(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[Any] = []
    real = approvals.pr_lint.lint

    def lint(body: Any, **options: Any) -> Any:
        asked.append(body)
        return real(body, **options)

    monkeypatch.setattr(approvals.pr_lint, "lint", lint)
    monkeypatch.setattr(approvals, "project", lambda: (None, policy()))
    monkeypatch.setattr(approvals, "closing_issues", lambda _pr: [approved(1)])
    monkeypatch.setattr(approvals, "judge_with_base", lambda *_a, **_k: None)
    pr = pull(body=NO_DOOR)
    lines, _ = approvals.proof_gaps(pr, None, policy())  # land's
    assert [x for x in lines if x.startswith(DOOR)] and asked == [NO_DOOR]
    assert approvals.checked("merge", pr, write=False) == 1
    assert DOOR in capsys.readouterr().out and asked == [NO_DOOR] * 2
    assert approvals.checked("ready", pr) == 1
    assert capsys.readouterr().out.startswith(DOOR) and asked == [NO_DOOR] * 3
    assert approvals.checked("ready", pull(body=GOOD)) == 0


# ---- the verb


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """PR #7 under a policy a test sets, on a port recording each comment posted and edited."""
    parented = approved(1) | {"parent": {"number": 99}}
    state: dict[str, Any] = {
        "policy": "",
        "posted": [],
        "edited": [],
        "pr": pull(body=GOOD),
        "issues": [parented],
    }
    monkeypatch.setattr(approvals, "project", lambda: (None, policy(state["policy"])))
    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: state["pr"])
    monkeypatch.setattr(approvals, "closing_issues", lambda _pr: state["issues"])

    def post(_n: int, body: str) -> None:
        state["posted"].append(body)
        state["pr"]["comments"]["nodes"].append(note(body))

    def edit(_n: int, comment_id: str, body: str) -> None:
        state["edited"].append(body)
        for found in state["pr"]["comments"]["nodes"]:
            if found["id"] == comment_id:
                found["body"] = body

    monkeypatch.setattr(approvals, "comment", post)
    monkeypatch.setattr(approvals, "edit_comment", edit)
    return state


def test_lint_pr_keeps_one_sticky_comment(live, capsys) -> None:
    run = ["lint-pr", "7", "--post-comment"]
    assert approvals.main(run) == 0
    assert live["posted"] == [] and "sticky comment not posted (clean)" in capsys.readouterr().out
    live["pr"]["body"] = NO_DOOR
    assert approvals.main(run) == 1
    out = capsys.readouterr().out
    assert "error DOOR-001" in out and "lint-pr #7: 1 error(s), 0 warning(s)" in out
    assert approvals.main(run) == 1
    assert len(live["posted"]) == 1 and live["edited"] == []
    assert live["posted"][0].startswith("<!-- pr-lint -->\n")
    live["pr"]["body"] = GOOD
    assert approvals.main(run) == 0
    assert "PR lint: passed" in live["edited"][-1] and len(live["posted"]) == 1


@pytest.mark.parametrize(("mode", "code"), [("enforce", 1), ("warn", 0), ("off", 0)])
def test_lint_pr_exits_as_the_gate_would_and_strict_fails_on_any(live, capsys, mode, code) -> None:
    live["policy"] = f"pr_lint:\n  mode: {mode}\n"
    live["pr"]["body"] = NO_DOOR
    assert approvals.main(["lint-pr", "7"]) == code
    assert ("DOOR-001" in capsys.readouterr().out) is (mode != "off")
    assert approvals.main(["lint-pr", "7", "--strict"]) == (0 if mode == "off" else 1)


def test_lint_pr_is_read_under_the_prs_base(live, monkeypatch) -> None:
    seen: list[Any] = []
    monkeypatch.setattr(
        approvals, "project", lambda: (seen.append(approvals.POLICY_BASE.get()), policy())
    )
    live["pr"]["baseRefName"] = "stack-base"
    assert approvals.main(["lint-pr", "7"]) == 0
    assert set(seen) == {"stack-base"}


def test_an_exempt_pr_owes_lint_pr_nothing_while_the_merge_asks_its_evidence(live, capsys) -> None:
    live["pr"] = by(pull(body="Bumps x.\n"), "dependabot")
    assert approvals.main(["lint-pr", "7", "--post-comment"]) == 0
    assert "lint-pr #7: exempt (`dependabot` is a bot)" in capsys.readouterr().out
    assert live["posted"] == []
    assert approvals.pr_text_gaps(live["pr"], policy(), set()) == [
        "PR #7: its body has no `## Evidence` section with content"
    ]


def test_lint_pr_reads_a_file_and_stdin_and_prints_json(
    live, tmp_path, monkeypatch, capsys
) -> None:
    body = tmp_path / "body.md"
    body.write_text(NO_DOOR)
    assert approvals.main(["lint-pr", "--file", str(body)]) == 1
    capsys.readouterr()
    monkeypatch.setattr(sys, "stdin", io.StringIO(GOOD))
    assert approvals.main(["lint-pr", "--stdin", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert (data["item"], data["door"], data["ok"]) == ("-", "two-way", True)
    live["policy"] = "pr_lint:\n  mode: 'off'\n"
    assert approvals.main(["lint-pr", "--file", str(body), "--strict"]) == 0


def test_lint_pr_outside_a_checkout_uses_the_defaults(live, tmp_path, monkeypatch) -> None:
    def nowhere() -> None:
        raise approvals.Refused("no checkout")

    monkeypatch.setattr(approvals, "toplevel", nowhere)
    body = tmp_path / "body.md"
    body.write_text(NO_DOOR)
    live["policy"] = "pr_lint:\n  mode: 'off'\n"
    assert approvals.main(["lint-pr", "--file", str(body)]) == 1


@pytest.mark.parametrize(
    ("args", "why"),
    [
        (["lint-pr"], "takes one of a PR number"),
        (["lint-pr", "7", "--stdin"], "takes one of a PR number"),
        (["lint-pr", "--stdin", "--post-comment"], "needs a PR number"),
    ],
)
def test_lint_pr_refuses_an_unclear_target(live, capsys, args: list[str], why: str) -> None:
    assert approvals.main(args) == 1
    captured = capsys.readouterr()
    assert why in captured.out + captured.err


def test_the_policy_block_is_checked() -> None:
    assert approvals.pr_lint_settings(policy()) == {"mode": "enforce", "exempt_bots": None}
    for bad in ("mode: loud", "exempt_bots: true"):
        with pytest.raises(approvals.Refused, match="pr_lint"):
            approvals.settings(policy(f"pr_lint:\n  {bad}\n"))


def test_lint_pr_and_check_merge_check_closing_issue_parent(live, capsys) -> None:
    # Unparented closing issue -> PAR-001 warning in lint-pr, fails --strict, printed on stderr in check merge
    live["issues"] = [approved(42)]
    assert approvals.main(["lint-pr", "7"]) == 0
    out = capsys.readouterr().out
    assert "warning PAR-001: #42 has no native parent issue" in out
    assert "lint-pr #7: 0 error(s), 1 warning(s)" in out
    assert approvals.main(["lint-pr", "7", "--strict"]) == 1
    capsys.readouterr()

    # --json exposes PAR-001 warning
    assert approvals.main(["lint-pr", "7", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is True
    assert [v["rule"] for v in data["violations"]] == ["PAR-001"]

    # check merge / pr_text_gaps prints PAR-001 on stderr and does not block merge
    assert approvals.pr_text_gaps(pull(body=GOOD), policy(), set(), issues=[approved(42)]) == []
    assert (
        "PR #7: pr_lint warning PAR-001: #42 has no native parent issue" in capsys.readouterr().err
    )

    # Parented closing issue -> clean (even under --strict)
    live["issues"] = [approved(42) | {"parent": {"number": 10}}]
    assert approvals.main(["lint-pr", "7", "--strict"]) == 0
    assert "0 error(s), 0 warning(s)" in capsys.readouterr().out
    assert (
        approvals.pr_text_gaps(
            pull(body=GOOD), policy(), set(), issues=[approved(42) | {"parent": {"number": 10}}]
        )
        == []
    )
    assert "PAR-001" not in capsys.readouterr().err


def test_lint_pr_respects_root_labels_and_hygiene_config_for_closing_issue_parent(
    live, capsys
) -> None:
    # Root labels (kind:goal, kind:promise, triage:inbox) need no parent
    for label in ("kind:goal", "kind:promise", "triage:inbox"):
        live["issues"] = [approved(50, label)]
        assert approvals.main(["lint-pr", "7", "--strict"]) == 0
        assert "0 error(s), 0 warning(s)" in capsys.readouterr().out

    # Configured hygiene.goals / hygiene.triage_inbox also count as roots
    live["policy"] = "hygiene:\n  goals: ['60']\n  triage_inbox: ['61']\n"
    live["issues"] = [approved(60), approved(61)]
    assert approvals.main(["lint-pr", "7", "--strict"]) == 0
    assert "0 error(s), 0 warning(s)" in capsys.readouterr().out

    # Configured hygiene.triage_inbox_label also counts as a root (F7)
    live["policy"] = "hygiene:\n  triage_inbox_label: custom:inbox\n"
    live["issues"] = [approved(62, "custom:inbox")]
    assert approvals.main(["lint-pr", "7", "--strict"]) == 0
    assert "0 error(s), 0 warning(s)" in capsys.readouterr().out

    # Native issue types Goal / Promise count as roots (F3)
    live["policy"] = ""
    for issue_type in ("Goal", "Promise"):
        live["issues"] = [approved(63) | {"issueType": {"name": issue_type}}]
        assert approvals.main(["lint-pr", "7", "--strict"]) == 0
        assert "0 error(s), 0 warning(s)" in capsys.readouterr().out

    # Exempt bot PR skips closing-issue parent check
    live["policy"] = ""
    live["issues"] = [approved(42)]
    live["pr"] = by(pull(body=GOOD), "dependabot")
    assert approvals.main(["lint-pr", "7", "--strict"]) == 0
    assert "exempt (`dependabot` is a bot)" in capsys.readouterr().out


def test_par_001_ignores_part_of_and_implements_links(live, capsys) -> None:
    # Part of #n and Implements #n do not close the issue, so PAR-001 must not warn on them (F1)
    for link in ("Part of #12", "Implements #12"):
        live["pr"] = pull(body=f"{link}\n\n{GOOD}")
        live["issues"] = [approved(12)]
        assert approvals.main(["lint-pr", "7", "--strict"]) == 0
        assert "0 error(s), 0 warning(s)" in capsys.readouterr().out

    # Mixed: Closes #42 (parented) + Part of #12 / Implements #13 (unparented) -> clean
    live["pr"] = pull(body=f"Closes #42\nPart of #12\nImplements #13\n\n{GOOD}")
    live["issues"] = [approved(42) | {"parent": {"number": 10}}, approved(12), approved(13)]
    assert approvals.main(["lint-pr", "7", "--strict"]) == 0
    assert "0 error(s), 0 warning(s)" in capsys.readouterr().out

    # Mixed: Closes #42 (unparented) + Part of #12 (unparented) -> warns only on #42
    live["pr"] = pull(body=f"Closes #42\nPart of #12\n\n{GOOD}")
    live["issues"] = [approved(42), approved(12)]
    assert approvals.main(["lint-pr", "7"]) == 0
    out = capsys.readouterr().out
    assert "warning PAR-001: #42 has no native parent issue" in out
    assert "#12" not in out


def test_par_001_checks_sidebar_closing_ref_even_with_part_of_or_implements(live, capsys) -> None:
    unparented = approved(12)
    repo = pull()["baseRepository"]["nameWithOwner"]
    same_repo_ref = {"number": 12, "repository": {"nameWithOwner": repo}}
    other_repo_ref = {"number": 12, "repository": {"nameWithOwner": "other/repo"}}

    # Same-repo sidebar closingIssuesReferences is checked even if body says Part of / Implements (F11)
    for link in ("Part of #12", "Implements #12"):
        live["pr"] = pull(body=f"{link}\n\n{GOOD}") | {
            "closingIssuesReferences": {"nodes": [same_repo_ref]}
        }
        live["issues"] = [unparented]
        assert approvals.main(["lint-pr", "7"]) == 0
        out = capsys.readouterr().out
        assert "warning PAR-001: #12 has no native parent issue" in out

    # Foreign-repo closingIssuesReferences with the same number must not override Part of #12
    live["pr"] = pull(body=f"Part of #12\n\n{GOOD}") | {
        "closingIssuesReferences": {"nodes": [other_repo_ref]}
    }
    live["issues"] = [unparented]
    assert approvals.main(["lint-pr", "7", "--strict"]) == 0
    assert "0 error(s), 0 warning(s)" in capsys.readouterr().out


@pytest.mark.parametrize("point", ["merge", "ready"])
def test_check_merge_and_ready_print_par_001(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], point: str
) -> None:
    def err(issues: list[dict[str, Any]]) -> tuple[str, int]:
        calls = 0

        def load(_pr: dict[str, Any]) -> list[dict[str, Any]]:
            nonlocal calls
            calls += 1
            return issues

        monkeypatch.setattr(approvals, "project", lambda: (None, policy()))
        monkeypatch.setattr(approvals, "closing_issues", load)
        monkeypatch.setattr(approvals, "judge_with_base", lambda *_a, **_k: None)
        approvals.checked(point, pull(body=GOOD), write=False)
        return capsys.readouterr().err, calls

    stderr_unparented, calls = err([approved(42)])
    assert "PAR-001: #42" in stderr_unparented
    assert calls == 1
    stderr_parented, _ = err([approved(42) | {"parent": approved(10)}])
    assert "PAR-001" not in stderr_parented


def test_github_adapter_queries_and_maps_native_issue_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert "issueType { name }" in approvals.github.ISSUE

    def fake_rest(path: str) -> Any:
        if path.endswith("/issues/50"):
            return {
                "number": 50,
                "title": "Goal issue",
                "state": "open",
                "body": "",
                "created_at": "2027-01-01T00:00:00Z",
                "updated_at": "2027-01-01T00:00:00Z",
                "labels": [],
                "user": {"login": "alice", "type": "User"},
                "assignees": [],
                "type": {"name": "Goal"},
            }
        if path.endswith("/issues/51"):
            return {
                "number": 51,
                "title": "Plain issue",
                "state": "open",
                "body": "",
                "created_at": "2027-01-01T00:00:00Z",
                "updated_at": "2027-01-01T00:00:00Z",
                "labels": [],
                "user": {"login": "alice", "type": "User"},
                "assignees": [],
            }
        raise approvals.subprocess.CalledProcessError(1, "gh", stderr="HTTP 404")

    monkeypatch.setattr(approvals.github, "rest", fake_rest)
    monkeypatch.setattr(approvals.github, "rest_notes", lambda _n: {"totalCount": 0, "nodes": []})
    monkeypatch.setattr(approvals.github, "rest_timeline", lambda _n: {"nodes": []})
    assert approvals.github.rest_issue(50)["issueType"] == {"name": "Goal"}
    assert approvals.github.rest_issue(51)["issueType"] is None
