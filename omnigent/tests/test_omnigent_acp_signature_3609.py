"""omnigent_agent.py: signature() and running_signature() map acp cloud agents to their family (#3609)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, no_model, no_sleep, omnigent_agent  # noqa: F401


@pytest.mark.parametrize(
    ("harness", "model", "effort", "agent_name", "expected"),
    [
        ("acp:agy-cloud", "gemini-4-hydrogen-medium", None, "", "agy/gemini-4-hydrogen-medium/med"),
        ("acp", "gemini-4-hydrogen-medium", None, "agy-cloud", "agy/gemini-4-hydrogen-medium/med"),
        ("acp", "gemini-4-neon-high", None, "agy", "agy/gemini-4-neon-high/high"),
        ("acp", "claude-opus-5-5", "high", "claude-cloud", "cc/opus-5.5/high"),
        ("acp:claude-cloud", "claude-opus-5-5", "high", "", "cc/opus-5.5/high"),
        ("acp", "gpt-6.1-sol", "high", "codex-cloud", "codex/sol-6.1/high"),
        ("acp", "custom-model", "high", "omp-cloud", "omp/custom-model/high"),
        ("acp", "custom-model", "high", "unknown-agent", "?/custom-model/high"),
        ("acp", "custom-model", "high", "strategy-bot", "?/custom-model/high"),
        ("acp", "custom-model", "high", "magyar-bot", "?/custom-model/high"),
        ("acp", "custom-model", "high", "stagy", "?/custom-model/high"),
        ("acp", "custom-model", "high", "prompt-runner", "?/custom-model/high"),
        # case-insensitive matching on harness and agent_name (F2)
        ("ACP:AGY-CLOUD", "gemini-4-neon-high", None, "", "agy/gemini-4-neon-high/high"),
        ("acp", "gemini-4-neon-high", None, "AGY-Cloud", "agy/gemini-4-neon-high/high"),
        # harness wins when it already names a known family
        ("claude-native", "claude-opus-5-5", "high", "agy-cloud", "cc/opus-5.5/high"),
    ],
)
def test_signature_resolves_acp_and_cloud_agent_names(
    harness: str,
    model: str,
    effort: str | None,
    agent_name: str,
    expected: str,
) -> None:
    assert omnigent_agent.signature(harness, model, effort, None, agent_name) == expected


def test_running_signature_uses_agent_name_for_acp_sessions(tmp_path: Path) -> None:
    agy_session = {
        "harness": "acp",
        "agent_name": "agy-cloud",
        "llm_model": "gemini-4-neon-high",
        "model_options": [{"id": "gemini-4-neon-high"}],
    }
    assert (
        omnigent_agent.running_signature({}, tmp_path, agy_session) == "agy/gemini-4-neon-high/high"
    )

    claude_session = {
        "harness": "acp",
        "agent_name": "claude-cloud",
        "llm_model": "claude-opus-5-5",
        "reasoning_effort": "high",
        "model_options": [{"id": "claude-opus-5-5"}],
    }
    assert omnigent_agent.running_signature({}, tmp_path, claude_session) == "cc/opus-5.5/high"

    codex_session = {
        "harness": "acp",
        "agent_id": "codex-cloud",
        "llm_model": "gpt-6.1-sol",
        "reasoning_effort": "medium",
        "model_options": [{"id": "gpt-6.1-sol"}],
    }
    assert omnigent_agent.running_signature({}, tmp_path, codex_session) == "codex/sol-6.1/med"


def test_agy_session_and_route_for_session_recognize_agy_cloud() -> None:
    info = {"harness": "acp", "agent_name": "agy-cloud"}
    assert omnigent_agent.agy_session(info) is True
    assert omnigent_agent.route_for_session(info) == "gemini"
    assert omnigent_agent.agy_session({"harness": "acp", "agent_name": "strategy-bot"}) is False


def test_start_signs_agy_cloud_and_acp_sessions_with_family_prefix(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    sent: list[str] = []
    orig_send = og.send

    def capture(sid: str, text: str) -> None:
        sent.append(text)
        orig_send(sid, text)

    monkeypatch.setattr(og, "send", capture)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "verifier-title",
        "review PR",
        tmp_path / "r.md",
        role_file("verifier.md"),
        0,
        model="gemini-4-neon-high",
    )
    assert sid == "s0"
    assert "AGENT_SIGNATURE=agy/gemini-4-neon-high/high\n" in "\n".join(sent)

    # Also verify a transport-only `acp` harness resolved via session/agent name
    og2 = FakeOmnigent()
    og2.harnesses = {"agy-cloud": "acp"}
    sent2: list[str] = []
    orig_send2 = og2.send

    def capture2(sid: str, text: str) -> None:
        sent2.append(text)
        orig_send2(sid, text)

    monkeypatch.setattr(og2, "send", capture2)
    sid2, _ = omnigent_agent.start(
        og2,
        "agy-cloud",
        "verifier-title-acp",
        "review PR",
        tmp_path / "r2.md",
        role_file("verifier.md"),
        0,
        model="gemini-4-hydrogen-medium",
    )
    assert sid2 == "s0"
    assert "AGENT_SIGNATURE=agy/gemini-4-hydrogen-medium/med\n" in "\n".join(sent2)

    # Server's recorded `agent_name` takes precedence over a generic alias passed to start() (F3)
    og3 = FakeOmnigent()
    og3.harnesses = {"custom-alias": "acp"}
    orig_info = og3.info

    def info_with_agent_name(sid: str) -> dict:
        data = dict(orig_info(sid))
        data["agent_name"] = "agy-cloud"
        return data

    monkeypatch.setattr(og3, "info", info_with_agent_name)
    sent3: list[str] = []
    orig_send3 = og3.send

    def capture3(sid: str, text: str) -> None:
        sent3.append(text)
        orig_send3(sid, text)

    monkeypatch.setattr(og3, "send", capture3)
    sid3, _ = omnigent_agent.start(
        og3,
        "custom-alias",
        "verifier-title-alias",
        "review PR",
        tmp_path / "r3.md",
        role_file("verifier.md"),
        0,
        model="gemini-4-hydrogen-medium",
    )
    assert sid3 == "s0"
    assert "AGENT_SIGNATURE=agy/gemini-4-hydrogen-medium/med\n" in "\n".join(sent3)


def test_start_agy_cloud_verifier_missing_effort_hints_model_id(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))

    with pytest.raises(omnigent_agent.Fail, match="model with an id that carries its effort"):
        omnigent_agent.start(
            og,
            "agy-cloud",
            "verifier-title",
            "review PR",
            tmp_path / "r.md",
            role_file("verifier.md"),
            0,
            model="gemini-4-plain",
        )


def test_running_signature_reads_an_agy_record_with_only_model_3784(tmp_path: Path) -> None:
    agy_session = {"harness": "antigravity-native", "model": "gemini-4-neon-medium"}
    sig = omnigent_agent.running_signature({}, tmp_path, agy_session)
    assert sig == "agy/gemini-4-neon-medium/med"
    assert "?" not in sig


_AGY_OPTIONS = [
    {"id": "gemini-4-neon", "model": "gemini-4-neon", "displayName": "Gemini 4 Neon"},
    {"id": "gemini-4-hydrogen", "model": "gemini-4-hydrogen", "displayName": "Gemini 4 Hydrogen"},
]


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        (
            {"llm_model": "Gemini 4 Neon (Medium)", "model_override": "gemini-4-neon-medium"},
            "agy/gemini-4-neon-medium/med",
        ),
        ({"llm_model": "Gemini 4 Neon (Medium)"}, "agy/gemini-4-neon-medium/med"),
        ({"llm_model": "Gemini 4 Hydrogen (High)"}, "agy/gemini-4-hydrogen-high/high"),
    ],
)
def test_running_signature_reads_a_live_agy_record_3784(
    tmp_path: Path, extra: dict[str, str], expected: str
) -> None:
    record = {"harness": "antigravity-native", "model_options": _AGY_OPTIONS, **extra}
    assert omnigent_agent.running_signature({}, tmp_path, record) == expected


def test_a_record_naming_no_family_falls_back_to_the_harness_files_3784(tmp_path: Path) -> None:
    record = {"harness": "", "agent_name": "", "model": "some-model"}
    assert omnigent_agent.running_signature({}, tmp_path, record) == "?/?/?"
