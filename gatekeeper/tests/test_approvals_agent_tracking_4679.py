"""The gatekeeper reads no agent bookkeeping (#4679): `check merge` and `land`'s proof gaps pass a PR with no `Impl:`
line, no claim (`Assigned:` or `Handover:` record), no `Owner:` record, no issue `Session` field and no assignee when
its proofs hold, whatever the loop's `workflow.session_required` says (.agents/loop.yml since #4755); `check session` is gone; and every proof still
refuses as before. The check verbs print one JSON document under `--json` with the verb's exit code (#4287), kept here
for `build` and `merge`. The claims and their records moved to engineering-loop's loop.py (loop/tests/test_loop_claim*.py)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import VERDICT, approvals, approved, held, labelled, note, pull
from test_approvals import PROJECT, TRACKER, in_project, loop_md

SERVER = "https://example.test"
LEAD, OTHER = f"{SERVER}/c/{'1' * 32}", f"{SERVER}/c/{'2' * 32}"
IMPL = "codex/gpt-5/high"  # not the verdict's family, so the verifier rule holds nothing
EVIDENCE = "## Evidence\n\nlog line\n"
# the loop's session keys, .agents/loop.yml's `workflow:` since #4755: the gatekeeper never reads them
OPTED_IN = "workflow:\n  session_required: true\n"
FIELD_ONLY = "workflow:\n  session_field_id: 42\n"


def claimed(session: str = LEAD, record: str = "Assigned") -> str:
    return approvals.fold(f"{record}: @ann", details=f"By: loop\nPR: #7\nSession: {session}")


def issue(*, comments: tuple[str, ...] = (), assignee: bool = False) -> dict[str, Any]:
    """Closing issue 1, its spec approved; no claim and no assignee unless a test says otherwise."""
    found = approved(1, "area:web", "kind:bug")
    found["comments"]["nodes"] += [note(body) for body in comments]
    return held(found, *(["ann"] if assignee else []), events=(labelled("ann"),))


def free() -> dict[str, Any]:
    """An approved, categorised issue no one holds and no claim names."""
    return held(approved(1, "area:web", "kind:bug"), events=(labelled("ann"),))


def bare(body: str = EVIDENCE, **fields: Any) -> dict[str, Any]:
    """A PR whose proofs hold (a satisfied verdict, evidence) and that carries no agent bookkeeping at all: no `Impl:`
    line, no `Owner:` record, no assignee."""
    pr = pull(reviews=(VERDICT,), body=body, **fields)
    pr["assignees"] = {"nodes": []}
    return pr


def run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    point: str,
    pr: dict[str, Any],
    *issues: dict[str, Any],
    flags: tuple[str, ...] = (),
    root: Path | None = None,
) -> tuple[int, str]:
    """`check <point> 7` over `pr` and its closing `issues`, in the fixture project (or its copy at `root`)."""
    in_project(monkeypatch)
    if root is not None:
        monkeypatch.chdir(root)
    pr["closingIssuesReferences"]["nodes"] = list(issues)
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"check"})
    code = approvals.main(["check", point, "7", *flags])
    return code, capsys.readouterr().out


def with_workflow(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, workflow: str) -> Path:
    """A copy of the fixture project whose .agents/loop.yml holds `workflow` (none where it is empty), run in."""
    in_project(monkeypatch)
    root = tmp_path / "project"
    shutil.copytree(PROJECT, root)
    if workflow:
        (root / ".agents").mkdir()
        (root / ".agents" / "loop.yml").write_text(workflow)
    monkeypatch.chdir(root)
    return root


def one_document(out: str) -> dict[str, Any]:
    assert len(out.strip().splitlines()) == 1, out  # a single document, no human lines beside it
    found: dict[str, Any] = json.loads(out)
    return found


# --- no agent bookkeeping is a merge gap ---


WORKFLOWS = {"plain": "", "session_required": OPTED_IN, "session_field_id": FIELD_ONLY}


@pytest.mark.parametrize("workflow", WORKFLOWS.values(), ids=WORKFLOWS.keys())
def test_check_merge_passes_a_pr_with_no_impl_claim_owner_or_session_field_when_its_proofs_hold(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    workflow: str,
) -> None:
    """The real policy text, through `check merge` and land's proof gaps: no `Impl:`, claim, `Owner:` record,
    `Session` field or assignee is asked for, even where the loop's workflow asks for sessions."""
    root = with_workflow(monkeypatch, tmp_path, workflow)
    monkeypatch.setattr(approvals, "project", lambda: (TRACKER, loop_md()))
    code, out = run(monkeypatch, capsys, "merge", bare(), issue(), root=root)
    assert code == 0, out
    pr = bare()
    pr["closingIssuesReferences"]["nodes"] = [issue()]
    assert approvals.proof_gaps(pr, TRACKER, loop_md())[0] == []


@pytest.mark.parametrize(
    "records",
    [
        (claimed(OTHER),),  # another session's claim
        (claimed(LEAD), claimed(OTHER, "Handover")),  # a handover to another session
        (claimed(LEAD, "Released"),),  # a released claim
    ],
)
def test_check_merge_reads_no_claim_handover_or_owner_record(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    records: tuple[str, ...],
) -> None:
    root = with_workflow(monkeypatch, tmp_path, OPTED_IN)
    monkeypatch.setattr(approvals, "project", lambda: (TRACKER, loop_md()))
    stale = bare(f"{EVIDENCE}\nImpl: {IMPL} · Session: {LEAD}\n", comments=(f"Owner: {OTHER}\n",))
    code, out = run(monkeypatch, capsys, "merge", stale, issue(comments=records), root=root)
    assert code == 0, out


@pytest.mark.parametrize(
    "impl", ["Impl:", "Impl: codex", "Impl: a/b/c/d", f"Impl: {IMPL} · Session: typo"]
)
def test_an_impl_line_of_any_form_is_no_merge_gap(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], impl: str
) -> None:
    code, out = run(monkeypatch, capsys, "merge", bare(f"{EVIDENCE}\n{impl}\n"), issue())
    assert code == 0, out


def test_check_build_writes_no_claim_assignee_owner_record_or_field(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    assigned: list[tuple[Any, ...]],
) -> None:
    """`check build` reads another session's claim as nothing and writes no record: building's claim is loop.py's."""
    monkeypatch.setenv("LOOP_SESSION_URL", LEAD)
    posted: list[tuple[int, str]] = []
    monkeypatch.setattr(approvals, "comment", lambda number, body: posted.append((number, body)))
    code, out = run(monkeypatch, capsys, "build", bare(), issue(comments=(claimed(OTHER),)))
    assert code == 0, out
    assert (posted, assigned) == ([], [])


def test_check_session_is_gone(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        approvals.main(["check", "session", "7"])
    assert raised.value.code == 2
    assert "invalid choice: 'session'" in capsys.readouterr().err
    for verb in (
        ["claim", "1"],
        ["record", "waiting", "7", "--on", "x"],
        ["wait-on", "7", "--on", "x"],
    ):
        with pytest.raises(SystemExit):
            approvals.main(verb)
    capsys.readouterr()


@pytest.mark.parametrize(
    ("pr", "wanted"),
    [
        (bare(""), "has no `## Evidence` section"),
        (pull(body=EVIDENCE), "no verifier review posted"),
    ],
)
def test_the_proofs_still_refuse_a_pr_with_no_bookkeeping(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pr: dict[str, Any],
    wanted: str,
) -> None:
    code, out = run(monkeypatch, capsys, "merge", dict(pr), issue())
    assert code == 1, out
    assert wanted in out, out


# --- --json and the Check Run (#4287) ---


@pytest.mark.parametrize(
    ("point", "pr", "closing", "code"),
    [
        ("merge", bare(), issue(), 0),
        ("merge", bare(""), issue(), 1),  # no evidence: refused
        ("build", bare(), free(), 0),
        (
            "build",
            bare(),
            held(approved(1, "area:web"), events=(labelled("ann"),)),
            1,
        ),  # no category label: refused
    ],
)
def test_json_or_check_run_documents_carry_the_exit_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    point: str,
    pr: dict[str, Any],
    closing: dict[str, Any],
    code: int,
) -> None:
    got, out = run(monkeypatch, capsys, point, dict(pr), closing, flags=("--json",))
    document = one_document(out)
    assert got == code == document["exit"]
    assert document["ok"] is (code == 0)
    assert document["pr"] == 7


def test_json_or_check_run_outside_keeps_its_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(approvals, "outside", lambda _pull, _loop: "PR #7 is outside the loop")
    got, out = run(monkeypatch, capsys, "merge", pull(body=EVIDENCE), flags=("--json",))
    assert got == approvals.OUTSIDE and one_document(out)["exit"] == approvals.OUTSIDE


def test_check_json_refuses_the_session_point(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        approvals.main(["check", "session", "7", "--json"])
    capsys.readouterr()
    assert approvals.JSON_POINTS == ("build", "merge")


@pytest.mark.parametrize("point", ["build", "merge"])
def test_f2_a_forge_read_error_is_one_json_document_and_exit_1(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    point: str,
) -> None:
    in_project(monkeypatch)

    def refuse(_number: int) -> dict[str, Any]:
        raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502")

    monkeypatch.setattr(approvals, "pull_request", refuse)
    code = approvals.main(["check", point, "7", "--json"])
    document = one_document(capsys.readouterr().out)
    assert code == 1 == document["exit"] and document["ok"] is False
    assert document["state"] == "refused" and "HTTP 502" in document["errors"][0]


def test_f2_json_or_check_run_a_pending_merge_is_exit_3_and_a_waiting_document(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pr = bare(checks=(("check", "IN_PROGRESS"),))
    code, out = run(monkeypatch, capsys, "merge", pr, issue(), flags=("--json",))
    document = one_document(out)
    assert code == approvals.WAITING == document["exit"]
    assert document["state"] == "waiting" and document["ok"] is False


@pytest.mark.parametrize("point", ["build", "merge"])
def test_json_or_check_run_a_preflight_that_fails_is_one_refused_document(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    point: str,
) -> None:
    """Origin and upstream with no gh default: `one_repo` refuses before any check runs, as the verb's document."""
    monkeypatch.chdir(tmp_path)
    for cmd in (
        ["init", "-q"],
        ["remote", "add", "origin", "https://github.com/a/one.git"],
        ["remote", "add", "upstream", "https://github.com/b/two.git"],
    ):
        subprocess.run(["git", *cmd], check=True, capture_output=True)
    code = approvals.main(["check", point, "7", "--json"])
    document = one_document(capsys.readouterr().out)
    assert code == 1 == document["exit"] and document["ok"] is False
    assert document["state"] == "refused" and document["point"] == point
    assert any("gh repo set-default" in e for e in document["errors"])


@pytest.mark.parametrize("point", ["build", "merge"])
@pytest.mark.parametrize("raised", ["lookup", "exit", "os"])
def test_json_or_check_run_a_policy_lookup_or_exit_that_fails_is_one_document(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    point: str,
    raised: str,
) -> None:
    errors = {
        "lookup": subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 502"),
        "exit": SystemExit("fatal: no remote"),
        "os": OSError("no such file"),
    }
    in_project(monkeypatch)

    def failing(*_a: Any, **_k: Any) -> Any:
        raise errors[raised]

    monkeypatch.setattr(approvals, "one_repo", lambda: None)
    monkeypatch.setattr(approvals, "pull_request", failing)
    monkeypatch.setattr(approvals, "project", failing)
    code = approvals.main(["check", point, "7", "--json"])
    document = one_document(capsys.readouterr().out)
    assert code == 1 == document["exit"] and document["state"] == "refused"
    assert document["errors"] and document["ok"] is False


BAD_BASE_POLICIES = {
    "a malformed whole number": "verifier:\n  max_passes: nope\n",
    "a quoted boolean": "spec:\n  required: 'true'\n",
    "a duplicate key": "spec:\n  required: true\n  required: false\n",
}


@pytest.mark.parametrize("text", BAD_BASE_POLICIES.values(), ids=BAD_BASE_POLICIES.keys())
@pytest.mark.parametrize("flags", [(), ("--json",)])
@pytest.mark.parametrize("point", ["build", "merge"])
def test_json_or_check_run_a_refused_base_policy_refuses_every_check(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    point: str,
    flags: tuple[str, ...],
    text: str,
) -> None:
    """The PR is fine and the default branch's policy is valid; only the policy of the PR's own base, which `check`
    reads under `policy_from`, is refused by the parser."""
    in_project(monkeypatch)
    real = approvals.policy_file
    monkeypatch.setattr(
        approvals,
        "policy_file",
        lambda root, name, base: text if base == "main" else real(root, name, base),
    )
    pr = bare(f"{EVIDENCE}\nImpl: {IMPL}\n")
    pr["closingIssuesReferences"]["nodes"] = [issue()]
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"check"})
    code = approvals.main(["check", point, "7", *flags])
    out = capsys.readouterr().out
    assert code == 1, out
    if flags:
        document = one_document(out)
        assert document["ok"] is False and document["state"] == "refused" and document["exit"] == 1
        assert document["errors"], document


def test_json_or_check_run_an_absent_base_policy_still_checks_the_universal_rules(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    in_project(monkeypatch)
    real = approvals.project
    monkeypatch.setattr(approvals, "project", lambda: (real()[0], None))
    pr = bare()
    pr["closingIssuesReferences"]["nodes"] = [issue()]
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(approvals, "required_checks", lambda _base: {"check"})
    code = approvals.main(["check", "merge", "7", "--json"])
    document = one_document(capsys.readouterr().out)
    assert code == 0 and document["exit"] == 0 and document["state"] == "allowed", document
    pr["body"] = ""  # and a body with no evidence is still refused
    assert approvals.main(["check", "merge", "7"]) == 1
