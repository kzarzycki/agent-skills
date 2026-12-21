"""The line that turns the loop on: this repo's AGENTS.md carries the one SKILL.md quotes (#3746)."""

from __future__ import annotations

import re
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "loop/skills/engineering-loop/SKILL.md"
AGENTS = REPOSITORY / "AGENTS.md"

# APM's generated header: the title, its HTML comments and the `## Files matching` heading.
HEADER = re.compile(r"# AGENTS\.md|<!--.*-->|## Files matching .*")


def skill_line(text: str) -> str:
    """The blockquoted line SKILL.md gives as what a project puts at the top of its AGENTS.md."""
    opening = text.split("\n| Step |", 1)[0]
    quoted = [line for line in opening.splitlines() if line.startswith("> ")]
    assert len(quoted) == 1, f"SKILL.md's opening should quote one line, found {quoted}"
    return quoted[0]


def first_after_header(text: str) -> str:
    """The first non-blank line of the compiled AGENTS.md after APM's header."""
    for line in text.splitlines():
        if line.strip() and not HEADER.fullmatch(line.strip()):
            return line
    raise AssertionError("AGENTS.md has nothing after APM's header")


def test_skill_quotes_the_loop_line() -> None:
    line = skill_line(SKILL.read_text())
    assert "`engineering-loop`" in line
    assert "`CLAUDE.local.md`" in line and "`AGENTS.local.md`" in line
    assert "`workflow.enabled: false`" in line and "`.agents/loop.local.yml`" in line
    assert "Engineering loop: off" not in line  # a prose line is read by nothing (#4595)


def test_agents_md_starts_with_the_line_skill_md_quotes() -> None:
    line = skill_line(SKILL.read_text())
    agents = AGENTS.read_text()
    assert first_after_header(agents) == line
    assert agents.count(line.removeprefix("> ")) == 1
