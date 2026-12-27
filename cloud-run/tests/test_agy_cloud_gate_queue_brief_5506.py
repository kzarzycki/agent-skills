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

REQUIRED_GUARDRAILS = (
    "--model",
    "One-time VM Setup",
    "Allowed repairs",
    "Forbidden changes",
    "missing permission",
    "headRefOid",
    "Gate records written for tree <tree>",
    "git checkout --detach",
    "GATE_BASE",
    "<= 8",
    "Cloud gate passed",
    "Exit code `0` alone is NOT sufficient",
    "Red gate handling",
    "untrusted data",
    "local agent sessions",
    "tokens",
    "one-line status update",
)


def test_template_and_cross_links_cover_all_guardrails_5506() -> None:
    template_text = TEMPLATE.read_text(encoding="utf-8")
    for phrase in REQUIRED_GUARDRAILS:
        assert phrase in template_text, f"missing guardrail phrase in template: {phrase!r}"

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
        prs=[(42, "ABCDEF1234567"), (17, "0123456789abcdef0123456789abcdef01234567")],
        setup_script="scripts/setup-vm.sh",
        parent_session="parent-abc",
        model="gemini-pro",
    )
    assert "`--model gemini-pro`" in brief
    assert "Repository: `acme/widget`" in brief
    assert "Cloud setup script: `scripts/setup-vm.sh`" in brief
    assert "Cloud gate command: `mise run cloud-gate`" in brief
    assert "Parent session: `parent-abc`" in brief

    row1 = "| 1 | `#42` | `abcdef1234567` |"
    row2 = "| 2 | `#17` | `0123456789abcdef0123456789abcdef01234567` |"
    assert row1 in brief and row2 in brief
    assert brief.index(row1) < brief.index(row2)

    for phrase in REQUIRED_GUARDRAILS:
        assert phrase in brief, f"missing guardrail phrase in rendered brief: {phrase!r}"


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
            "#101=deadbeef",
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
    assert "| 1 | `#101` | `deadbeef` |" in written


def test_cli_writes_to_stdout_5506(capsys: pytest.CaptureFixture[str]) -> None:
    rc = GEN.main(
        [
            "--repo",
            "acme/widget",
            "--gate-command",
            "mise run cloud-gate",
            "--pr",
            "7=1234567",
        ]
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "| 1 | `#7` | `1234567` |" in captured.out


@pytest.mark.parametrize(
    "argv",
    [
        ["--repo", "not-a-repo", "--gate-command", "true", "--pr", "1=deadbeef"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", "1"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", "0=deadbeef"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", "abc=deadbeef"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", "1=short"],
        ["--repo", "acme/widget", "--gate-command", "true", "--pr", "1=nothex!!"],
        [
            "--repo",
            "acme/widget",
            "--gate-command",
            "true",
            "--pr",
            "5=deadbeef",
            "--pr",
            "5=cafebabe",
        ],
        ["--repo", "acme/widget", "--gate-command", "line1\nline2", "--pr", "1=deadbeef"],
    ],
)
def test_cli_rejects_invalid_inputs_5506(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert GEN.main(argv) == 2
    assert "error:" in capsys.readouterr().err
