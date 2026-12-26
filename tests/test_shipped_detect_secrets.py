"""Shipped package files pass detect-secrets-hook in CI with no baseline or exemption (#5424)."""

from __future__ import annotations

import tomllib
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
TASKS = tomllib.loads((REPOSITORY / "mise.toml").read_text(encoding="utf-8"))["tasks"]


def test_lint_detect_secrets_runs_without_baseline() -> None:
    task = TASKS["lint:detect-secrets"]
    assert "detect-secrets-hook" in task["run"]
    assert "--baseline" not in task["run"]
    assert task["tools"] == {"pipx:detect-secrets": "1.5.0"}


def test_lint_changed_checks_shipped_files_even_without_python_changes() -> None:
    run = TASKS["lint-changed"]["run"]
    guard = "mise run lint:detect-secrets --"
    no_python_exit = "lint-changed: no Python file changed"
    assert guard in run
    assert run.index(guard) < run.index(no_python_exit)
    for pattern in ("'*/skills/*'", "'*/agents/*'", "'*/commands/*'"):
        assert pattern in run


def test_check_fast_checks_shipped_files_with_detect_secrets() -> None:
    run = TASKS["check-fast"]["run"]
    assert "mise run lint:detect-secrets --" in run
    for pattern in ("'*/skills/*'", "'*/agents/*'", "'*/commands/*'"):
        assert pattern in run
    assert "GATE_BASE:-origin/main" in run


def test_select_affected_doc_uses_placeholder_commit_sha() -> None:
    text = (REPOSITORY / "gatekeeper/skills/gatekeeper/references/select-affected.md").read_text(
        encoding="utf-8"
    )
    assert '"commit": "<commit sha>"' in text
    assert '"commit": "4f2c9e1a7b0d"' not in text  # pragma: allowlist secret
