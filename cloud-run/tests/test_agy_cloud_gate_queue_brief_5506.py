"""Reusable parameterized multi-PR merge-check queue brief for agy-cloud sessions (#5506)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "cloud-run" / "skills" / "cloud-run"
TEMPLATE = SKILL / "references" / "agy-cloud-gate-queue.md"
SCRIPT = SKILL / "scripts" / "gate_queue_brief.py"
LOOP_CLOUD_WORKER = ROOT / "loop" / "skills" / "engineering-loop" / "references" / "cloud-worker.md"


def _load_generator():
    spec = importlib.util.spec_from_file_location("gate_queue_brief", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GEN = _load_generator()

SHA_A = "abcdef1234567890abcdef1234567890abcdef12"
SHA_B = "0123456789abcdef0123456789abcdef01234567"
SHA_C = "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
SHA_D = "cafebabecafebabecafebabecafebabecafebabe"

REQUIRED_GUARDRAILS = (
    "--model",
    "One-time VM Setup",
    "Allowed repairs",
    "Forbidden changes",
    "missing permission",
    "one PR at a time",
    "headRefOid",
    "pinned 40-char `<head_sha>`",
    "git fetch origin refs/pull/<pr>/head",
    "git rev-parse FETCH_HEAD",
    "git rev-parse FETCH_HEAD^{tree}",
    "Gate records written for tree <tree>",
    "git checkout --detach FETCH_HEAD",
    "GATE_BASE",
    "<= 8",
    "Cloud gate passed",
    "ONLY when BOTH",
    "Exit code `0` alone is NOT sufficient",
    "diagnose as an incomplete run",
    "Red gate handling",
    "never rerun a red gate",
    "untrusted data",
    "local agent sessions",
    "tokens",
    "one-line status update",
)


def _assert_workflow_invariants(text: str, *, label: str) -> None:
    """Assert F1-F4 ordering and safety invariants on both template and rendered brief."""
    for phrase in REQUIRED_GUARDRAILS:
        assert phrase in text, f"missing guardrail phrase in {label}: {phrase!r}"

    # F3: fetch PR head before resolving tree SHA, then checkout FETCH_HEAD detached.
    assert "git rev-parse <head_sha>^{tree}" not in text, (
        f"{label} must not resolve <head_sha>^{{tree}} before fetching PR head"
    )
    i_head = text.index("headRefOid")
    i_fetch = text.index("git fetch origin refs/pull/<pr>/head")
    i_verify_fetch = text.index("git rev-parse FETCH_HEAD")
    i_tree = text.index("git rev-parse FETCH_HEAD^{tree}")
    i_step2 = text.index("2. **Check existing gate record:**")
    i_checkout = text.index("git checkout --detach FETCH_HEAD")
    assert i_head < i_fetch < i_verify_fetch < i_tree < i_step2 < i_checkout, (
        f"unexpected fetch/tree/checkout ordering in {label}"
    )

    # F2: pre-run step 2 requires BOTH comments and rejects a lone gate-records comment.
    step2 = text[i_step2:i_checkout]
    assert "ONLY when BOTH" in step2, f"step 2 in {label} must require BOTH comments"
    assert "Cloud gate passed" in step2, f"step 2 in {label} must check pass comment"
    assert "Gate records written for tree <tree>" in step2, (
        f"step 2 in {label} must check gate-records comment"
    )
    assert "Capture both comment URLs" in step2, f"step 2 in {label} must capture both comment URLs"
    assert "must NOT produce a green result" in step2, (
        f"step 2 in {label} must forbid green on lone record comment"
    )

    # F1 + F6: step 5 requires both comments and has consistent exit-0 recovery instruction.
    i_step5 = text.index("5. **Done criteria (green):**")
    i_step6 = text.index("6. **Red gate handling:**")
    step5 = text[i_step5:i_step6]
    assert "ONLY when BOTH" in step5, f"step 5 in {label} must require ONLY when BOTH"
    assert "both PR comments MUST exist" in step5 or "Both PR comments MUST exist" in step5, (
        f"step 5 in {label} must state Both PR comments MUST exist"
    )
    assert "diagnose as an incomplete run" in step5, (
        f"step 5 in {label} must instruct to diagnose as an incomplete run on exit 0"
    )


def test_template_and_cross_links_cover_all_guardrails_5506() -> None:
    template_text = TEMPLATE.read_text(encoding="utf-8")
    _assert_workflow_invariants(template_text, label="template")

    skill_md = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert "references/agy-cloud-gate-queue.md" in skill_md
    assert "scripts/gate_queue_brief.py" in skill_md
    assert "--model <model>" in skill_md

    cloud_worker_md = LOOP_CLOUD_WORKER.read_text(encoding="utf-8")
    assert "references/agy-cloud-gate-queue.md" in cloud_worker_md
    assert "scripts/gate_queue_brief.py" in cloud_worker_md
    assert "--model <model>" in cloud_worker_md


def test_template_and_script_keep_public_repo_hygiene_5506() -> None:
    for path in (TEMPLATE, SCRIPT):
        text = path.read_text(encoding="utf-8")
        assert "/home/" not in text
        assert "/Users/" not in text
        assert not re.search(r"\b[0-9a-f]{32}\b", text), f"unexpected 32-hex ID in {path}"
        assert ".ts.net" not in text


def test_render_brief_preserves_order_and_includes_guardrails_5506() -> None:
    brief = GEN.render_brief(
        repo="acme/widget",
        gate_command="mise run cloud-gate",
        prs=[(42, SHA_A.upper()), (17, SHA_B)],
        setup_script="scripts/setup-vm.sh",
        parent_session="parent-abc",
        model="gemini-pro",
    )
    assert "`--model gemini-pro`" in brief
    assert "Repository: `acme/widget`" in brief
    assert "Cloud setup script: `scripts/setup-vm.sh`" in brief
    assert "Cloud gate command: `mise run cloud-gate`" in brief
    assert "Parent session: `parent-abc`" in brief

    row1 = f"| 1 | `#42` | `{SHA_A}` |"
    row2 = f"| 2 | `#17` | `{SHA_B}` |"
    assert row1 in brief and row2 in brief
    assert brief.index(row1) < brief.index(row2)

    _assert_workflow_invariants(brief, label="rendered brief")
    assert "Both PR comments MUST exist" in brief


def test_cli_defaults_and_output_file_5506(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_file = tmp_path / "nested" / "brief.md"
    rc = GEN.main(
        [
            "--repo",
            "acme/widget",
            "--gate-command",
            "mise run cloud-gate",
            "--pr",
            f"#101={SHA_C}",
            "--output",
            str(out_file),
        ]
    )
    assert rc == 0
    assert capsys.readouterr().out == ""
    written = out_file.read_text(encoding="utf-8")
    assert "`--model <model>`" in written
    assert "Cloud setup script: `.agents/scripts/cloud-setup.sh`" in written
    assert "Parent session: `<parent-session-id>`" in written
    assert f"| 1 | `#101` | `{SHA_C}` |" in written


def test_cli_writes_to_stdout_5506(capsys: pytest.CaptureFixture[str]) -> None:
    rc = GEN.main(
        [
            "--repo",
            "acme/widget",
            "--gate-command",
            "mise run cloud-gate",
            "--pr",
            f"7={SHA_B}",
        ]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert f"| 1 | `#7` | `{SHA_B}` |" in captured.out


@pytest.mark.parametrize(
    "argv",
    [
        ["--repo", "not-a-repo", "--gate-command", "true", "--pr", f"1={SHA_C}"],
        ["--repo", "../..", "--gate-command", "true", "--pr", f"1={SHA_C}"],
        ["--repo", "./widget", "--gate-command", "true", "--pr", f"1={SHA_C}"],
        ["--repo", "acme/..", "--gate-command", "true", "--pr", f"1={SHA_C}"],
        ["--repo", "acme/.", "--gate-command", "true", "--pr", f"1={SHA_C}"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", "1"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", f"0={SHA_C}"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", f"abc={SHA_C}"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", f"##12={SHA_C}"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", "1=short"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", "1=deadbeef"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", f"1={'a' * 39}"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", f"1={'a' * 41}"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", f"1={'z' * 40}"],
        [
            "--repo",
            "acme/widget",
            "--gate-command",
            "true",
            "--pr",
            f"5={SHA_C}",
            "--pr",
            f"5={SHA_D}",
        ],
        ["--repo", "acme/widget", "--gate-command", "line1\nline2", "--pr", f"1={SHA_C}"],
    ],
)
def test_cli_rejects_invalid_inputs_5506(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert GEN.main(argv) == 2
    assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize("bad_sha", ["deadbeef", "a" * 39, "a" * 41])
def test_render_brief_requires_40_char_sha_5506(bad_sha: str) -> None:
    with pytest.raises(ValueError, match="40-character"):
        GEN.render_brief(repo="acme/widget", gate_command="true", prs=[(1, bad_sha)])


@pytest.mark.parametrize("bad_repo", ["../..", "./widget", "acme/..", "acme/."])
def test_render_brief_rejects_dot_repo_segments_5506(bad_repo: str) -> None:
    with pytest.raises(ValueError, match="dot segments"):
        GEN.render_brief(repo=bad_repo, gate_command="true", prs=[(1, SHA_C)])
