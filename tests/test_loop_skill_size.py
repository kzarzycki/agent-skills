"""engineering-loop's files stay near their size, since every role loads them whole."""

from __future__ import annotations

from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1] / "loop/skills/engineering-loop"
# Bytes, about 10% above the size at the split into references/. Move detail there, or raise a
# ceiling in the change that needs it.
CEILINGS = {"SKILL.md": 60_500, "lead.md": 65_500, "worker.md": 16_500, "verifier.md": 33_500}


@pytest.mark.parametrize("name", CEILINGS)
def test_a_role_file_stays_within_its_ceiling(name: str) -> None:
    assert len((SKILL / name).read_bytes()) <= CEILINGS[name]
