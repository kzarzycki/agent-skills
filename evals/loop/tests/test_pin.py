"""eval_loop.pin_text: the arm's pin keeps the project's apm.yml as written but for the pack's entries."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from eval_loop import pin_text

PROJECT = """name: p
dependencies:
  apm:
  - git: other/thing
    ref: v1
  - git: kzarzycki/agent-skills/engineering
    ref: ^0.28.0
  - git: kzarzycki/agent-skills/engineering-hooks
    ref: ^0.1.1
  mcp: []
"""


def test_every_package_is_pinned_where_the_pack_entry_was():
    got = pin_text(PROJECT, "kzarzycki/agent-skills", ["engineering", "loop"], "engineering-v9.9.9")
    assert got == (
        "name: p\ndependencies:\n  apm:\n  - git: other/thing\n    ref: v1\n"
        "  - git: kzarzycki/agent-skills/engineering\n    ref: engineering-v9.9.9\n"
        "  - git: kzarzycki/agent-skills/loop\n    ref: engineering-v9.9.9\n"
        "  mcp: []\n"
    )


def test_a_manifest_without_the_pack_has_no_anchor():
    assert pin_text("name: p\n", "kzarzycki/agent-skills", ["engineering"], "x") is None
