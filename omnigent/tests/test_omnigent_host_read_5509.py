"""Tests for the generalized multi-host read helpers in omnigent-agents (#5509)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = REPO_ROOT / "omnigent" / "skills" / "omnigent-agents"
HELPER_PATH = SKILL_DIR / "scripts" / "host_read.mjs"
NODE_TEST_PATH = Path(__file__).resolve().parent / "test_host_read.mjs"


@pytest.mark.needs_tool("node")
def test_host_read_node_unit_suite() -> None:
    """Run the Node test suite for host_read.mjs."""
    assert HELPER_PATH.is_file(), f"missing helper module: {HELPER_PATH}"
    assert NODE_TEST_PATH.is_file(), f"missing node test suite: {NODE_TEST_PATH}"
    proc = subprocess.run(
        ["node", "--test", str(NODE_TEST_PATH)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"node --test failed:\n{proc.stdout}\n{proc.stderr}"


def test_skill_documents_zero_ssh_remote_reading() -> None:
    """SKILL.md references scripts/host_read.mjs and documents zero-SSH remote reading."""
    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert "scripts/host_read.mjs" in skill_md
    assert "sys_host_read_file" in skill_md
    assert "sys_host_list" in skill_md
    assert "sys_host_inspect_workspace" in skill_md
