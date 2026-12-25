"""#1070 acceptance: `run --role <name> --harness <claude|codex>` starts a session from the role file, the brief
carrying only the task, and a verifier's author-family check compares harnesses."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

TASK = "review the parser\n- Budget: 40 tool calls\n"


@pytest.fixture
def og(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeOmnigent:
    fake = FakeOmnigent()
    fake.harnesses = {"codex": "codex-native", "claude": "claude-native"}
    fake.made = []  # type: ignore[attr-defined]
    create = fake.create

    def track(agent: str, *a: object, **k: object) -> str:
        fake.made.append(agent)  # type: ignore[attr-defined]
        return create(agent, *a, **k)

    fake.create = track  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: fake)
    monkeypatch.delenv("COS_VALUES", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text(TASK)
    return fake


def start(role: str, harness: str, *extra: str) -> int:
    report = Path.cwd() / "r.md"
    argv = ["start", "auto", "child", "b.md", str(report), "--role", role, "--harness", harness]
    return omnigent_agent.main([*argv, *extra])


def test_codex_verifies_claude_written_code(og) -> None:
    assert start("verifier", "codex", "--author", "claude") == 0
    assert og.made == ["codex"]


@pytest.mark.parametrize("family", ["claude", "codex"])
def test_the_authors_own_harness_is_refused(og, capsys, family: str) -> None:
    assert start("verifier", family, "--author", family) == 1
    assert f"--harness {family} would verify {family}-written code" in capsys.readouterr().err
    assert og.made == []
    assert start("verifier", family, "--author", family, "--same-family") == 0
    assert og.made == [family]


@pytest.mark.parametrize("harness", ["claude", "codex"])
@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_the_brief_names_the_role_file_and_carries_none_of_its_text(
    og, role: str, harness: str
) -> None:
    assert start(role, harness) == 0
    path = Path(omnigent_agent.resolve_role(role))
    body = omnigent_agent.FRONTMATTER.sub("", path.read_text(), count=1)
    sent = omnigent_agent.brief_of(Path.cwd() / "r.md").read_text()
    assert f"Your role file is {path}; read it first." in sent
    assert "review the parser" in sent
    assert "<role-file>" not in sent
    assert not [line for line in body.splitlines() if len(line) > 40 and line in sent]


def test_a_codex_session_gets_no_claude_only_setting(og, monkeypatch) -> None:
    """The role's `tools` and Claude's permission mode stop a Codex session from starting."""
    monkeypatch.setenv("OMNIGENT_PERMISSION_MODE", "bypassPermissions")
    assert start("worker", "codex") == 0
    assert og.made == ["codex"]
    assert og.modes.get("s0") != "bypassPermissions"
