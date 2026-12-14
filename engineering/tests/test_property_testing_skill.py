"""Contract checks for the Layer 1 property-testing skill and to-spec invariant prompt (#4226)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PBT_SKILL = ROOT / "engineering" / "skills" / "property-testing" / "SKILL.md"
TO_SPEC_OVERLAY = ROOT / "engineering" / "overlays" / "skills" / "to-spec" / "SKILL.md"
TO_SPEC_GENERATED = ROOT / "engineering" / "skills" / "to-spec" / "SKILL.md"


def test_to_spec_testing_decisions_prompts_for_invariants() -> None:
    """Both the to-spec overlay and regenerated skill prompt Leads for plain-English invariants."""
    for path in (TO_SPEC_OVERLAY, TO_SPEC_GENERATED):
        text = path.read_text(encoding="utf-8")
        section = text.split("## Testing Decisions", 1)[1].split("\n## ", 1)[0]
        assert "invariant" in section.lower(), f"{path} lacks invariant prompt in Testing Decisions"
        assert "example" in section.lower(), (
            f"{path} lacks example-test fallback in Testing Decisions"
        )


def test_property_testing_skill_is_thin_and_routes_three_stacks() -> None:
    """property-testing/SKILL.md stays concise and links all three stack references."""
    text = PBT_SKILL.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert 25 <= len(lines) <= 55, f"expected ~35-50 lines, got {len(lines)}"
    for ref in ("references/python.md", "references/typescript.md", "references/swift.md"):
        assert re.search(re.escape(ref), text), f"SKILL.md missing link to {ref}"
