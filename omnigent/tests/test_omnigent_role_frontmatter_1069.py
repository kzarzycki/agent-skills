"""#1069: what the driver does with a role comes from the role file's frontmatter, not from a list of its own."""

from pathlib import Path

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent
LEAN = "Bash,Read,Edit,Write,Agent,Skill,ToolSearch,WebFetch,WebSearch"


@pytest.mark.parametrize(
    ("role", "fields"),
    [
        ("lead", {"role": "lead", "phase": "lead"}),
        ("worker", {"role": "worker", "phase": "build", "tools": LEAN, "one-per-pr": "true"}),
        (
            "verifier",
            {
                "role": "verifier",
                "phase": "verify",
                "tools": LEAN,
                "one-per-pr": "true",
                "reviews": "true",
            },
        ),
        ("land", {"role": "land", "label-only": "true"}),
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
