"""choice.py: the one choice of what an agent starts on, for every role and backend (#5011)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/orchestrating-agents/scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


choice = load("choice")
LC = choice.LOOP_CONFIG
CLAUDE = {"CLAUDECODE": "1"}


@pytest.fixture(autouse=True)
def own_records(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No quota record of the machine's account."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


def config(text: str, layer: str = "machine"):
    data = LC.validate(LC.parse(text, "loop.yml"), "loop.yml", layer)
    return LC.Config([LC.Layer("defaults", "defaults", {}), LC.Layer(layer, "loop.yml", data)])


def choose(text: str, role: str = "verifier", probe=lambda _name: "", job=dict, **more):
    flags = more.pop("flags", {})
    more.setdefault("env", CLAUDE)
    return choice.choose(config(text), role, job, flags, probe, **more)


ROLES = ["lead", "worker", "verifier", "helper", ""]


@pytest.mark.parametrize("role", ROLES)
def test_with_nothing_configured_an_agent_runs_on_the_harness_in_use_and_no_model(role) -> None:
    got = choose("cloud: {}\n", role)
    assert (got.name, got.harness, got.mode, got.model, got.effort) == (
        "claude", "claude", "", None, None,
    )  # fmt: skip
    assert choose("cloud: {}\n", role, env={"CODEX_THREAD_ID": "1"}).harness == "codex"


def test_with_no_harness_configured_a_verifier_takes_the_lists_order_and_others_the_one_in_use() -> (
    None
):
    text = "harnesses: [codex, claude]\nagents: {model: m-1}\n"
    assert (choose(text).name, choose(text).model) == ("codex", "m-1")
    got = choose(text, "worker")
    assert (got.name, got.model) == ("claude", "m-1")
    # the one in use isn't allowed, so it is no candidate: the first allowed one takes the model
    got = choose("harnesses: [codex]\nagents: {model: m-1}\n", "worker")
    assert (got.name, got.model, got.own_entry) == ("codex", "m-1", True)


@pytest.mark.parametrize("role", ROLES)
def test_with_no_list_and_no_known_invoker_nothing_is_chosen(role) -> None:
    with pytest.raises(choice.Fail, match="invoking harness can't be determined"):
        choose("cloud: {}\n", role, env={})


@pytest.mark.parametrize("role", ["lead", "worker", "verifier"])
def test_a_preferred_harness_the_list_leaves_out_is_skipped_for_the_next(role, capsys) -> None:
    text = f"""
harnesses: [claude]
agents:
  {role}: {{harness: codex, model: m-codex, fallback: [{{harness: claude, model: m-claude, effort: low}}]}}
"""
    got = choose(text, role)
    assert (got.harness, got.model, got.effort, got.own_entry) == (
        "claude", "m-claude", "low", False,
    )  # fmt: skip
    assert f"{role} harness codex skipped: not in `harnesses:`" in capsys.readouterr().err


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_a_flag_outside_the_list_is_refused_naming_the_list(role) -> None:
    with pytest.raises(choice.Fail, match="lists claude; add `codex` there"):
        choose("harnesses: [claude]\n", role, flags={"harness": "codex"})


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_a_flags_harness_runs_its_own_entrys_model_never_anothers(role) -> None:
    text = f"""
harnesses: [claude, codex]
agents:
  {role}: {{harness: codex, model: m-codex, effort: high}}
"""
    got = choose(text, role, flags={"harness": "claude"})
    assert (got.name, got.model, got.effort, got.source) == ("claude", None, None, "flag")
    assert not got.own_entry
    got = choose(text, role, flags={"harness": "codex", "effort": "low"})
    assert (got.model, got.effort, got.own_entry) == ("m-codex", "low", True)
    assert choose(text, role, flags={"model": "m-2"}).model == "m-2"


def test_a_cloud_harness_is_its_login_in_cloud_mode() -> None:
    text = "harnesses: [claude, agy]\nagents: {worker: {harness: claude-cloud}}\n"
    got = choose(text, "worker")
    assert (got.name, got.harness, got.mode) == ("claude-cloud", "claude", "cloud")
    got = choose(text, "worker", flags={"harness": "agy-cloud"})
    assert (got.name, got.harness, got.mode) == ("agy-cloud", "agy", "cloud")


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_a_candidate_the_backend_cannot_run_gives_way_and_none_left_names_each_reason(role) -> None:
    text = f"""
harnesses: [codex, claude]
agents:
  {role}: {{harness: codex, fallback: [{{harness: claude}}]}}
"""
    got = choose(text, role, probe=lambda name: "no codex here" if name == "codex" else "")
    assert got.name == "claude"
    if role == "verifier":
        assert got.record == (
            "Harnesses: codex=available (skipped: no codex here); claude=selected"
        )
    with pytest.raises(choice.Fail, match="codex \\(skipped: gone\\), claude \\(skipped: gone\\)"):
        choose(text, role, probe=lambda _name: "gone")


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_a_harness_out_of_quota_is_skipped_by_every_role(role) -> None:
    text = f"harnesses: [codex, claude]\nagents: {{{role}: {{harness: codex, fallback: [{{harness: claude}}]}}}}\n"
    choice.record_harness_unavailable("codex", "usage limit")
    assert choose(text, role).name == "claude"


def test_a_verifier_of_the_authors_own_family_is_marked_never_refused_without_a_policy() -> None:
    text = "harnesses: [claude, codex]\n"
    assert choose(text, author="claude/some-model/high").same_family
    assert not choose(text, author="codex").same_family
    assert not choose(text).same_family


def test_only_a_verifiers_choice_carries_the_record_the_gate_reads() -> None:
    text = "harnesses: [claude, codex]\n"
    assert choose(text).record == "Harnesses: claude=selected; codex=available"
    assert choose(text, "worker").record == ""


REQUIRED = {"verifier": {"cross_family": "required"}}


def test_a_required_other_family_is_chosen_and_the_authors_own_refused() -> None:
    text = "harnesses: [claude, codex]\n"
    assert choose(text, author="claude", policy=REQUIRED).name == "codex"
    with pytest.raises(choice.Fail, match="cross_family: required"):
        choose(text, author="claude", policy=REQUIRED, flags={"harness": "claude"})
    with pytest.raises(choice.Fail, match="same family as author"):
        choose("harnesses: [claude]\n", author="claude", policy=REQUIRED)
    with pytest.raises(choice.Fail, match="names no model family"):
        choose(text, author="somebody", policy=REQUIRED)
    # the policy is a verifier's alone
    assert choose(text, "worker", author="claude", policy=REQUIRED).name == "claude"


def test_a_preferred_other_family_needs_a_configured_harness() -> None:
    preferred = "harnesses: [claude, codex]\nagents: {verifier: {cross_family: preferred%s}}\n"
    assert choose(preferred % "", author="claude").name == "claude"
    named = ", harness: claude, fallback: [{harness: codex}]"
    assert choose(preferred % named, author="claude").name == "codex"


@pytest.mark.parametrize("role", ["worker", "verifier"])
def test_cloud_worker_none_keeps_every_role_off_the_cloud(role) -> None:
    text = f"""
harnesses: [claude]
cloud: {{worker: none}}
agents:
  {role}: {{harness: claude-cloud, fallback: [{{harness: claude}}]}}
"""
    assert choose(text, role).name == "claude"
    with pytest.raises(choice.Fail, match="cloud.worker: none"):
        choose(text, role, flags={"harness": "claude-cloud"})


POOLS = """
harnesses: [claude, agy]
cloud:
  pools:
    claude-cloud: {soft_cap: 2, model: m-claude}
    agy-cloud: {soft_cap: 2, model: m-gemini, effort: low}
"""


def test_a_named_pool_is_kept_until_it_is_full_and_then_its_flags_stay_behind() -> None:
    flags = {"model": "m-mine"}
    got = choose(
        POOLS, "worker", flags=flags, keep="claude-cloud", counts=lambda _: {"claude-cloud": 1}
    )
    assert (got.name, got.model, got.own_entry) == ("claude-cloud", "m-mine", True)
    got = choose(
        POOLS, "worker", flags=flags, keep="claude-cloud", counts=lambda _: {"claude-cloud": 2}
    )
    assert (got.name, got.harness, got.model, got.effort) == (
        "agy-cloud", "agy", "m-gemini", "low",
    )  # fmt: skip
    assert got.note.endswith("dropped --model m-mine") and not got.own_entry
    flags = {"model": "m-gemini"}  # the pool's own, so nothing is lost
    got = choose(
        POOLS, "worker", flags=flags, keep="claude-cloud", counts=lambda _: {"claude-cloud": 2}
    )
    assert "dropped" not in got.note


def test_a_pool_a_flag_names_runs_whatever_its_load_unless_the_cloud_is_off() -> None:
    full = {"counts": lambda _: {"agy-cloud": 9}, "flags": {"harness": "agy-cloud"}}
    got = choose(POOLS, "worker", **full)
    assert (got.name, got.model, got.effort, got.source) == ("agy-cloud", "m-gemini", "low", "flag")
    off = POOLS.replace("cloud:\n", "cloud:\n  worker: none\n")
    with pytest.raises(choice.Fail, match="cloud.worker: none"):
        choose(off, "worker", **full)
    # nobody named a pool, so there is nothing to refuse: the harness in use runs it, on this machine
    got = choose(off, "worker")
    assert (got.name, got.mode, got.pool) == ("claude", "", None)


CODEX = {"CODEX_THREAD_ID": "1"}


@pytest.mark.parametrize("role", ["lead", "worker", "helper", "verifier"])
@pytest.mark.parametrize(
    ("pool", "env", "more"),
    [
        ("claude-cloud: {soft_cap: 2}", CODEX, {}),  # a login the developer didn't allow
        ("claude-cloud: {soft_cap: 2, enabled: false}", CLAUDE, {}),
        ("claude-cloud: {soft_cap: 2, roles: [nobody]}", CLAUDE, {}),
        ("agy-cloud: {soft_cap: 2}", CLAUDE, {"sessions": False}),  # no cloud here, nor its CLI
    ],
)
def test_a_pool_that_can_never_run_leaves_the_harness_in_use(role, pool, env, more) -> None:
    """A team commits a cloud pool; a colleague on another harness, or without a server, still starts an agent."""
    other = "worker" if role == "lead" else "lead"
    text = f"cloud: {{pools: {{{pool.replace('nobody', other)}}}}}\n"
    listed = "harnesses: [claude, agy]\n" if "agy" in pool else ""
    probe = lambda name: "" if name in ("claude", "codex") else "not on this machine"
    got = choose(listed + text, role, probe, env=env, **more)
    assert (got.name, got.pool) == ("codex" if env is CODEX else "claude", None)


@pytest.mark.parametrize("role", ["lead", "worker"])
def test_a_pool_that_is_only_busy_or_down_is_never_swapped_for_the_harness_in_use(role) -> None:
    text = "cloud: {pools: {claude-cloud: {soft_cap: 2}}}\n"
    with pytest.raises(choice.Fail, match="no eligible cloud pool is available: claude-cloud"):
        choose(text, role, lambda name: "no online host" if "cloud" in name else "")


def test_a_pool_a_flag_names_is_held_to_the_list() -> None:
    text = "harnesses: [codex]\ncloud: {pools: {claude-cloud: {soft_cap: 2}}}\n"
    with pytest.raises(choice.Fail, match="is not allowed: .* lists codex"):
        choose(text, "worker", flags={"harness": "claude-cloud"})


def test_a_models_flag_stays_behind_when_the_start_falls_back_to_another_vendor() -> None:
    text = """
harnesses: [claude, codex]
agents:
  worker: {harness: codex, model: m-codex, fallback: [{harness: claude, model: m-claude, effort: low}]}
"""
    flags = {"model": "m-codex-2", "effort": "high"}
    no_codex = lambda name: "no codex CLI" if name == "codex" else ""
    got = choose(text, "worker", no_codex, flags=flags)
    assert (got.name, got.model, got.effort) == ("claude", "m-claude", "low")
    assert got.note == "dropped --model m-codex-2, --effort high, given for codex"
    got = choose(text, "worker", flags=flags)  # its own harness runs it
    assert (got.name, got.model, got.effort, got.note) == ("codex", "m-codex-2", "high", "")
    assert choose(text, "worker", no_codex).note == ""
    # a harness asked for by name is the one the flag was given for, and so is whichever one verifies
    got = choose(text, "worker", flags={"harness": "claude", "model": "m-2", "effort": "high"})
    assert (got.model, got.effort, got.note) == ("m-2", "high", "")
    verifies = text.replace("worker:", "verifier:")
    assert choose(verifies, "verifier", no_codex, flags={"model": "m-2"}).model == "m-2"
    # the same vendor's next mode runs the same ids
    same = text.replace("harness: codex, model: m-codex", "harness: claude-cloud")
    no_cloud = lambda name: "no cloud" if "cloud" in name else ""
    assert choose(same, "worker", no_cloud, flags={"model": "m-2"}).model == "m-2"


def test_an_entry_for_a_jobs_risk_is_asked_for_only_where_one_is_set() -> None:
    text = "harnesses: [claude]\nagents: {worker: {model: m-1, by_risk: {high: {model: m-2}}}}\n"
    assert choose(text, "worker", job=lambda: {"risk": "high"}).model == "m-2"
    assert choose(text, "worker", job=lambda: {"risk": None}).model == "m-1"

    def never() -> dict:
        raise AssertionError("no entry needs the job's risk")

    assert choose("harnesses: [claude]\n", "worker", job=never).name == "claude"


def test_a_jobs_size_and_risk_are_the_highest_on_the_issues_its_brief_names() -> None:
    labels = {"1": "size:S\nrisk:low\n", "2": "size:L\nrisk:high\nbug\n"}

    def gh(*args: str) -> str:
        return labels[args[1].rsplit("/", 1)[1]]

    brief = "build #1 and https://github.com/o/r/issues/2"
    given = (brief, ".", True, None, gh, lambda _cwd: "o/r")
    assert choice.job_attributes("lead", *given) == {"size": "L"}
    assert choice.job_attributes("worker", *given) == {"risk": "high"}
    assert choice.job_attributes("helper", *given) == {}


def test_a_verifiers_risk_is_unrated_where_the_rater_is_not_installed(monkeypatch) -> None:
    monkeypatch.setattr(choice, "installed", lambda _skill: None)
    assert choice.job_attributes("verifier", "", ".", True, 7) == {"risk": None}


def test_a_failed_gh_is_a_fail_with_what_it_said(monkeypatch, tmp_path) -> None:
    fake = tmp_path / "gh"
    fake.write_text("#!/bin/sh\necho 'HTTP 404' >&2\nexit 1\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    with pytest.raises(choice.GhFail, match="gh api x: HTTP 404") as failed:
        choice.gh("api", "x")
    assert failed.value.why == "HTTP 404"


def test_the_records_stay_where_the_driver_kept_them(tmp_path) -> None:
    choice.record_harness_unavailable("codex", "login")
    [path] = (tmp_path / "cache").glob("*/verifier-harnesses.json")
    assert "codex" in json.loads(path.read_text())
