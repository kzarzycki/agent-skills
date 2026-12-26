from __future__ import annotations

import re
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff"
PM = SKILL / "roles" / "pm.md"


def limits() -> list[str]:
    text = PM.read_text()
    section = text.split("## Hard limits", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^- (.+?)(?=\n- |\Z)", section, flags=re.DOTALL | re.MULTILINE)


def test_every_limit_has_its_reason():
    found = limits()
    assert found
    for item in found:
        assert "because" in item, item


def test_the_file_holds_no_project_values():
    text = PM.read_text()
    assert not re.search(r"https?://|\.registry\b|boards/|projects/\w", text)
    assert not re.search(r"\b\d+\s*(GB|leads)\b", text)


def test_skill_names_the_role_file_with_when_to_read():
    skill = (SKILL / "SKILL.md").read_text()
    assert "roles/pm.md" in skill
    assert re.search(r"roles/pm\.md`? when", skill)


def test_one_card_per_pr():
    text = PM.read_text()
    body = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL)
    bullet = " ".join(body.split("- **Owner questions**", 1)[1].split("\n- ", 1)[0].split())
    for phrase in (
        "One card per PR",
        "a live lead posts its own spec and merge-go cards",
        "never post a second one",
        "only when you own the merge or decision step",
        "or it cannot post",
    ):
        assert phrase in bullet, phrase
    assert len(body.splitlines()) <= 61
