"""#1069: what the driver does with a role comes from the role file's frontmatter, not from a list of its own."""

from pathlib import Path

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent
LEAN = "Bash,Read,Edit,Write,Agent,Skill,ToolSearch,WebFetch,WebSearch"


@pytest.mark.parametrize(
    ("role", "fields"),
    [
        ("lead", {"role": "lead", "phase": "lead", "tools": LEAN, "leads": "true"}),
        (
            "worker",
            {
                "role": "worker",
                "phase": "build",
                "tools": LEAN,
                "lean": "true",
                "one-per-pr": "true",
            },
        ),
        (
            "verifier",
            {
                "role": "verifier",
                "phase": "verify",
                "tools": LEAN,
                "lean": "true",
                "one-per-pr": "true",
                "reviews": "true",
            },
        ),
        ("land", {"role": "land", "label-only": "true"}),
        ("cos", {"role": "cos", "label-only": "true", "manager": "true"}),
        ("pm", {"role": "pm", "manager": "true", "tools": LEAN}),
    ],
)
def test_the_loops_role_files_declare_what_the_driver_hardcoded(role: str, fields: dict) -> None:
    path = omnigent_agent.resolve_role(role)
    assert Path(path).name == f"{role}.md"
    assert omnigent_agent.role_fields(path) == fields


def test_the_cache_folder_is_still_the_reviewing_roles_skill() -> None:
    assert omnigent_agent.LOOP == Path(omnigent_agent.resolve_role("verifier")).parent.name


def test_a_role_file_the_driver_has_never_heard_of_gets_its_own_restrictions(
    tmp_path: Path,
) -> None:
    role = tmp_path / "auditor.md"
    role.write_text("---\nrole: auditor\ntools: Read\nreviews: true\n---\nAudit it.\n")
    assert omnigent_agent.role_fields(str(role))["tools"] == "Read"
    assert omnigent_agent.reviews(str(role))
    inlined = omnigent_agent.role_line(str(role), inline=True)
    assert "Audit it." in inlined and "role: auditor" not in inlined


def test_a_copy_with_no_frontmatter_takes_the_installed_roles(tmp_path: Path) -> None:
    copy = tmp_path / "verifier.md"
    copy.write_text("# Verifier\n")
    assert omnigent_agent.reviews(str(copy))
    other = tmp_path / "notes.md"
    other.write_text("# Notes\n")
    assert omnigent_agent.role_fields(str(other)) == {}


def test_a_label_only_role_adds_nothing_to_the_brief() -> None:
    assert omnigent_agent.role_line(omnigent_agent.resolve_role("land"), inline=True) == ""


def test_an_unknown_bare_role_is_left_for_the_file_check() -> None:
    assert omnigent_agent.resolve_role("nosuchrole") == "nosuchrole"


def test_a_key_set_to_false_is_off(tmp_path: Path) -> None:
    role = tmp_path / "auditor.md"
    role.write_text("---\nrole: auditor\nreviews: false\nlabel-only: False\n---\nAudit it.\n")
    assert not omnigent_agent.reviews(str(role))
    assert "Audit it." in omnigent_agent.role_line(str(role), inline=True)


def install(root: Path, *files: str) -> None:
    for name in files:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("{}")


def roots_from(script: Path, monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    install(script.parent, script.name)
    monkeypatch.setattr(omnigent_agent, "__file__", str(script))
    return omnigent_agent.skill_roots()


def test_a_checkout_never_reads_the_repositories_beside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "work" / "pack"
    install(repo, ".claude-plugin/marketplace.json", "omnigent/.claude-plugin/plugin.json")
    install(repo, "loop/skills/x/SKILL.md")
    install(tmp_path / "work", "other/plugin/skills/y/SKILL.md")
    roots = roots_from(repo / "omnigent/skills/omnigent-agents/scripts/a.py", monkeypatch)
    assert repo / "loop/skills" in roots
    assert tmp_path / "work/other/plugin/skills" not in roots


def test_a_cache_entry_reads_the_live_plugins_of_its_marketplace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    market = tmp_path / "market"
    install(market, "omnigent/1/.claude-plugin/plugin.json", "loop/1/skills/x/SKILL.md")
    install(market, "loop/0/skills/x/SKILL.md", "loop/0/.orphaned_at")
    roots = roots_from(market / "omnigent/1/skills/omnigent-agents/scripts/a.py", monkeypatch)
    assert market / "loop/1/skills" in roots and market / "loop/0/skills" not in roots
    assert omnigent_agent.modified(market / "gone") == 0.0
