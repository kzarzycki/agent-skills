"""The standalone `verify` skill: human-invoked, self-contained, and the verifier brief delegates to it (#4759)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from test_loop_brief_2407 import brief
from test_loop_brief_2870 import clone  # noqa: F401  (a fixture)

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "loop/skills/verify"
VERIFIER = ROOT / "loop/skills/engineering-loop/verifier.md"


def frontmatter() -> dict:
    return yaml.safe_load((SKILL / "SKILL.md").read_text().split("---")[1])


def test_the_skill_is_human_invoked_only() -> None:
    meta = frontmatter()
    assert meta["name"] == "verify"
    assert meta["disable-model-invocation"] is True


def test_the_skill_holds_the_protocol_a_verdict_needs() -> None:
    text = (SKILL / "SKILL.md").read_text()
    for part in ("Criteria first", "Mutate", "SATISFIED: yes|no", "VERDICT:", "approvals.py"):
        assert part in text


def test_the_skill_names_no_private_term() -> None:
    text = (SKILL / "SKILL.md").read_text().lower()
    assert "tailnet" not in text and "/home/" not in text


def test_the_loop_role_file_defers_to_the_skill() -> None:
    assert "`verify` skill" in VERIFIER.read_text()


def test_the_brief_delegates_to_the_skill_without_the_protocol(
    clone: tuple[Path, str, str],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out = brief(monkeypatch, capsys, clone)
    assert "- Protocol: the `verify` skill" in out
    assert "Criteria first" not in out
