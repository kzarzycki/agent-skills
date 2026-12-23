"""approvals.py: a verdict per verifier angle (#5217). `record verdict --angle <name>` records one apart from the
functional verdict, and `check merge` reads it only where the PR's `risk.levels` row lists the angle. `security` and
`migrations`, an angle no code knows, take the same road."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    add,
    approvals,
    approved,
    loop_md,
    note,
    pull,
    status,
    verdict_on,
)
from test_approvals import risk_rows

OTHER = "c" * 40
AUTHOR = "## Evidence\n\nlog line\n\nImpl: cc/sonnet-5.5/high\n"
FAMILY = "codex/terra-6.1/med"
ASKS = "merge: gates, angles: [security]"


def policy(*, low: str = "", high: str = "merge: go", cross_family: str = "") -> str:
    text = loop_md("spec:\n  auto: true\n" + risk_rows(low=low, high=high))
    return add(text, "verifier", f"cross_family: {cross_family}\n") if cross_family else text


def functional(head: str = HEAD, **kwargs: Any) -> dict[str, Any]:
    return verdict_on(
        head, "0 blocker, 0 major, 0 minor", heading=f"Verifier ({FAMILY}), pass 1", **kwargs
    )


def angled(
    angle: str = "security",
    *,
    head: str = HEAD,
    family: str = FAMILY,
    number: int = 1,
    major: int = 0,
    satisfied: str = "yes",
    tail: str = "",
    author: str = "loop",
) -> dict[str, Any]:
    heading = f"Angle: {angle} · Verifier ({family}), pass {number}"
    counts = f"0 blocker, {major} major, 0 minor"
    review = verdict_on(head, counts, satisfied, author=author, heading=heading)
    return review | {"body": review["body"] + tail}


def proofs(
    loop: str,
    *reviews: dict[str, Any],
    comments: tuple[Any, ...] = (),
    labels: tuple[str, ...] = (),
) -> list[str]:
    pr = pull(reviews=reviews, comments=comments, labels=labels, body=AUTHOR, files=("app.py",))
    return approvals.proofs("merge", pr, [approved(1, "kind:bug", "area:web")], loop)


@pytest.fixture(autouse=True)
def one_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(approvals, "writer", lambda _login: False)
    monkeypatch.setattr(approvals, "tree_of", lambda _sha: None)


# --- a repo that lists no angle: nothing changes ---


@pytest.mark.parametrize(
    "verdict", [angled(), angled(major=1, satisfied="no"), angled(head=OTHER, number=4)]
)
def test_an_angles_verdict_changes_nothing_where_no_level_lists_it(verdict: dict[str, Any]) -> None:
    assert proofs(policy(), functional(), verdict) == proofs(policy(), functional()) == []
    assert proofs(policy(), verdict) == proofs(policy()) != []


def test_an_angles_verdict_is_never_the_functional_one() -> None:
    pr = pull(reviews=(angled(),))
    assert approvals.passes(pr) == []
    assert len(approvals.passes(approvals.for_angle(pr, "security"))) == 1
    assert approvals.passes(approvals.for_angle(pr, "migrations")) == []
    assert approvals.for_angle(pr, approvals.FUNCTIONAL) is pr


def test_an_angles_risk_line_does_not_rate_the_pr() -> None:
    pr = pull(reviews=(functional(), angled(tail="Risk: high\n")), files=("app.py",))
    assert approvals.stated_risk(pr, policy()) == ([], None)


# --- a level that lists the angle ---


@pytest.mark.parametrize("angle", ["security", "migrations"])
def test_a_listed_angle_holds_the_merge_until_its_verdict_is_satisfied_on_the_head(
    angle: str,
) -> None:
    loop = policy(low=f"merge: gates, angles: [{angle}]")
    (missing,) = proofs(loop, functional())
    assert f"angle `{angle}`: no `Angle: {angle}` verdict" in missing
    assert f"record verdict 7 <report> --angle {angle}" in missing
    assert proofs(loop, functional(), angled(angle)) == []
    other = {"security": "migrations", "migrations": "security"}[angle]
    assert proofs(loop, functional(), angled(other)) == [missing]


@pytest.mark.parametrize(
    ("verdict", "said"),
    [
        (angled(major=1, satisfied="no"), "0 blocker and 1 major open"),
        (angled(satisfied="no"), "is not satisfied"),
        (angled(head=OTHER), "every commit after a verdict needs a verdict of its own"),
        (angled(author="stranger"), "no `Angle: security` verdict"),
        (
            angled(satisfied="no", tail="Not run: the live login, owner action: log in\n"),
            "waits for the owner: the live login: log in",
        ),
    ],
)
def test_a_verdict_that_does_not_satisfy_the_head_holds(verdict: dict[str, Any], said: str) -> None:
    found = proofs(policy(low=ASKS), functional(), verdict)
    assert any(said in line for line in found), found


def test_the_newest_pass_of_the_angle_decides() -> None:
    first, second = angled(major=1, satisfied="no"), angled(number=2)
    assert proofs(policy(low=ASKS), functional(), first, second) == []
    assert proofs(policy(low=ASKS), functional(), angled(), angled(number=2, satisfied="no"))


def test_the_functional_verdict_is_still_owed() -> None:
    assert any("no verifier review" in line for line in proofs(policy(low=ASKS), angled()))


def test_only_the_prs_own_level_asks_its_angles() -> None:
    loop = policy(high=ASKS)
    assert proofs(loop, functional()) == []
    assert any(
        "`risk.levels.high.angles` asks" in line
        for line in proofs(loop, functional(), labels=("risk:high",))
    )


def test_cross_family_holds_an_angles_same_family_verdict() -> None:
    loop = policy(low=ASKS, cross_family="required")
    mine = angled(family="claude, same-family")
    found = proofs(loop, functional(), mine)
    assert any("angle `security`" in line and "own family" in line for line in found), found
    assert proofs(policy(low=ASKS), functional(), mine) == []
    assert proofs(loop, functional(), angled()) == []


def test_a_page_of_reviews_too_long_to_read_holds() -> None:
    pr = pull(reviews=(functional(), angled()), body=AUTHOR)
    pr["reviews"]["totalCount"] = 500
    assert "more than" in str(approvals.passes(approvals.for_angle(pr, "security")))


# --- the waiver ---


def go_record(head: str, waives: str = "", author: str = "loop") -> dict[str, Any]:
    line = f"\nWaives angles: {waives}" if waives else ""
    return note(f"Approved: merge\nBy: owner\nHead: {head}{line}\n", author={"login": author})


@pytest.mark.parametrize(
    ("comments", "held"),
    [
        ((go_record(HEAD, "security"),), False),
        ((go_record(HEAD, "migrations, security"),), False),
        ((go_record(HEAD),), True),  # a plain go waives nothing
        ((go_record(HEAD, "migrations"),), True),
        ((go_record(OTHER, "security"), go_record(HEAD)), True),  # another head's waiver
        ((go_record(HEAD, "security"), go_record(HEAD)), True),  # the newest go decides
        ((go_record(HEAD), go_record(HEAD, "security", author="stranger")), True),
    ],
)
def test_an_approvers_go_waives_only_the_angles_it_names_on_its_head(
    comments: tuple[Any, ...], held: bool, hub: dict[str, list[dict[str, Any]]]
) -> None:
    hub[HEAD] = [status("owner", "The approver's go")]
    assert bool(proofs(policy(low=ASKS), functional(), comments=comments)) == held


def test_a_withdrawn_go_takes_its_waiver_back(hub: dict[str, list[dict[str, Any]]]) -> None:
    hub[HEAD] = [status("owner", "withdrew", state="failure"), status("owner", "The go")]
    assert proofs(policy(low=ASKS), functional(), comments=(go_record(HEAD, "security"),))


def test_approve_merge_writes_the_waiver_it_reads(
    monkeypatch: pytest.MonkeyPatch, hub: dict[str, list[dict[str, Any]]]
) -> None:
    pr = pull(reviews=(functional(),), body=AUTHOR, files=("app.py",))
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "hand_over", lambda _n: None)
    monkeypatch.setattr(
        approvals, "comment", lambda _n, body: pr["comments"]["nodes"].append(note(body))
    )
    argv = ["approve", "merge", "7", "--head", HEAD]
    assert approvals.main([*argv, "--waive-angle", "security", "--waive-angle", "api_compat"]) == 0
    assert approvals.waived_angles(pr, policy()) == {"security", "api_compat"}
    assert approvals.main(argv) == 0
    assert approvals.waived_angles(pr, policy()) == set()


@pytest.mark.parametrize(
    "argv",
    [
        ["approve", "spec", "1", "--waive-angle", "security"],
        ["approve", "merge", "7", "--head", HEAD, "--withdraw", "--waive-angle", "security"],
        ["approve", "merge", "7", "--head", HEAD, "--waive-angle", "a\nBy: owner"],
    ],
)
def test_a_waiver_elsewhere_or_of_no_angle_is_refused(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert approvals.main(argv) == 1
    assert "--waive-angle" in capsys.readouterr().out


# --- the policy ---


@pytest.mark.parametrize("name", ["Security", "functional", "a b"])
def test_a_level_lists_only_angle_names(name: str) -> None:
    with pytest.raises(approvals.Refused, match="lists the angle"):
        proofs(policy(low=f"merge: gates, angles: ['{name}']"), functional())


def test_an_angle_defined_in_the_policy_asks_nothing() -> None:
    text = add(policy(), "verifier", "angles:\n  security: {enabled: true}\n")
    assert proofs(text, functional()) == []


# --- recording ---


def report(tmp_path: Path, *, angle: str = "", number: int = 1, major: bool = False) -> Path:
    path = tmp_path / f"r{number}.md"
    finding = (
        "### F1 (major) app.py:12: a hole\n\nBreaks: standing bar security\nPath: a, b, c\n"
        "Origin: new\nCaught by: review\n\n"
    )
    path.write_text(
        f"Verifier: {FAMILY}, pass {number}\n{angle}\n## Criteria\n\n- No bypass.\n\n"
        f"{finding if major else ''}Head: {HEAD}\nVERDICT: 0 blocker, {int(major)} major, 0 minor\n"
        f"SATISFIED: {'no' if major else 'yes'}\nRisk: low — fixture\n"
    )
    return path


@pytest.fixture
def forge(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A PR each recorded review is posted on, with its inline threads."""
    pr = pull(body=AUTHOR, files=("app.py",))
    pr["reviewThreads"] = {"totalCount": 0, "nodes": []}

    def post(_number: int, review: dict[str, Any]) -> None:
        inline = [{"body": comment["body"]} for comment in review["comments"]]
        pr["reviews"]["nodes"].append(
            {
                "author": {"login": "loop"},
                "state": "COMMENTED",
                "body": review["body"],
                "commit": {"oid": review["commit_id"]},
                "comments": {"nodes": inline},
            }
        )
        pr["reviewThreads"]["nodes"] += [
            {"isResolved": True, "comments": {"nodes": [comment]}} for comment in inline
        ]

    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "diff_lines", lambda _base, _head: {"app.py": [10, 11, 12]})
    monkeypatch.setattr(approvals, "post_review", post)
    monkeypatch.setattr(approvals, "hand_over", lambda _n: None)
    return pr


def posted(pr: dict[str, Any]) -> list[str]:
    return [review["body"].splitlines()[0] for review in pr["reviews"]["nodes"]]


@pytest.mark.parametrize("angle", ["security", "migrations"])
def test_each_angle_is_recorded_beside_the_functional_verdict(
    angle: str, forge: dict[str, Any], tmp_path: Path
) -> None:
    plain = str(report(tmp_path))
    assert approvals.main(["record", "verdict", "7", plain]) == 0
    assert approvals.main(["record", "verdict", "7", plain, "--angle", angle]) == 0
    first = f"Verifier ({FAMILY}), pass 1 on {HEAD[:7]}."
    assert posted(forge) == [first, f"Angle: {angle} · {first}"]
    loop = policy(low=f"merge: gates, angles: [{angle}]")
    assert approvals.proofs("merge", forge, [approved(1, "kind:bug", "area:web")], loop) == []


def test_the_default_and_the_functional_angle_post_what_they_always_did(
    forge: dict[str, Any], tmp_path: Path
) -> None:
    path = str(report(tmp_path, major=True))
    assert approvals.main(["record", "verdict", "7", path]) == 0
    assert approvals.main(["record", "verdict", "7", path, "--angle", "functional"]) == 0
    assert len(forge["reviews"]["nodes"]) == 1  # the same verdict twice
    assert "Angle" not in json.dumps(forge["reviews"]["nodes"])


def test_an_angles_passes_and_findings_are_its_own(
    forge: dict[str, Any], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    held = str(report(tmp_path, angle="Angle: security\n", major=True))
    assert approvals.main(["record", "verdict", "7", held]) == 0
    seen = approvals.for_angle(forge, "security")
    (finding,) = approvals.previous_findings(seen, 1)
    assert finding.startswith(f"**Verifier ({FAMILY}), pass 1 · F1** (major): a hole")
    assert approvals.previous_findings(forge, 1) == []
    ((_, _, lines),) = approvals.passes(seen)
    assert lines["Findings"] == "F1"
    # one family, one head: the functional pass is no repeat of the angle's, a second pass of the angle is
    assert approvals.main(["record", "verdict", "7", str(report(tmp_path, number=2))]) == 0
    again = str(report(tmp_path, number=3))
    assert approvals.main(["record", "verdict", "7", again, "--angle", "security"]) == 1
    assert "one pass per head" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("line", "flag", "said"),
    [
        ("Angle: security\n", "functional", "more than one angle"),
        ("Angle: security\n", "migrations", "more than one angle"),
        ("Angle: Security\n", None, "can't read `Angle: Security`"),
        ("Angle:\n", None, "can't read `Angle: `"),
        ("", "Security", "--angle Security"),
    ],
)
def test_a_report_and_a_flag_that_disagree_post_nothing(
    line: str,
    flag: str | None,
    said: str,
    forge: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = str(report(tmp_path, angle=line))
    for argv in (["record", "verdict", "7", path], ["report", path], ["report", path, "--json"]):
        assert approvals.main([*argv, *(["--angle", flag] if flag else [])]) == 1
        assert said in capsys.readouterr().out
    assert forge["reviews"]["nodes"] == []


def test_a_quoted_angle_line_names_no_angle(tmp_path: Path) -> None:
    path = report(tmp_path)
    path.write_text(path.read_text().replace("- No bypass.", "```\nAngle: security\n```"))
    assert approvals.report_angle(path) == approvals.FUNCTIONAL


def test_report_json_names_the_angle(tmp_path: Path) -> None:
    assert (
        approvals.report_facts(report(tmp_path, angle="Angle: security\n"))["angle"] == "security"
    )
    assert approvals.report_facts(report(tmp_path), "migrations")["angle"] == "migrations"
    assert "angle" not in approvals.report_facts(report(tmp_path))
