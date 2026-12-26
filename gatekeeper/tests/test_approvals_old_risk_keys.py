"""#5005: the base's risk keys from before `risk.levels` (#4753) are read as its rows, rating a change as the last release
that read them did; the working tree's copy stays refused."""

from __future__ import annotations

from pathlib import Path

import pytest
from approvals_harness import approvals, issue, pull
from test_approvals_base_old_keys_4948 import fresh, repo_on  # noqa: F401

# both generations of old keys at once, and a branch entry that lays one of its own over the top level's
OLD = """spec: {auto: true}
checks:
  affected: "true"
loop:
  required: true
  cap: 3
bot:
  "dependabot[bot]":
    paths: [uv.lock]
levels:
  high: {rerun: true}
risk:
  verifier: true
  paths: [.github/**]
  critical_paths: [src/orders/**]
targets:
  dev:
    loop: {required: false}
    risk:
      paths: [infra/**]
"""
HAND = """spec: {auto: true}
risk:
  levels:
    - {name: low, reviewed_by: verifier}
    - {name: high, label: "risk:high", spec: approval, merge: gates, rerun: true, reviewed_by: verifier,
       when: {verifier: true, paths: [.github/**]}}
    - {name: critical, label: "risk:critical", merge: approval, reviewed_by: verifier,
       when: {paths: [src/orders/**]}}
branches:
  dev:
    risk:
      levels:
        - {name: low, reviewed_by: verifier}
        - {name: high, label: "risk:high", spec: approval, merge: gates, rerun: true, reviewed_by: verifier,
           when: {verifier: true, paths: [infra/**]}}
        - {name: critical, label: "risk:critical", merge: approval, reviewed_by: verifier,
           when: {paths: [src/orders/**]}}
"""
NEW = 'checks:\n  full: "true"\n'


def converted(text: str, branch: str = "main") -> approvals.Policy:
    return approvals.Policy(approvals.targeted(approvals.base_copy(text), branch))


@pytest.mark.parametrize("point", ["setup", "policy"])
def test_old_risk_keys_on_the_base_pass_the_check(
    point: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo_on(tmp_path, monkeypatch, OLD, NEW)
    code = approvals.main(["check", point])
    out = capsys.readouterr()
    assert code == 0, out.out + out.err
    said = [line for line in out.err.splitlines() if "is replaced (#4753)" in line]
    top = ["levels.high.rerun", "risk.paths", "risk.critical_paths", "risk.verifier"]
    assert sorted(line.split("`")[-4] for line in said) == sorted([*top, "risk.paths"]), said
    assert sum("branches.dev" in line for line in said) == 1, said


@pytest.mark.parametrize("branch", ["main", "dev"])
@pytest.mark.parametrize(
    ("files", "labels"),
    [
        (("src/orders/a.py",), ()),
        ((".github/ci.yml",), ()),
        (("infra/a.tf",), ()),
        (("app.py",), ("risk:high",)),
        (("app.py",), ("risk:critical",)),
        (("app.py",), ()),
    ],
)
def test_old_risk_keys_rate_a_change_as_the_rows_do(
    branch: str, files: tuple[str, ...], labels: tuple[str, ...]
) -> None:
    old, hand = converted(OLD, branch), approvals.Policy(approvals.targeted(HAND, branch))
    assert approvals.levels(old) == approvals.levels(hand)
    change = pull(files=files, labels=labels)
    assert approvals.rating(change, [issue(3)], old) == approvals.rating(change, [issue(3)], hand)


def test_old_risk_keys_still_ask_an_approval_for_a_critical_path() -> None:
    rated = approvals.rating(pull(files=("src/orders/a.py",)), [], converted(OLD))
    assert (rated.level, rated.merge) == ("critical", "approval")


def test_old_risk_keys_keep_reviewed_by_verifier_on_critical_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = converted("risk:\n  critical_paths: [src/orders/**]\n")
    table = approvals.levels(policy)
    assert all(row["reviewed_by"] == "verifier" for row in table.values())
    assert table["critical"]["reviewed_by"] == "verifier"
    change = pull(files=("src/orders/a.py",))
    monkeypatch.setattr(approvals, "person_approval", lambda _pull: "colleague")
    monkeypatch.setattr(approvals, "carried_go", lambda *_a: None)
    assert approvals.review_rule(change, [], policy) == "verifier"
    assert approvals.go_waits(change, [], policy) != []


HIGH = '- {name: high, label: "risk:high", merge: go, reviewed_by: verifier'
CRITICAL = '- {name: critical, label: "risk:critical", merge: approval, reviewed_by: verifier'


@pytest.mark.parametrize(
    ("old", "high", "critical"),
    [
        ("risk: {verifier: true}", ", when: {verifier: true}", ""),
        ("risk: {always: true}", ", when: {always: true}", ""),
        ("risk: {labels: [db], verifier: false, paths: []}", ", when: {labels: [db]}", ""),
        ("risk: {merge_paths: [db/**]}", "", ", when: {paths: [db/**]}"),
        ("spec: {auto: [bug]}\nrisk: {paths: [a]}", ", when: {paths: [a]}", ""),
        ("levels: {}", "", ""),
    ],
)
def test_old_risk_keys_keep_the_default_levels(old: str, high: str, critical: str) -> None:
    rows = (
        "risk:\n  levels:\n    - {name: low, reviewed_by: verifier}\n"
        f"    {HIGH}{high}}}\n    {CRITICAL}{critical}}}\n"
    )
    assert approvals.levels(converted(old)) == approvals.levels(approvals.Policy(rows))


def test_old_risk_keys_override_a_levels_actions() -> None:
    old = "levels: {low: {spec: approval}, high: {merge: gates}, critical: {merge: owner, rerun: true}}"
    table = approvals.levels(converted(old))
    assert table["low"]["spec"] == "approval" and table["high"]["merge"] == "gates"
    assert table["critical"]["merge"] == "approval" and table["critical"]["rerun"] is True


def test_old_risk_keys_in_the_working_tree_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo_on(tmp_path, monkeypatch, OLD, NEW + "risk: {paths: [a]}\n")
    assert approvals.main(["check", "setup"]) == 1
    assert "`risk.paths` is gone" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("working", "code", "stream"),
    [
        (NEW + "risk: {paths: [a]}\n", 1, "out"),
        (NEW + "levels: {high: {rerun: true}}\n", 1, "out"),
        (NEW, 0, "err"),
    ],
    ids=["risk-paths", "levels", "base-ignored"],
)
def test_check_setup_names_reviewed_by_for_old_risk_keys(
    working: str,
    code: int,
    stream: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo_on(tmp_path, monkeypatch, OLD, working)
    assert approvals.main(["check", "setup"]) == code
    text = getattr(capsys.readouterr(), stream)
    assert "reviewed_by" in text and "reviewed_by: verifier" in text


@pytest.mark.parametrize(
    ("base", "why"),
    [
        ("risk: {paths: [a], levels: [{name: low}]}", "sets both"),
        ("levels: {}\nbranches: {dev: {risk: {levels: [{name: low}]}}}", "sets both"),
        ("risk: {critical_paths: [a], merge_paths: [b]}", "keep one"),
        ("levels: {medium: {merge: go}}", "is no level"),
        ("levels: {high: {when: x}}", "is no level"),
        ("levels: {high: {merge: bogus}}", r"`levels\.high\.merge` must be one of"),
    ],
)
def test_old_risk_keys_that_cannot_be_read_are_refused(base: str, why: str) -> None:
    with pytest.raises(approvals.Refused, match=why):
        approvals.base_copy(base)


def test_old_risk_keys_on_a_base_handed_in_as_text_still_narrow() -> None:
    # what a project's CI does (`ci:narrowed`): it reads the base's file itself and asks the pack
    text = approvals.Policy(OLD)
    assert approvals.narrowing(text) == "true"


@pytest.mark.parametrize(
    "branch",
    [
        "{risk: {critical_paths: false}}",
        '{risk: {critical_paths: ""}}',
        "{risk: {paths: 0}}",
        "{risk: {verifier: []}}",
        "{levels: {high: null}}",
        # left blank, a branch's key keeps the top level's value when the two merge, so only its own check sees it
        "{risk: {critical_paths: }}",
        "{levels: {high: {merge: }}}",
    ],
)
def test_old_risk_keys_of_a_wrong_type_never_drop_an_inherited_rule(branch: str) -> None:
    # an override replaces the list it covers, so reading a wrong one as empty would lower the rating
    base = f"risk: {{critical_paths: [db/**]}}\ntargets: {{dev: {branch}}}\n"
    for text in (base, branch[1:-1]):
        with pytest.raises(approvals.Refused, match="must be|is no level"):
            approvals.base_copy(text)
