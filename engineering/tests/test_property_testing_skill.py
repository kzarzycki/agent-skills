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


def test_python_reference_snippet_compiles_and_propagates_seed() -> None:
    """The Python reference conftest snippet is valid Python and propagates seeds to xdist workers."""
    text = (PBT_SKILL.parent / "references" / "python.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", text, re.DOTALL)
    assert blocks, "python.md has no python code block"
    compile(blocks[0], "references/python.md", "exec")
    assert "@pytest.hookimpl(optionalhook=True)" in blocks[0]
    assert "pytest_configure_node" in blocks[0]
    assert "pytest_terminal_summary" in blocks[0]


def test_typescript_and_swift_references_fail_closed_and_keep_valid_literals() -> None:
    """TS and Swift references fail closed on unknown PBT_PROFILE and avoid invalid Issue.record concatenation."""
    ts_text = (PBT_SKILL.parent / "references" / "typescript.md").read_text(encoding="utf-8")
    assert "Unknown PBT_PROFILE" in ts_text
    assert "--exclude '**/*.nightly.test.ts'" in ts_text
    assert "test.exclude" not in ts_text
    swift_text = (PBT_SKILL.parent / "references" / "swift.md").read_text(encoding="utf-8")
    assert "preconditionFailure" in swift_text
    assert 'Issue.record("Property failed' in swift_text
    assert '+ "Replay:' not in swift_text
