"""The rule "a check runs only if it can fail because of the change" is stated once, in engineering-loop's
SKILL.md, and no role file restates R1-R7 (#2174). That the rule, its exceptions and each R reach their readers is
tests/test_loop_rule_registry.py's (ids no-whole-suite, check-rule-exceptions, r1-once-per-tree to r7-after-merge-untested); this file
keeps the guards that forbid old or restated text."""

from __future__ import annotations

import re
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "loop" / "skills" / "engineering-loop"
HEADING = "A check runs only if it can fail because of the change"
RULES = (
    "R1. Once per tree.",
    "R2. Scope by what the change touches.",
    "R3. Affected tests only, selected by what a test executes.",
    "R4. A fix round runs only what the round's diff reaches.",
    "R5. A red run reruns once, and only after it is read.",
    "R6. The merge queue runs only the cross-change check.",
    "R7. After the merge, only a tree nobody tested runs.",
)


def text(name: str) -> str:
    return (SKILL / name).read_text()


def test_rule_precedes_and_replaces_the_merge_model_opening():
    skill = text("SKILL.md")
    assert "**Merge model.**" not in skill
    assert "**Merge model.**" in text("references/check-rules.md")
    for name in (
        "SKILL.md",
        *(f"references/{p.name}" for p in (SKILL / "references").glob("*.md")),
    ):
        assert "A PR's tests run once per tree, by the role that needs them" not in text(name), name


def test_role_files_restate_no_rule():
    for name in ("worker.md", "verifier.md", "lead.md"):
        body = text(name)
        for rule in RULES:
            assert rule not in body, (name, rule)
        assert not re.search(r"R[1-7]\. ", body), name


def test_rule_names_no_language_or_runner():
    skill = text("SKILL.md")
    start = skill.index(f"## {HEADING}")
    section = skill[start : skill.index("\n## ", start + 1)]
    found = re.findall(
        r"\b(?:pytest|python|npm|cargo|gradle|maven|jest|go test|mise)\b", section, re.IGNORECASE
    )
    assert not found, found
