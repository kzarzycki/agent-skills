"""Bidirectional cloud-first cross-family verifiers, `claude-cloud` and `agy-cloud` (#5219)."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

GEMINI = "gemini-helium-medium"
ORDER = [
    {"harness": "agy-cloud", "model": GEMINI, "effort": None, "source": "repo"},
    {"harness": "claude-cloud", "model": "sonnet", "effort": None, "source": "repo fallback"},
    {"harness": "agy", "model": GEMINI, "effort": None, "source": "repo fallback"},
]


@pytest.fixture(scope="session")
def git_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    repo = tmp_path_factory.mktemp("repo-5219")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    return repo


def args_for(**given: object) -> argparse.Namespace:
    args = argparse.Namespace(
        agent="codex", host=None, model=None, permission_mode=None, same_family=False, author=None
    )
    vars(args).update(given)
    return args


def cloud_og(**offered: bool) -> FakeOmnigent:
    og = FakeOmnigent()
    og.harnesses = {
        "agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS,
        "claude-cloud": omnigent_agent.CLOUD_HARNESS,
    }
    ready = {
        omnigent_agent.AGY_CLOUD_HARNESS: offered.get("agy", True),
        omnigent_agent.CLOUD_HARNESS: offered.get("claude", True),
    }
    og.host_rows = [{"host_id": "h", "status": "online", "configured_harnesses": ready}]
    return og


def test_agy_cloud_verifier_harness_is_first_class() -> None:
    assert "agy-cloud" in omnigent_agent.LOOP_CONFIG.HARNESSES
    for word in ("agy-cloud", "acp:agy-cloud", "agy-cloud/gemini-helium-medium"):
        assert omnigent_agent.harness_for(word) == "agy-cloud"
    assert omnigent_agent.harness_family("agy-cloud") == "gemini"
    record = {"harness": "acp:agy-cloud", "agent_name": "agy-cloud"}
    assert omnigent_agent.harness_of_session(record) == "agy-cloud"


def test_agy_cloud_verifier_harness_is_valid_in_a_loop_yml_fallback_list() -> None:
    fallback = [{"harness": "agy-cloud", "model": GEMINI}]
    data = {"agents": {"verifier": {"harness": "claude-cloud", "fallback": fallback}}}
    checked = omnigent_agent.LOOP_CONFIG.validate(data, ".agents/loop.yml", "repo")
    assert checked["agents"]["verifier"]["fallback"] == fallback


@pytest.mark.parametrize(
    ("author", "picked"),
    [
        ("claude", "agy-cloud"),
        ("claude-cloud", "agy-cloud"),
        ("cc/sonnet/?", "agy-cloud"),
        ("agy", "claude-cloud"),
        ("agy-cloud", "claude-cloud"),
        ("agy/?/?", "claude-cloud"),
        ("agy/claude-sonnet/med", "agy-cloud"),
    ],
)
def test_agy_cloud_verifier_harness_crosses_families_both_ways(author: str, picked: str) -> None:
    chosen, _ = omnigent_agent.select_verifier_harness(ORDER, author=author, cross_family=True)
    assert chosen["harness"] == picked


def test_agy_cloud_verifier_harness_needs_no_host_or_local_agy() -> None:
    args = args_for(author="claude-cloud")
    omnigent_agent.apply_verifier_harness(args, "agy-cloud", explicit=True, model=GEMINI)
    assert (args.agent, args.same_family) == ("agy-cloud", False)


@pytest.mark.parametrize(
    ("author", "same"), [("agy", False), ("claude-cloud", True), ("codex", False)]
)
def test_claude_cloud_verifier_harness_marks_same_family(author: str, same: bool) -> None:
    args = args_for(author=author)
    omnigent_agent.apply_verifier_harness(args, "claude-cloud", model="sonnet")
    assert (args.agent, args.same_family) == ("claude-cloud", same)


@pytest.mark.parametrize(
    "model", [None, "gemini-helium-low", "gemini-3.8-flash-medium", "gemini-flash-lite"]
)
def test_agy_cloud_verifier_harness_refuses_a_model_below_the_floor(model: str | None) -> None:
    with pytest.raises(omnigent_agent.Fail, match="full-tier model"):
        omnigent_agent.apply_verifier_harness(args_for(), "agy-cloud", model=model)


@pytest.mark.parametrize(
    "flag",
    [[], ["--harness", "agy-cloud", "--model", GEMINI], ["--harness", "claude-cloud"]],
)
def test_cloud_verifier_harness_stays_off_the_cloud_under_cloud_worker_none(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    git_repo: Path,
    flag: list[str],
) -> None:
    og = cloud_og()
    og.harnesses["antigravity-native-ui"] = omnigent_agent.AGY_HARNESS
    none = "cloud:\n  worker: none\n"
    started = run_start(tmp_path, git_repo, role_file, monkeypatch, og, flag, none)
    if flag:
        assert started == []
        err = capsys.readouterr().err
        assert f"--harness {flag[1]}: " in err
        assert "loop.yml sets `cloud.worker: none`" in err
    else:
        assert started == ["antigravity-native-ui"]


def run_start(
    tmp_path: Path,
    git_repo: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    og: FakeOmnigent,
    flag: list[str],
    extra: str = "",
) -> list[str]:
    """The agents a verifier start reaches `start` with, under an agy-cloud-first loop config."""
    monkeypatch.setattr(omnigent_agent, "local_offers_agy", lambda _og: True)
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))
    started: list[str] = []

    def record(_og: object, a: str, *_a: object, **_k: object) -> str:
        started.append(a)
        raise omnigent_agent.Fail("stop here")

    monkeypatch.setattr(omnigent_agent, "start", record)
    monkeypatch.chdir(tmp_path)
    shutil.copytree(git_repo / ".git", tmp_path / ".git")
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "loop.local.yml").write_text("harnesses: [claude, agy]\n")
    (tmp_path / ".agents" / "loop.yml").write_text(
        "agents:\n  verifier:\n    harness: agy-cloud\n"
        f"    model: {GEMINI}\n"
        "    fallback:\n      - {harness: agy, model: " + GEMINI + "}\n" + extra
    )
    (tmp_path / "b.md").write_text("review\n- Budget: 40 tool calls\n")
    argv = ["start", "codex", "t", "b.md", str(tmp_path / "r.md"), *flag]
    omnigent_agent.main([*argv, "--role", role_file("verifier.md")])
    return started


def test_cloud_verifier_harness_gap_names_what_is_missing() -> None:
    gap = omnigent_agent.cloud_verifier_gap
    assert gap(cloud_og(), "agy-cloud") == gap(cloud_og(), "claude-cloud") == ""
    assert "no online host" in gap(cloud_og(agy=False), "agy-cloud")
    assert "no online host" in gap(cloud_og(claude=False), "claude-cloud")
    og = cloud_og()
    del og.harnesses["agy-cloud"]
    assert "registered" in gap(og, "agy-cloud")
    # hosts that list no harnesses (an older server) leave it to the start
    og = cloud_og()
    og.host_rows = []
    assert gap(og, "agy-cloud") == ""


@pytest.mark.parametrize(
    ("offered", "agent"), [(True, "agy-cloud"), (False, "antigravity-native-ui")]
)
def test_agy_cloud_verifier_harness_start_falls_back_to_host_agy(
    tmp_path: Path,
    git_repo: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    offered: bool,
    agent: str,
) -> None:
    og = cloud_og(agy=offered)
    og.harnesses["antigravity-native-ui"] = omnigent_agent.AGY_HARNESS
    assert run_start(tmp_path, git_repo, role_file, monkeypatch, og, []) == [agent]
