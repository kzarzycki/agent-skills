"""Every "<file>, <Section>" or "<file> § <Section>" citation of engineering-loop's files names a real section.

It reads the repo's tracked text: code, docs/agents, the CI workflows. A bare "SKILL.md" outside loop/ means the
citing skill's own SKILL.md where that holds the section, else engineering-loop's; "engineering-loop, <Section>"
means engineering-loop's SKILL.md.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL = REPOSITORY / "loop/skills/engineering-loop"
FILES = {path.relative_to(SKILL).as_posix(): path for path in SKILL.rglob("*.md")}
# A section is a heading, or the bold phrase that opens a paragraph or list item.
ANCHOR = re.compile(r"^(?:#{1,6} +(.+)| *(?:(?:-|\d+\.) +)?\*\*(.+?)\*\*)", re.MULTILINE)
CITATION = re.compile(
    r"(?<![\w./-])((?:references/)?[\w-]+\.md|engineering-loop(?=,))`?(?:,| §)(?:\s|#(?=\s))*[*_]?(?=[A-Z])"
)


def plain(text: str) -> str:
    return " ".join(re.sub(r"(?m)^\s*#+(?=\s)|[*`_]", "", text).split()).lower()


def anchors(path: Path) -> list[str]:
    return [plain(a or b).rstrip(".:") for a, b in ANCHOR.findall(path.read_text())]


def sources() -> list[Path]:
    names = subprocess.check_output(["git", "ls-files"], cwd=REPOSITORY, text=True)
    return [
        REPOSITORY / name
        for name in names.splitlines()
        if (
            name.endswith((".md", ".py", ".sh"))
            and not name.startswith(".")
            or name.startswith(".github/workflows/")
        )
        and "changelog" not in name.lower()
        and "/tests/" not in f"/{name}"
        and not (REPOSITORY / name).is_symlink()
    ]


def holds(found: list[str], cited: str, short: str) -> bool:
    """Whether `cited` names one of the anchors `found`: the whole anchor, or its opening words up to the
    citation's punctuation (`short`)."""
    return any(cited.startswith(a) or a.startswith(short) for a in found)


def longest(found: list[str], cited: str) -> int:
    """The length of the longest anchor in `found` that `cited` starts with; 0 for none."""
    return max((len(a) for a in found if cited.startswith(a)), default=0)


def own_skill(name: str) -> list[str]:
    """The anchors of the SKILL.md of the skill that `name` sits in, when it sits in one."""
    parts = name.split("/")
    if len(parts) > 3 and parts[1] == "skills":
        own = REPOSITORY.joinpath(*parts[:3], "SKILL.md")
        if own.is_file() and own.parent != SKILL:
            return anchors(own)
    return []


def broken() -> list[str]:
    known = {name: anchors(path) for name, path in FILES.items()}
    found = []
    for source in sources():
        name = source.relative_to(REPOSITORY).as_posix()
        text = source.read_text(errors="ignore")
        for match in CITATION.finditer(text):
            target = "SKILL.md" if match[1] == "engineering-loop" else match[1]
            if target not in known or (
                target == "coding-standards.md" and not name.startswith("loop/")
            ):
                continue
            before = text[max(0, match.start() - 80) : match.start()]
            cited = plain(text[match.end() : match.end() + 160])
            if before.rstrip().endswith(("omnigent-agents'", "orchestrating-agents'")):
                continue
            # Its opening words up to the citation's punctuation (R6, Owner steps park).
            short = re.split(r"[,;:.()]", cited)[0]
            elsewhere = [a for other, found in known.items() if other != target for a in found]
            # Another skill's bare SKILL.md is its own where it holds the section.
            if (
                target == "SKILL.md"
                and match[1] == "SKILL.md"
                and not (name.startswith("loop/") or "engineering-loop" in before)
                and holds(own_skill(name), cited, short)
            ):
                continue
            # A section that moved out of the cited file, whose name starts with one that stayed ("Verifier in the
            # worker's VM" against "Verifier"), is the moved one.
            if not holds(known[target], cited, short) or longest(elsewhere, cited) > longest(
                known[target], cited
            ):
                line = text.count("\n", 0, match.start()) + 1
                found.append(f"{name}:{line}: {target}, {cited[:60]}")
    return found


def test_every_section_citation_resolves() -> None:
    assert broken() == []
