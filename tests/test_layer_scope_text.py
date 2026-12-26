"""R2 of #2143 (#2175): a change that can't reach the product runs no product suite. Its reaching the lead (R2, the
instructions pass) is tests/test_loop_rule_registry.py's (r2-scope-by-layer, instructions-are-code); this keeps the old wording out."""

from __future__ import annotations

import re
from pathlib import Path

LOOP = Path(__file__).resolve().parents[1] / "loop/skills/engineering-loop"


def flat(name: str) -> str:
    """A file with line breaks and indentation folded to single spaces."""
    return re.sub(r"\s+", " ", (LOOP / name).read_text())


def test_instructions_pass_runs_the_layers_checks_not_the_product_suite() -> None:
    text = flat("lead.md")
    assert "the full verifier pass (tests, proof and repros)" not in text
