"""`loop.py spec-challenge <issue>` (#5218): which skill challenges a spec before its approval is asked for, from
`.agents/loop.yml`'s `workflow.stage_skills.spec_challenge`, and that a spec is challenged at most once."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, approved
from loop_claims import claims  # noqa: F401  (a fixture)
from test_approvals import note
from test_loop import loop

ROOT = Path(__file__).resolve().parents[2]
stage_skills = loop.stage_skills  # the real reader, before the claims fixture stubs it
DUE = ("kind:enhancement", "size:M")


def config_module() -> Any:
    script = ROOT / "agents/skills/orchestrating-agents/scripts/loop_config.py"
    spec = importlib.util.spec_from_file_location("loop_config_spec_challenge", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their module up by name
    spec.loader.exec_module(module)
    return module


CONFIGURED = [
    (None, "spec-challenger"),
    ("spec_challenge:", "spec-challenger"),  # a blank key names nothing
    ("spec_challenge: my-red-team", "my-red-team"),
    ("spec_challenge: .agents/skills/red-team/SKILL.md", ".agents/skills/red-team/SKILL.md"),
    ("spec_challenge: none", None),
    ("spec_challenge: None", None),
    ("plan: writing-plans", "spec-challenger"),
]


@pytest.mark.parametrize("without_config", [False, True])
@pytest.mark.parametrize(("line", "expected"), CONFIGURED)
def test_spec_challenge_resolves_the_default_a_custom_skill_and_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    line: str | None,
    expected: str | None,
    without_config: bool,
) -> None:
    repo, home = tmp_path / "repo", tmp_path / "home"
    (repo / ".agents").mkdir(parents=True)
    home.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    if line is not None:
        (repo / ".agents/loop.yml").write_text(f"workflow:\n  stage_skills:\n    {line}\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(repo)
    if without_config:  # a team without the omnigent-agents skill
        monkeypatch.setattr(loop, "found", lambda _skill: None)
    assert loop.spec_challenger(stage_skills()) == expected


def test_the_loop_config_takes_spec_challenge_as_one_skill_and_refuses_a_list() -> None:
    loop_config = config_module()
    data = {"workflow": {"stage_skills": {"spec_challenge": "none"}}}
    assert loop_config.validate(data, ".agents/loop.yml", "repo") == data
    with pytest.raises(loop_config.ConfigError, match=r"workflow\.stage_skills\.spec_challenge"):
        loop_config.validate(
            {"workflow": {"stage_skills": {"spec_challenge": ["a", "b"]}}},
            ".agents/loop.yml",
            "repo",
        )


@pytest.fixture
def challenged(
    claims: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Any:
    """Run `spec-challenge 1` on an issue with these labels and comments; what it prints."""

    def run(*labels: str, skills: dict[str, Any] | None = None, comments: tuple = ()) -> str:
        issue = approved(1, *labels)
        issue["comments"]["nodes"] += [note(body) for body in comments]
        monkeypatch.setattr(approvals, "issue_node", lambda _n: issue)
        monkeypatch.setattr(loop, "stage_skills", lambda: skills or {})
        assert loop.main(["spec-challenge", "1"]) == 0
        return capsys.readouterr().out.strip()

    return run


@pytest.mark.parametrize("size", ["size:M", "size:L", "size:XL"])
def test_a_larger_enhancement_is_due_its_configured_challenger(challenged: Any, size: str) -> None:
    assert challenged("kind:enhancement", size) == "spec-challenger"
    named = challenged("kind:enhancement", size, skills={"spec_challenge": "my-red-team"})
    assert named == "my-red-team"


@pytest.mark.parametrize(
    "labels",
    [
        ("kind:bug", "size:L"),
        ("kind:enhancement", "size:S"),
        ("kind:enhancement", "size:XS"),
        ("kind:enhancement",),
        ("kind:chore", "size:M"),
    ],
)
def test_a_bug_and_a_small_change_are_never_challenged(challenged: Any, labels: tuple) -> None:
    assert challenged(*labels) == "none (#1 is no `kind:enhancement` of size M or up)"


def test_none_turns_the_challenge_off(challenged: Any) -> None:
    said = challenged(*DUE, skills={"spec_challenge": "none"})
    assert said == "none (`workflow.stage_skills.spec_challenge` is `none`)"


def test_a_spec_is_challenged_once_whatever_its_later_edits(challenged: Any) -> None:
    said = challenged(*DUE, comments=("> 🤖 AI\n## Spec challenge\nChallenger: x\n\n- **YAGNI**",))
    assert said == "none (#1 has its `## Spec challenge` comment: one pass only)"
    assert challenged(*DUE, comments=("## Spec challenge notes\n\nan aside",)) == "spec-challenger"


def test_the_shipped_challenger_is_one_read_only_pass_and_the_loop_asks_no_policy_key() -> None:
    skill = " ".join((ROOT / "engineering/skills/spec-challenger/SKILL.md").read_text().split())
    for held in ("Read-only", "One pass", "search the web", "3 to 5 bullets"):
        assert held in skill
    loop_folder = ROOT / "loop/skills/engineering-loop"
    reference = " ".join((loop_folder / "references/spec-challenge.md").read_text().split())
    assert "`agents.verifier`" in reference and "never a cheaper or older model" in reference
    assert "references/spec-challenge.md" in (loop_folder / "lead.md").read_text()
    # merge policy names no challenge: neither the gatekeeper nor this repo's own policy file
    for path in ("gatekeeper/skills/gatekeeper/scripts/gatekeeper.py", ".gatekeeper.yml"):
        text = (ROOT / path).read_text()
        assert "spec_challenge" not in text and "spec-challenge" not in text
