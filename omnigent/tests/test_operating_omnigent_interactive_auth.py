"""operating-omnigent hands `sudo`/2FA prompts to a session terminal, not to copy-paste (#5060)."""

from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "operating-omnigent" / "SKILL.md"


def test_interactive_auth_handoff() -> None:
    text = " ".join(SKILL.read_text().split())
    for rule in (
        "Don't hand the owner a command to copy-paste",
        'sys_terminal_launch(terminal="bash", session="<name>", cwd=...)',
        "sys_terminal_send",
        "sys_terminal_read",
        "**Terminals → `<name>`**",
        "type only the secret or code",
        "You never type passwords or 2FA codes; production perimeters never relax.",
    ):
        assert rule in text


def test_interactive_auth_skill_did_not_grow() -> None:
    # 138: the file's length before this rule was added
    assert len(SKILL.read_text().splitlines()) <= 138
