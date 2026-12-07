"""Config-gated mechanical demo requirement, escape valve, and verifier Demo: attestation (#3710)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from approvals_harness import (
    HEAD,
    VERDICT,
    approvals,
    approved,
    gatekeeper_md,
    issue,
    note,
    pull,
)

ATTACHMENT_URL = "https://github.com/user-attachments/assets/0b1c-2d3e"
VERDICT_WITH_DEMO = {
    **VERDICT,
    "body": VERDICT["body"] + "\nDemo: verified — saw button render cleanly\n",
}


def demo_policy(yaml_block: str) -> Any:
    return approvals.Policy(gatekeeper_md(yaml_block))


def _ready(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pr: dict[str, Any],
    policy: Any,
    issues: list[dict[str, Any]] | None = None,
) -> tuple[int, str]:
    monkeypatch.setattr(approvals, "project", lambda: (None, policy))
    monkeypatch.setattr(approvals, "adopted", lambda items, _loop: items)
    monkeypatch.setattr(approvals, "closing_issues", lambda _pr: issues or [approved(1)])
    code = approvals.checked("ready", pr)
    return code, capsys.readouterr().out


def test_demo_policy_schema_accepts_independent_knobs_and_rejects_bad_types() -> None:
    parsed = approvals.settings(
        demo_policy(
            "demo:\n  required_paths:\n    - 'src/ui/**'\n  required_labels:\n    - area:ui\n  verify: true\n"
        )
    )
    assert parsed["demo"] == {
        "required_paths": ["src/ui/**"],
        "required_labels": ["area:ui"],
        "verify": True,
    }
    assert approvals.settings(demo_policy("demo:\n  verify: true\n"))["demo"] == {"verify": True}
    with pytest.raises(approvals.Refused, match="verif"):
        approvals.settings(demo_policy("demo:\n  verif: true\n"))
    with pytest.raises(approvals.Refused, match="verify"):
        approvals.settings(demo_policy("demo:\n  verify: 'yes'\n"))
    with pytest.raises(approvals.Refused, match="required_paths"):
        approvals.settings(demo_policy("demo:\n  required_paths: 'src/ui/**'\n"))


def test_required_paths_enforces_current_head_demo_at_ready_and_merge_not_build(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "writer", lambda login: login == "loop")
    policy = demo_policy("demo:\n  required_paths:\n    - 'src/ui/**'\n")
    issues = [approved(1, "area:web")]
    ui_pr = pull(body="## Evidence\n\nran\n", files=("src/ui/App.tsx",), reviews=(VERDICT,))
    non_ui_pr = pull(body="## Evidence\n\nran\n", files=("src/api/server.py",), reviews=(VERDICT,))

    # Non-UI PR needs no demo at ready or merge.
    assert _ready(monkeypatch, capsys, non_ui_pr, policy, issues)[0] == 0
    assert approvals.proofs("merge", non_ui_pr, issues, policy) == []

    # UI PR at check build is NOT required to have a demo yet.
    assert approvals.proofs("build", ui_pr, issues, policy) == []

    # UI PR without demo fails check ready and check merge.
    code, out = _ready(monkeypatch, capsys, ui_pr, policy, issues)
    assert code == 1 and "src/ui/**" in out and "Demo: not-demoable" in out
    merge_gaps = approvals.proofs("merge", ui_pr, issues, policy)
    assert len(merge_gaps) == 1 and HEAD in merge_gaps[0]

    # Missing Head: line or stale Head: SHA fails.
    no_head = f"## Demo\n\npreview, on aaaaaaa.\n{ATTACHMENT_URL}\n"
    stale_head = f"## Demo\n\nHead: {'b' * 40}\n{ATTACHMENT_URL}\n"
    for bad in (no_head, stale_head):
        bad_pr = pull(
            body="## Evidence\n\nran\n",
            files=("src/ui/App.tsx",),
            comments=(bad,),
            reviews=(VERDICT,),
        )
        assert _ready(monkeypatch, capsys, bad_pr, policy, issues)[0] == 1
        assert approvals.proofs("merge", bad_pr, issues, policy) != []

    # Current Head: SHA with inline user-attachment passes ready and merge.
    good = f"## Demo\n\npreview, on aaaaaaa.\nHead: {HEAD}\n{ATTACHMENT_URL}\n"
    good_pr = pull(
        body="## Evidence\n\nran\n",
        files=("src/ui/App.tsx",),
        comments=(good,),
        reviews=(VERDICT,),
    )
    assert _ready(monkeypatch, capsys, good_pr, policy, issues)[0] == 0
    assert approvals.proofs("merge", good_pr, issues, policy) == []


def test_required_labels_matches_pr_and_issue_labels(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    policy = demo_policy("demo:\n  required_labels:\n    - area:ui\n")
    pr_labelled = pull(body="## Evidence\n\nran\n", labels=("area:ui",), reviews=(VERDICT,))
    code, out = _ready(monkeypatch, capsys, pr_labelled, policy, [approved(1)])
    assert code == 1 and "area:ui" in out

    issue_labelled = pull(body="## Evidence\n\nran\n", reviews=(VERDICT,))
    code2, out2 = _ready(monkeypatch, capsys, issue_labelled, policy, [approved(1, "area:ui")])
    assert code2 == 1 and "area:ui" in out2


def test_not_demoable_escape_valve_requires_reason_and_current_head(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "writer", lambda login: login == "loop")
    policy = demo_policy("demo:\n  required_paths:\n    - 'src/ui/**'\n")
    issues = [approved(1, "area:web")]

    missing_reason = f"## Demo\n\nHead: {HEAD}\nDemo: not-demoable\n"
    pr_no_reason = pull(
        body="## Evidence\n\nran\n",
        files=("src/ui/types.ts",),
        comments=(missing_reason,),
        reviews=(VERDICT,),
    )
    code, out = _ready(monkeypatch, capsys, pr_no_reason, policy, issues)
    assert code == 1 and "Reason:" in out

    fenced_fake = f"## Demo\n\n```\nDemo: not-demoable\nReason: fake\n```\nHead: {HEAD}\n"
    pr_fenced = pull(
        body="## Evidence\n\nran\n",
        files=("src/ui/types.ts",),
        comments=(fenced_fake,),
        reviews=(VERDICT,),
    )
    assert _ready(monkeypatch, capsys, pr_fenced, policy, issues)[0] == 1

    valid = f"## Demo\n\nHead: {HEAD}\nDemo: not-demoable\nReason: internal type refactor with no visible UI change\n"
    pr_valid = pull(
        body="## Evidence\n\nran\n",
        files=("src/ui/types.ts",),
        comments=(valid,),
        reviews=(VERDICT,),
    )
    assert _ready(monkeypatch, capsys, pr_valid, policy, issues)[0] == 0
    assert approvals.proofs("merge", pr_valid, issues, policy) == []

    # A stranger's not-demoable comment does not satisfy the gate.
    stranger_pr = pull(
        body="## Evidence\n\nran\n",
        files=("src/ui/types.ts",),
        comments=(note(valid, author={"login": "drive-by"}),),
        reviews=(VERDICT,),
    )
    assert approvals.proofs("merge", stranger_pr, issues, policy) != []


def test_incubating_evidence_waiver_waives_demo_requirement(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    epic = {**issue(9, "incubating", "epic"), "state": "OPEN"}
    monkeypatch.setattr(approvals, "issue_node", lambda _n: epic)
    policy = demo_policy(
        "incubating:\n  waive: [evidence]\ndemo:\n  required_paths:\n    - 'src/ui/**'\n"
    )
    pr = pull(body="Incubates: #9\n", labels=("incubating",))
    pr["files"] = {
        "nodes": [{"path": "src/ui/new.tsx", "changeType": "ADDED", "additions": 5, "deletions": 0}]
    }
    assert _ready(monkeypatch, capsys, pr, policy, [approved(1)])[0] == 0


def test_demo_verify_independent_of_required_paths_enforces_closing_attestation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(approvals, "writer", lambda login: login == "loop")
    policy = demo_policy("demo:\n  verify: true\n")
    issues = [approved(1, "area:web")]

    # No ## Demo comment and no required_paths -> passes without Demo: attestation.
    no_demo_pr = pull(body="## Evidence\n\nran\n", reviews=(VERDICT,))
    assert approvals.proofs("merge", no_demo_pr, issues, policy) == []

    # With a ## Demo comment, verdict without Demo: verified fails check merge.
    demo_body = f"## Demo\n\nHead: {HEAD}\n{ATTACHMENT_URL}\n"
    unverified_pr = pull(body="## Evidence\n\nran\n", comments=(demo_body,), reviews=(VERDICT,))
    gaps = approvals.proofs("merge", unverified_pr, issues, policy)
    assert len(gaps) == 1 and "Demo: verified" in gaps[0]

    # With Demo: verified closing line on the review, check merge passes.
    verified_pr = pull(
        body="## Evidence\n\nran\n", comments=(demo_body,), reviews=(VERDICT_WITH_DEMO,)
    )
    assert approvals.proofs("merge", verified_pr, issues, policy) == []

    # Demo: findings (not verified) does not satisfy demo.verify even if counts were 0.
    findings_review = {**VERDICT, "body": VERDICT["body"] + "\nDemo: findings — broken layout\n"}
    findings_pr = pull(
        body="## Evidence\n\nran\n", comments=(demo_body,), reviews=(findings_review,)
    )
    assert approvals.proofs("merge", findings_pr, issues, policy) != []


def test_parse_report_and_report_facts_preserve_closing_demo_attestation(tmp_path: Path) -> None:
    report = tmp_path / "pr7-v1.md"
    report.write_text(
        "Verifier: claude/test/high, pass 1\n\n"
        "## Criteria\n\n- check 1 -> test_x\n\n"
        f"Head: {HEAD}\n"
        "VERDICT: 0 blocker, 0 major, 0 minor\n"
        "SATISFIED: yes\n"
        "Risk: low — small UI change\n"
        "Demo: verified — button renders without errors\n"
    )
    _, head, _, closing, _ = approvals.parse_report(report)
    assert head == HEAD
    assert "Demo: verified — button renders without errors" in closing
    facts = approvals.report_facts(report)
    assert facts["demo"] == "verified — button renders without errors"

    # Without Demo: line, report_facts omits the `demo` key cleanly.
    plain = tmp_path / "pr7-v2.md"
    plain.write_text(
        "Verifier: claude/test/high, pass 1\n\n"
        "## Criteria\n\n- check 1 -> test_x\n\n"
        f"Head: {HEAD}\n"
        "VERDICT: 0 blocker, 0 major, 0 minor\n"
        "SATISFIED: yes\n"
        "Risk: low — backend change\n"
    )
    assert "demo" not in approvals.report_facts(plain)


def test_demo_brief_pointers_are_none_when_disabled_or_unmatched() -> None:
    off = demo_policy("")
    on_paths = demo_policy("demo:\n  required_paths:\n    - 'src/ui/**'\n")
    on_verify = demo_policy("demo:\n  verify: true\n")
    non_ui = pull(files=("src/api/a.py",))
    ui = pull(files=("src/ui/a.tsx",))
    ui_with_demo = pull(
        files=("src/ui/a.tsx",),
        comments=(f"## Demo\n\nHead: {HEAD}\n{ATTACHMENT_URL}\n",),
    )

    assert approvals.demo_worker_pointer(ui, [], off) is None
    assert approvals.demo_worker_pointer(non_ui, [], on_paths) is None
    ptr = approvals.demo_worker_pointer(ui, [], on_paths, skill_path="demo/SKILL.md")
    assert ptr is not None and "demo/SKILL.md" in ptr and "not-demoable" in ptr

    assert approvals.demo_verifier_pointer(ui_with_demo, off, "cmd", "demo/verify.md") is None
    assert approvals.demo_verifier_pointer(ui, on_verify, "cmd", "demo/verify.md") is None
    vptr = approvals.demo_verifier_pointer(
        ui_with_demo, on_verify, "python3 demo/scripts/demo_inspect.py", "demo/verify.md"
    )
    assert vptr is not None and "demo_inspect.py 7" in vptr and "demo/verify.md" in vptr


def test_stale_demo_head_does_not_hold_when_demo_off_or_at_check_build(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "writer", lambda login: login == "loop")
    issues = [approved(1, "area:web")]
    stale_demo = f"## Demo\n\nHead: {'b' * 40}\n{ATTACHMENT_URL}\n"
    pr = pull(
        body="## Evidence\n\nran\n",
        files=("src/ui/Button.tsx",),
        comments=(stale_demo,),
        reviews=(VERDICT,),
    )

    # 1. With no `demo:` policy (default off), a stale Head: does not hold build, ready, or merge.
    off = demo_policy("")
    assert approvals.proofs("build", pr, issues, off) == []
    assert _ready(monkeypatch, capsys, pr, off, issues)[0] == 0
    assert approvals.proofs("merge", pr, issues, off) == []

    # 2. With demo.required_paths matched, check build does not refuse a stale demo (ready/merge do).
    req = demo_policy("demo:\n  required_paths:\n    - 'src/ui/**'\n")
    assert approvals.proofs("build", pr, issues, req) == []
    assert _ready(monkeypatch, capsys, pr, req, issues)[0] == 1
    assert any("not the PR head" in g for g in approvals.proofs("merge", pr, issues, req))

    # 3. With demo.verify: true, check build does not refuse a stale demo (ready/merge do).
    ver = demo_policy("demo:\n  verify: true\n")
    assert approvals.proofs("build", pr, issues, ver) == []
    assert _ready(monkeypatch, capsys, pr, ver, issues)[0] == 1
    assert any("not the PR head" in g for g in approvals.proofs("merge", pr, issues, ver))
