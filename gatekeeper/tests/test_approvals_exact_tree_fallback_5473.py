"""approvals.py: an exact-tree gate pass record is always accepted for a step with `paths` regardless of the
`Inputs:` key formula that wrote it, while `inputs_key` still governs cross-tree reuse (#5473)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, gatekeeper_md, git_in

REAL_RECORD_REF = approvals.record_ref
REAL_PUSH_RECORD = approvals.push_record
REAL_INPUT_CANDIDATES = approvals.input_candidates
LEGACY_INPUTS = "1" * 64


def _iso(ts: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


@pytest.fixture
def origin_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A real bare origin and clone with a `paths`-declaring step `lint`."""
    from test_approvals import DROP_RECORDS

    monkeypatch.setattr(approvals, "record_ref", REAL_RECORD_REF)
    monkeypatch.setattr(approvals, "push_record", REAL_PUSH_RECORD)
    monkeypatch.setattr(approvals, "input_candidates", REAL_INPUT_CANDIDATES)
    monkeypatch.setattr(approvals, "drop_records", DROP_RECORDS)
    monkeypatch.setattr(approvals, "default_branch", lambda: "main")
    monkeypatch.setattr(approvals, "open_heads", list)

    origin, work = tmp_path / "origin.git", tmp_path / "work"
    git_in(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    work.mkdir()
    git_in(work, "init", "-q", "-b", "main")
    git_in(work, "config", "user.email", "loop@example.com")
    git_in(work, "config", "user.name", "loop")
    git_in(work, "remote", "add", "origin", str(origin))

    command = "true lint"
    policy_text = gatekeeper_md(
        "checks:\n  steps:\n"
        f"    - name: lint\n      command: {command}\n      where: any\n      paths: [app.py]\n"
    )
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(policy_text)))
    monkeypatch.chdir(work)

    def commit(files: dict[str, str]) -> tuple[str, str]:
        for name, body in files.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        git_in(work, "add", "-A")
        git_in(work, "commit", "-qm", "change")
        return (
            git_in(work, "rev-parse", "HEAD").strip(),
            git_in(work, "rev-parse", "HEAD^{tree}").strip(),
        )

    head, tree = commit({"app.py": "value = 1\n", "docs/readme.md": "# docs\n"})
    git_in(work, "push", "-q", "origin", "HEAD:refs/heads/main")
    git_in(work, "fetch", "-q", "origin")
    step = approvals.gate_plan()[0]
    key = approvals.inputs_key(tree, step)
    assert key is not None and key != LEGACY_INPUTS
    return {
        "origin": origin,
        "work": work,
        "command": command,
        "head": head,
        "tree": tree,
        "step": step,
        "key": key,
        "commit": commit,
    }


@pytest.mark.parametrize(
    "record_form", ["ref_legacy_inputs", "branch_inputs_tail", "ref_no_inputs"]
)
def test_exact_tree_origin_record_with_legacy_or_missing_inputs_key_is_accepted(
    origin_repo: dict[str, Any],
    record_form: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An exact-tree pass on origin counts for `gate-record`, `origin_pass` (`pending_gate`), `step_pass`,
    and `reusable` even when its `Inputs:` line was written by an older formula or omitted."""
    head, tree, command, step = (
        origin_repo["head"],
        origin_repo["tree"],
        origin_repo["command"],
        origin_repo["step"],
    )
    rec: dict[str, Any] = {
        "head": head,
        "tree": tree,
        "command": command,
        "env": {},
        "time": "2026-01-01T00:00:00Z",
    }
    if record_form != "ref_no_inputs":
        rec["inputs"] = LEGACY_INPUTS

    name = approvals.record_name(tree, command)
    commit = approvals.record_commit(rec)
    if record_form == "branch_inputs_tail":
        ref = approvals.RECORD_BRANCH.format(f"{name}-{LEGACY_INPUTS[:12]}")
    else:
        ref = approvals.RECORD_REF.format(name)
    git_in(origin_repo["work"], "push", "-q", "origin", f"{commit}:{ref}")
    shutil.rmtree(approvals.local_ci_dir(), ignore_errors=True)

    # gate-record accepts the exact-tree record
    capsys.readouterr()
    assert approvals.main(["gate-record", head]) == 0
    out = capsys.readouterr().out
    assert f"recorded: {approvals.described(tree, head, command)}" in out
    assert ref in out

    # origin_pass and pending_gate accept the exact-tree record
    found_origin = approvals.origin_pass(tree, step)
    assert found_origin is not None
    assert (found_origin["tree"], found_origin["ref"], found_origin["step"]) == (tree, ref, "lint")

    posted: list[tuple[str, str, str]] = []
    monkeypatch.setattr(approvals, "stated", lambda *_a, **_k: None)
    monkeypatch.setattr(
        approvals, "post_status", lambda h, ctx, desc, *_a: posted.append((h, ctx, desc))
    )
    assert approvals.pending_gate(7, head) is True
    assert len(posted) == 1 and posted[0][0] == head and posted[0][1] == approvals.PUBLISHED

    # step_pass and reusable accept the exact-tree record
    found_step = approvals.step_pass(head, tree, step, show=False)
    assert found_step is not None and found_step["tree"] == tree and found_step["ref"] == ref
    whole = approvals.reusable(head)
    assert whole is not None and whole["tree"] == tree and whole["published"] is True


def test_exact_tree_local_record_with_legacy_inputs_key_is_accepted_by_step_pass_and_reusable(
    origin_repo: dict[str, Any],
) -> None:
    """A sound local exact-tree record on `held` is accepted by `step_pass` and `reusable` regardless of its
    `inputs` field."""
    head, tree, command, step = (
        origin_repo["head"],
        origin_repo["tree"],
        origin_repo["command"],
        origin_repo["step"],
    )
    shutil.rmtree(approvals.local_ci_dir(), ignore_errors=True)
    approvals.stored(
        {
            "head": head,
            "tree": tree,
            "command": command,
            "exit": 0,
            "env": {},
            "time": "2026-01-01T00:00:00Z",
            "step": "lint",
            "inputs": LEGACY_INPUTS,
        }
    )
    found = approvals.step_pass(head, tree, step, show=False)
    assert found is not None and found["tree"] == tree and found["step"] == "lint"
    whole = approvals.reusable(head)
    assert whole is not None and whole["tree"] == tree


def test_different_tree_with_mismatched_inputs_key_is_still_rejected(
    origin_repo: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """`inputs_key` still governs cross-tree reuse: a record on tree A with a legacy `Inputs:` key is NOT reused
    on tree B (even when `app.py` is unchanged)."""
    a_head, a_tree, command, step = (
        origin_repo["head"],
        origin_repo["tree"],
        origin_repo["command"],
        origin_repo["step"],
    )
    approvals.push_record(
        {
            "head": a_head,
            "tree": a_tree,
            "command": command,
            "env": {},
            "time": "2026-01-01T00:00:00Z",
            "inputs": LEGACY_INPUTS,
        }
    )
    b_head, b_tree = origin_repo["commit"]({"docs/readme.md": "# docs changed\n"})
    assert b_tree != a_tree
    shutil.rmtree(approvals.local_ci_dir(), ignore_errors=True)

    assert approvals.origin_pass(b_tree, step) is None
    assert approvals.step_pass(b_head, b_tree, step, show=False) is None
    assert approvals.reusable(b_head) is None
    capsys.readouterr()
    assert approvals.main(["gate-record", b_head]) == 1
    out = capsys.readouterr().out
    assert f"no record of `{command}` with inputs {origin_repo['key']} on tree {b_tree}" in out


def test_unsound_exact_tree_records_and_rerun_are_still_rejected(
    origin_repo: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exact-tree fallback preserves all soundness checks: `--rerun` (`FRESH`), rerun-only origin records,
    wrong env, wrong command, and `select.unkeyed` all still reject."""
    head, tree, command, step = (
        origin_repo["head"],
        origin_repo["tree"],
        origin_repo["command"],
        origin_repo["step"],
    )
    shutil.rmtree(approvals.local_ci_dir(), ignore_errors=True)

    # 1. Rerun-only record (LOOP_RERUN in env + 8-hex suffix) is not a normal pass
    approvals.push_record(
        {
            "head": head,
            "tree": tree,
            "command": command,
            "env": {approvals.RERUN_VAR: "1"},
            "time": "2026-01-01T00:00:00Z",
            "inputs": LEGACY_INPUTS,
        }
    )
    assert approvals.origin_pass(tree, step) is None
    assert approvals.step_pass(head, tree, step, show=False) is None
    assert approvals.reusable(head) is None
    assert approvals.main(["gate-record", head]) == 1

    # 2. Wrong command on exact tree is rejected
    approvals.push_record(
        {
            "head": head,
            "tree": tree,
            "command": "true other",
            "env": {},
            "time": "2026-01-01T00:00:00Z",
            "inputs": LEGACY_INPUTS,
        }
    )
    assert approvals.origin_pass(tree, step) is None
    assert approvals.step_pass(head, tree, step, show=False) is None
    assert approvals.main(["gate-record", head]) == 1

    # 3. Wrong env on exact tree is rejected, and gate-record reports the env mismatch in `why`
    wrong_env_ref = approvals.push_record(
        {
            "head": head,
            "tree": tree,
            "command": command,
            "env": {"TIER": "1"},
            "time": "2026-01-01T00:00:00Z",
            "inputs": LEGACY_INPUTS,
        }
    )
    why: list[str] = []
    assert approvals.origin_pass(tree, step) is None
    assert approvals.step_pass(head, tree, step, why=why, show=False) is None
    assert any("Env:" in line for line in why)
    capsys.readouterr()
    assert approvals.main(["gate-record", head]) == 1
    out = capsys.readouterr().out
    assert "Env:" in out

    # Replace with a sound exact-tree record for FRESH and unkeyed checks
    git_in(origin_repo["work"], "push", "-q", "origin", f":{wrong_env_ref}")
    approvals.push_record(
        {
            "head": head,
            "tree": tree,
            "command": command,
            "env": {},
            "time": "2026-01-01T00:00:00Z",
            "inputs": LEGACY_INPUTS,
        }
    )
    assert approvals.step_pass(head, tree, step, show=False) is not None

    # 4. --rerun (FRESH) ignores even a sound exact-tree record
    token = approvals.FRESH.set(True)
    try:
        assert approvals.step_pass(head, tree, step, show=False) is None
        assert approvals.reusable(head) is None
    finally:
        approvals.FRESH.reset(token)

    # 5. select.unkeyed ignores even a sound exact-tree record
    unkeyed_policy = gatekeeper_md(
        "checks:\n  steps:\n"
        f"    - name: lint\n      command: {command}\n      where: any\n      paths: [app.py]\n"
        "select:\n  unkeyed: [lint]\n"
    )
    monkeypatch.setattr(approvals, "project", lambda: (None, approvals.Policy(unkeyed_policy)))
    unkeyed_step = approvals.gate_plan()[0]
    assert approvals.origin_pass(tree, unkeyed_step) is None
    assert approvals.step_pass(head, tree, unkeyed_step, show=False) is None
    assert approvals.reusable(head) is None


def test_drop_records_keeps_open_pr_exact_tree_record_with_legacy_inputs_key(
    origin_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`drop_records` keeps an open PR's exact-tree record even when its `Inputs:` key is legacy and older than
    both `RECORD_AGE` and `INPUTS_RECORD_AGE`, including when another PR sharing that tree lands, and prunes it
    once no open PR holds that tree."""
    from test_approvals import loop_gate_branches

    origin, work, command = origin_repo["origin"], origin_repo["work"], origin_repo["command"]
    pr_head, pr_tree = origin_repo["commit"]({"docs/readme.md": "# open pr\n"})
    # Another commit with the exact same tree (e.g. a sibling PR landing the same tree)
    git_in(work, "commit", "-q", "--allow-empty", "-m", "sibling same tree")
    sibling_head = git_in(work, "rev-parse", "HEAD").strip()
    assert approvals.tree_of(sibling_head) == pr_tree

    # Backdate past both RECORD_AGE (1d) and INPUTS_RECORD_AGE (30d)
    ancient_ts = int(time.time()) - approvals.INPUTS_RECORD_AGE - 7200
    legacy_ref = approvals.push_record(
        {
            "head": pr_head,
            "tree": pr_tree,
            "command": command,
            "env": {},
            "time": _iso(ancient_ts),
            "inputs": LEGACY_INPUTS,
        }
    )
    assert loop_gate_branches(origin) == {legacy_ref}

    # Open PR holds `pr_tree`: daily prune keeps it despite legacy Inputs: key and age
    monkeypatch.setattr(approvals, "open_heads", lambda: [pr_head])
    approvals.drop_records([])
    assert loop_gate_branches(origin) == {legacy_ref}

    # Even if a sibling PR with the same tree lands, the still-open PR's exact-tree record is kept
    approvals.drop_records([sibling_head])
    assert loop_gate_branches(origin) == {legacy_ref}

    # Once no open PR holds `pr_tree`, the expired legacy record is pruned
    monkeypatch.setattr(approvals, "open_heads", list)
    approvals.drop_records([])
    assert loop_gate_branches(origin) == set()
