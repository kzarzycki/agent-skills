"""The `ux` verifier angle example of references/verifier-angles.md (#5249): `angles-due` runs it on a UI or CLI change
and not on a backend one, from the documented triggers themselves, so the example can't drift from what it claims."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from test_loop import offline  # noqa: F401
from test_loop_verifier_angles_5217 import Repo, repo  # noqa: F401

REFERENCE = Path(__file__).parents[1] / "skills/engineering-loop/references/verifier-angles.md"


def example() -> str:
    section = REFERENCE.read_text().split("### Example: a UX angle", 1)[1]
    found = re.search(r"```yaml\n(.*?)```", section, re.DOTALL)
    assert found
    return found[1]


@pytest.mark.parametrize(
    ("files", "state"),
    [
        ({"web/components/Save.tsx": "x\n"}, "triggered"),
        ({"tool/cli/run.py": "x\n"}, "triggered"),
        ({"scripts/sync.py": "p.add_argument('--force')\n"}, "triggered"),
        ({"server/db/query.py": "rows = fetch()\n"}, "not-triggered"),
    ],
)
def test_the_documented_ux_angle_runs_on_ui_and_cli_changes_alone(
    repo: Repo,  # noqa: F811
    files: dict[str, str | None],
    state: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    found = repo.base(example()).pr(files).due(capsys)["ux"]
    assert found["state"] == state
    if state == "triggered":
        assert found["skill"] == "the `ux-review` skill"


SKILLS = Path(__file__).parents[2] / "engineering/skills"


@pytest.mark.parametrize(
    ("skill", "stage"),
    [
        ("spec-challenger", "estimate the practical waiting-time"),
        ("ux-review", "**Check measured numbers**"),
    ],
)
def test_both_ux_skills_cover_waiting_time_with_the_three_steps(skill: str, stage: str) -> None:
    text = (SKILLS / skill / "SKILL.md").read_text()
    assert "human-response windows" in text.lower() and "developers or operators" in text
    text = text[text.lower().index("waiting time and human-response windows") :]
    steps = [
        text.find(part)
        for part in (
            "faster",
            stage,
            "accept" if skill == "spec-challenger" else "As a last resort",
        )
    ]
    assert -1 not in steps and steps == sorted(steps)
