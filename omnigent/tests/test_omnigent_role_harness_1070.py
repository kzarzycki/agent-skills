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
def test_the_authors_own_harness_verifies_and_the_start_says_so(og, capsys, family: str) -> None:
    """A fresh session is what makes a verifier independent (#2299): no flag is asked for one of the same family."""
    assert start("verifier", family, "--author", f"{family}/some-model/high") == 0
    assert "same family as the author" in capsys.readouterr().err
    assert og.made == [family]


def test_the_authors_own_harness_is_refused_where_another_family_is_required(
    og, capsys, monkeypatch
) -> None:
    policy = {"verifier": {"cross_family": "required"}}
    monkeypatch.setattr(
        omnigent_agent.CHOICE.LOOP_CONFIG, "load_gatekeeper", lambda _workspace: (policy, "")
    )
    assert start("verifier", "claude", "--author", "claude") == 1
    assert "`cross_family: required`" in capsys.readouterr().err
    assert og.made == []
    assert start("verifier", "claude", "--author", "someone") == 1  # a family nobody can compare
    assert "names no model family" in capsys.readouterr().err
    assert start("verifier", "codex", "--author", "claude") == 0
    assert og.made == ["codex"]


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


def config(text: str) -> None:
    (Path.home() / ".agents").mkdir(exist_ok=True)
    (Path.home() / ".agents/loop.yml").write_text(text)


def test_an_auto_workers_fallback_runs_its_own_model(og) -> None:
    config(
        "harnesses: [claude]\nagents:\n  worker:\n    harness: codex\n    model: gpt-6.1-sol\n"
        "    fallback: [{harness: claude, model: claude-opus-5-5}]\n"
    )
    argv = ["start", "auto", "child", "b.md", str(Path.cwd() / "r.md"), "--role", "worker"]
    assert omnigent_agent.main(argv) == 0
    assert og.made == ["claude"] and list(og.overrides.values()) == ["claude-opus-5-5"]


def test_an_auto_workers_model_flag_stays_behind_with_the_harness_it_was_given_for(
    og, capsys
) -> None:
    config(
        "harnesses: [claude]\nagents:\n  worker:\n    harness: codex\n"
        "    fallback: [{harness: claude, model: claude-opus-5-5}]\n"
    )
    argv = ["start", "auto", "child", "b.md", str(Path.cwd() / "r.md"), "--role", "worker"]
    assert omnigent_agent.main([*argv, "--model", "gpt-6.1-sol"]) == 0
    assert og.made == ["claude"] and list(og.overrides.values()) == ["claude-opus-5-5"]
    assert "dropped --model gpt-6.1-sol, given for codex\nagent: claude (harness" in (
        capsys.readouterr().err
    )


def test_an_auto_workers_candidate_must_satisfy_every_checkout_that_decides(
    og, monkeypatch
) -> None:
    """A start on another host is held to the calling checkout's list too, so its candidates are."""
    config(
        "harnesses: [codex, claude]\nagents:\n"
        "  worker: {harness: codex, fallback: [{harness: claude}]}\n"
    )
    reader = omnigent_agent.LOOP_CONFIG
    theirs = reader.Config([reader.Layer("checkout", "theirs", {"harnesses": ["claude"]})])
    configs = omnigent_agent.harness_configs
    monkeypatch.setattr(omnigent_agent, "harness_configs", lambda *a: [*configs(*a), theirs])
    argv = ["start", "auto", "child", "b.md", str(Path.cwd() / "r.md"), "--role", "worker"]
    assert omnigent_agent.main(argv) == 0
    assert og.made == ["claude"]


def test_a_start_agents_py_chose_keeps_its_record_and_asks_nothing_again(og, monkeypatch) -> None:
    monkeypatch.setattr(
        omnigent_agent.CHOICE, "choose", lambda *_a, **_k: pytest.fail("it chose again")
    )
    record = "Harnesses: agy=available (skipped: no agy here); codex=selected"
    assert start("verifier", "codex", "--chosen", record) == 0
    assert (Path.cwd() / "r.md.harnesses").read_text() == record + "\n"
    argv = ["start", "auto", "w", "b.md", str(Path.cwd() / "w.md"), "--harness", "claude"]
    assert omnigent_agent.main([*argv, "--chosen", ""]) == 0
    assert og.made == ["codex", "claude"]
