"""engineering-loop's files stay near their size, since every role loads them whole."""

from __future__ import annotations

from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "loop/skills/engineering-loop"
# Bytes, about 10% above the size after the compression pass. Move detail there, or raise a
# ceiling in the change that needs it.
CEILINGS = {"SKILL.md": 28_700, "lead.md": 42_800, "worker.md": 8_250, "verifier.md": 23_900}


@pytest.mark.parametrize("name", CEILINGS)
def test_a_role_file_stays_within_its_ceiling(name: str) -> None:
    assert len((SKILL / name).read_bytes()) <= CEILINGS[name]
