"""Every "<file>, <Section>" or "<file> § <Section>" citation of engineering-loop's files names a real section."""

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
    r"(?<![\w./-])((?:references/)?[\w-]+\.md)`?(?:,| §)(?:\s|#(?=\s))*[*_]?(?=[A-Z])"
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
        if name.endswith((".md", ".py", ".sh"))
        and not name.startswith(".")
        and "changelog" not in name.lower()
        and "/tests/" not in f"/{name}"
        and not (REPOSITORY / name).is_symlink()
    ]


def broken() -> list[str]:
    known = {name: anchors(path) for name, path in FILES.items()}
    found = []
    for source in sources():
        name = source.relative_to(REPOSITORY).as_posix()
        text = source.read_text(errors="ignore")
        for match in CITATION.finditer(text):
            target = match[1]
            if target not in known or (
                target == "coding-standards.md" and not name.startswith("loop/")
            ):
                continue
            # Other skills have their own SKILL.md: outside loop/ it counts only when named.
            before = text[max(0, match.start() - 80) : match.start()]
            if target == "SKILL.md" and not (
                name.startswith("loop/") or "engineering-loop" in before
            ):
                continue
            cited = plain(text[match.end() : match.end() + 160])
            if before.rstrip().endswith(("omnigent-agents'", "orchestrating-agents'")):
                continue
            # The whole anchor, or its opening words up to the citation's punctuation (R6, Owner steps park).
            short = re.split(r"[,;:.()]", cited)[0]
            if not any(cited.startswith(a) or a.startswith(short) for a in known[target]):
                line = text.count("\n", 0, match.start()) + 1
                found.append(f"{name}:{line}: {target}, {cited[:60]}")
    return found


def test_every_section_citation_resolves() -> None:
    assert broken() == []
