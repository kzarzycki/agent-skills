"""loop_config.py (#4037): the one Layer-0 resolver of the loop's operational config: four files and flags, layer
first; strict validation; the uniform `agents:` schema with concrete harnesses; cloud environments from config alone;
and the supervisor's reload on a setup file's edit. Its CLI runs through uv, as a host runs it (its script header
installs PyYAML)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import (
    FakeOmnigent,
    Lead,
    Stop,
    following,
    no_model,  # noqa: F401
    no_sleep,  # noqa: F401
    omnigent_agent,
    supervised,
    told,
)

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

LC = omnigent_agent.LOOP_CONFIG
SCRIPT = Path(omnigent_agent.__file__).with_name("loop_config.py")
SKILLS = Path(__file__).resolve().parents[2]


def cli(*args: str, home: Path, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """`loop_config.py` as a host runs it: through uv's run of its script header."""
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run(
        ["uv", "run", "-q", "--script", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
        check=False,
        timeout=300,
    )


def files(home: Path, root: Path, **texts: str) -> None:
    """The four files: `setup` (~/.agents/loop.yml), `machine` (~/.agents/loop.local.yml), `repo` and `checkout`."""
    where = {
        "setup": home / ".agents" / "loop.yml",
        "machine": home / ".agents" / "loop.local.yml",
        "repo": root / ".agents" / "loop.yml",
        "checkout": root / ".agents" / "loop.local.yml",
    }
    for name, text in texts.items():
        where[name].parent.mkdir(parents=True, exist_ok=True)
        where[name].write_text(text)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


# ── precedence ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_precedence_each_file_beats_the_one_below_and_flags_beat_all(
    tmp_path: Path, repo: Path
) -> None:
    home = Path.home()
    files(
        home,
        repo,
        setup="agents:\n  model: m-setup\n  effort: low\n  autocompact: 200k\n  tools: full\n  session: fresh\n",
        machine="agents:\n  effort: medium\n  autocompact: 250k\n  tools: lean\n",
        repo="agents:\n  autocompact: 300k\n  tools: Bash\n",
        checkout="agents:\n  tools: Read\n",
    )
    config = LC.load_config(repo)
    got = LC.resolve(config, "worker")
    assert got["model"] == ("m-setup", "setup")
    assert got["effort"] == ("medium", "machine")
    assert got["autocompact"] == ("300k", "repo")
    assert got["tools"] == ("Read", "checkout")
    assert got["session"] == ("fresh", "setup")
    assert got["harness"] == (None, "harness")  # nothing set: the harness's own config decides
    flagged = LC.resolve(
        LC.load_config(repo, flags={"model": "m-flag"}), "worker", flags={"effort": "high"}
    )
    assert flagged["model"] == ("m-flag", "flag") and flagged["effort"] == ("high", "flag")


def test_precedence_is_layer_first_so_a_lower_by_risk_never_hijacks_a_higher_role_value(
    repo: Path,
) -> None:
    files(
        Path.home(),
        repo,
        setup="agents:\n  verifier:\n    model: m-setup\n    by_risk: {low: {model: m-low, effort: low}}\n",
        checkout="agents:\n  verifier:\n    model: m-local\n",
    )
    config = LC.load_config(repo)
    low = LC.resolve(config, "verifier", lambda: {"risk": "low"})
    assert low["model"] == (
        "m-local",
        "checkout",
    )  # the checkout's role value, not the setup's by_risk entry
    assert low["effort"] == (
        "low",
        "setup",
    )  # an attribute the checkout leaves: the setup's deepest scope
    # within one layer the deepest scope wins: by_risk over the role over the top
    files(
        Path.home(),
        repo,
        checkout="agents:\n  model: top\n  verifier:\n    model: role\n    by_risk: {low: {model: deep}}\n",
    )
    config = LC.load_config(repo)
    assert LC.resolve(config, "verifier", lambda: {"risk": "low"})["model"] == ("deep", "checkout")
    assert LC.resolve(config, "verifier", lambda: {"risk": "high"})["model"] == ("role", "checkout")
    assert LC.resolve(config, "worker")["model"] == ("top", "checkout")


def test_precedence_by_risk_beats_by_size_when_both_match_in_one_file(repo: Path) -> None:
    files(
        Path.home(),
        repo,
        setup="agents:\n  worker:\n    by_size: {S: {model: m-size, effort: low}}\n    by_risk: {high: {model: m-risk}}\n",
    )
    got = LC.resolve(LC.load_config(repo), "worker", lambda: {"size": "S", "risk": "high"})
    assert got["model"] == ("m-risk", "setup") and got["effort"] == ("low", "setup")


def test_precedence_a_job_is_read_only_where_a_by_entry_could_match(repo: Path) -> None:
    files(Path.home(), repo, setup="agents:\n  lead: {model: m}\n")
    asked: list[int] = []
    LC.resolve(LC.load_config(repo), "lead", lambda: asked.append(1) or {})
    assert asked == []


def test_precedence_show_prints_each_leaf_with_the_file_it_came_from(
    tmp_path: Path, repo: Path
) -> None:
    home = tmp_path / "home"
    files(
        home,
        repo,
        setup="agents:\n  verifier:\n    model: m-setup\n    by_risk: {low: {model: m-low}}\n",
        machine="agents:\n  effort: medium\n",
        repo="agents:\n  helper: {model: m-helper}\n",
        checkout="agents:\n  verifier: {model: m-local}\n",
    )
    done = cli("show", "--repo", str(repo), "--role", "verifier", "--risk", "low", home=home)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert f"agents.verifier.model: m-local  # {repo / '.agents/loop.local.yml'}" in lines
    assert f"agents.verifier.by_risk.low.model: m-low  # {home / '.agents/loop.yml'}" in lines
    assert f"agents.effort: medium  # {home / '.agents/loop.local.yml'}" in lines
    assert f"agents.helper.model: m-helper  # {repo / '.agents/loop.yml'}" in lines
    assert f"verifier.model: m-local  # {repo / '.agents/loop.local.yml'}" in lines
    assert "verifier.tools: null  # harness" in lines
    # flags are the top layer
    flagged = cli("show", "--repo", str(repo), "--role", "verifier", "--model", "m-flag", home=home)
    assert "verifier.model: m-flag  # flag" in flagged.stdout.splitlines()


def test_precedence_an_empty_key_in_a_higher_file_never_hides_a_lower_files_value(
    tmp_path: Path, repo: Path
) -> None:
    home = tmp_path / "home"
    files(
        home,
        repo,
        setup="agents:\n  verifier:\n    model: m-setup\ncloud:\n  env: env-setup\n",
        checkout="agents:\n  verifier:\n    model:\ncloud:\n  env:\n",
    )
    done = cli("show", "--repo", str(repo), "--role", "verifier", home=home)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    setup = home / ".agents/loop.yml"
    assert (
        f"agents.verifier.model: m-setup  # {setup}" in lines
    )  # the leaf, as resolve() and value() see it
    assert f"verifier.model: m-setup  # {setup}" in lines
    assert f"cloud.env: env-setup  # {setup}" in lines
    assert not [
        line for line in lines if line.endswith(": null  # " + str(repo / ".agents/loop.local.yml"))
    ]


def test_precedence_setup_in_the_checkouts_file_or_the_flag_replaces_the_setup_file(
    tmp_path: Path, repo: Path
) -> None:
    home = Path.home()
    other = tmp_path / "work-setup.yml"
    other.write_text("agents:\n  model: m-work\n")
    files(home, repo, setup="agents:\n  model: m-personal\n", checkout=f"setup: {other}\n")
    assert LC.resolve(LC.load_config(repo), "lead")["model"] == ("m-work", "setup")
    flag = tmp_path / "flag-setup.yml"
    flag.write_text("agents:\n  model: m-flagged\n")
    assert LC.resolve(LC.load_config(repo, setup=flag), "lead")["model"] == ("m-flagged", "setup")
    files(home, repo, checkout="setup: absent.yml\n")
    with pytest.raises(LC.ConfigError, match="absent.yml is not there"):
        LC.load_config(repo)


# ── validation ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_validation_refuses_an_unknown_key_naming_the_nearest_one(
    tmp_path: Path, repo: Path
) -> None:
    home = tmp_path / "home"
    files(
        home, repo, setup="agents:\n  verifer:\n    model: m\n  lead: {modle: m}\nclod: {env: x}\n"
    )
    done = cli("check", "--repo", str(repo), home=home)
    assert done.returncode == 1
    assert "agents.verifer: unknown key (did you mean verifier?)" in done.stderr
    assert "agents.lead.modle: unknown key (did you mean model?)" in done.stderr
    assert "clod: unknown key (did you mean cloud?)" in done.stderr
    files(home, repo, setup="agents:\n  verifier:\n    model: m\n")
    done = cli("check", "--repo", str(repo), home=home)
    assert done.returncode == 0 and done.stdout.startswith("ok: "), done.stderr


# a loop.yml from a newer pack (#4790): a made-up top-level key, nested keys at two depths, one in `loop:`
NEWER = (
    "agents:\n  model: m-repo\n  colour: red\n  verifier: {model: m-v, flavour: x, fallback: [{harness: agy, route: r}]}\n"
    "  lead: {by_size: {S: {model: m-s, tier: 2}}}\n"
    "future_key: {a: 1}\nloop:\n  ignore_branches: [spike/*]\n  ignore_tags: [x]\n"
)
SKIPPED = (
    "future_key",
    "agents.colour",
    "agents.verifier.flavour",
    "agents.verifier.fallback[0].route",
    "agents.lead.by_size.S.tier",
    "loop.ignore_tags",
)


def test_unknown_key_an_ordinary_read_returns_the_rest_and_names_each_key_once(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(LC, "_SKIPPED", set())
    files(Path.home(), repo, repo=NEWER, machine="agents:\n  effort: high\n  later_key: 1\n")
    config = LC.load_config(repo)
    assert LC.resolve(config, "verifier")["model"] == ("m-v", "repo")
    assert LC.resolve(config, "lead")["effort"] == ("high", "machine")
    assert LC.resolve(config, "verifier")["fallback"][0] == [{"harness": "agy"}]
    assert LC.ignored_branches(config) == (["spike/*"], str(repo / ".agents/loop.yml"))
    assert LC.resolve(config, "lead", lambda: {"size": "S"})["model"] == ("m-s", "repo")
    names = {key for key, _, _ in config.leaves()}
    assert not names & {"future_key", "agents.colour", "loop.ignore_tags", "agents.later_key"}, (
        names
    )
    lines = capsys.readouterr().err.splitlines()
    repo_file, machine_file = repo / ".agents/loop.yml", Path.home() / ".agents/loop.local.yml"
    for key in SKIPPED:
        assert sum(f"{repo_file}: {key}:" in line for line in lines) == 1, (key, lines)
    assert sum(f"{machine_file}: agents.later_key:" in line for line in lines) == 1, lines
    assert len(lines) == len(SKIPPED) + 1, lines
    LC.load_config(repo)  # a second read in the same process names nothing again
    assert capsys.readouterr().err == ""
    given = LC.parse(NEWER, "f")  # a caller's own data is never pruned under it
    assert LC.validate(given, "f", "repo", strict=False) != given == LC.parse(NEWER, "f")


def test_unknown_key_every_ordinary_cli_read_runs_on(tmp_path: Path, repo: Path) -> None:
    home = tmp_path / "home"
    files(home, repo, repo=NEWER)
    shown = cli("show", "--repo", str(repo), "--role", "verifier", home=home)
    assert shown.returncode == 0, shown.stderr
    assert "verifier.model: m-v" in shown.stdout and "future_key" not in shown.stdout
    assert shown.stderr.count("unknown key skipped") == len(SKIPPED), shown.stderr
    assert f"{repo / '.agents/loop.yml'}: future_key: unknown key skipped" in shown.stderr
    files(home, repo, setup="agents:\n  model: m-setup\n  colour: red\n")
    exported = cli("export", "--repo", str(repo), home=home)
    assert exported.returncode == 0, exported.stderr
    assert "m-setup" in exported.stdout and "colour" not in exported.stdout


def test_unknown_key_check_refuses_the_same_file_with_its_did_you_mean(
    tmp_path: Path, repo: Path
) -> None:
    home = tmp_path / "home"
    files(home, repo, repo=NEWER + "agents_:\n  model: m\n")
    done = cli("check", "--repo", str(repo), home=home)
    assert done.returncode == 1, done.stdout
    for key in SKIPPED:
        assert f"{key}: unknown key" in done.stderr, (key, done.stderr)
    assert "agents_: unknown key (did you mean agents?)" in done.stderr
    assert "loop.ignore_tags: unknown key (did you mean ignore_branches?)" in done.stderr
    assert "skipped" not in done.stderr
    with pytest.raises(LC.ConfigError, match=r"future_key: unknown key"):
        LC.load_config(repo, home=home, strict=True)


@pytest.mark.parametrize(
    ("layer", "text", "named"),
    [
        (
            "repo",
            "practice: {test: tdd}\n",
            "practice is a repo policy key: it belongs in .gatekeeper.yml",
        ),
        (
            "repo",
            "loop:\n  cap: 3\n",
            "loop.cap is a repo policy key: it belongs in .gatekeeper.yml",
        ),
        ("machine", "placement:\n  hosts: [a]\n", "a list of hosts is gone (#4040)"),
        (
            "repo",
            "host:\n  name: a\n",
            "host: describes one machine: it belongs in ~/.agents/loop.local.yml",
        ),
        ("machine", "setup: other.yml\n", "setup: is read only from <repo>/.agents/loop.local.yml"),
    ],
)
def test_removed_key_is_still_refused_on_an_ordinary_read_naming_its_replacement(
    tmp_path: Path, repo: Path, layer: str, text: str, named: str
) -> None:
    files(Path.home(), repo, **{layer: text + "future_key: 1\n"})
    with pytest.raises(LC.ConfigError, match=re.escape(named)):
        LC.load_config(repo)
    home = tmp_path / "home"
    files(home, repo, **{layer: text})
    shown = cli("show", "--repo", str(repo), home=home)
    assert shown.returncode == 2 and named in shown.stderr, shown.stderr


@pytest.mark.parametrize(
    "key", ["spec", "land", "risk", "practice", "tracker", "signoff", "policy", "checks", "mutate", "verifier"]
)  # fmt: skip
def test_validation_refuses_a_repo_policy_key_in_an_operational_file(repo: Path, key: str) -> None:
    files(Path.home(), repo, repo=f"{key}: {{a: b}}\n")
    with pytest.raises(
        LC.ConfigError,
        match=f"{key} is a repo policy key: it belongs in .gatekeeper.yml, not in an operational loop.yml",
    ):
        LC.load_config(repo)


def test_validation_keeps_bare_on_off_yes_no_as_strings(repo: Path) -> None:
    files(
        Path.home(),
        repo,
        setup="agents:\n  tools: on\n  session: no\n  worker: {effort: off, model: yes}\n",
    )
    got = LC.resolve(LC.load_config(repo), "worker")
    assert (got["tools"][0], got["session"][0], got["effort"][0], got["model"][0]) == (
        "on",
        "no",
        "off",
        "yes",
    )
    assert LC.parse("a: true\nb: false\n", "f") == {
        "a": True,
        "b": False,
    }  # YAML 1.2's two booleans
    files(Path.home(), repo, setup="agents:\n  model: true\n")  # a boolean is no model id
    with pytest.raises(LC.ConfigError, match="agents.model: must be a non-empty string"):
        LC.load_config(repo)


@pytest.mark.parametrize("text", ["[null]", "[{harness: agy}, null]", "\n      -\n"])
def test_validation_an_empty_fallback_entry_is_refused_never_a_crash_later(
    repo: Path, text: str
) -> None:
    files(Path.home(), repo, setup=f"agents:\n  verifier:\n    fallback: {text}\n")
    with pytest.raises(LC.ConfigError, match=r"fallback\[\d\]: must be a map, not empty"):
        LC.load_config(repo)
    # what is handed a malformed list anyway (a caller's own dict) skips the entry, never raises
    got = {"harness": ("codex", "setup"), "model": (None, "harness"), "effort": (None, "harness")}
    got["fallback"] = ([None, {"harness": "agy", "model": "m-agy"}], "setup")
    assert LC.for_harness(got, "agy") == ("m-agy", None, "setup fallback")
    assert [c["harness"] for c in omnigent_agent.verifier_candidates(got)] == ["codex", "agy"]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (
            "agents:\n  verifier: {harness: gemini}\n",
            "'gemini' is not one of claude, claude-cloud, codex, agy",
        ),
        (
            "agents:\n  lead: {by_size: {XXL: {model: m}}}\n",
            "by_size.XXL: not one of XS, S, M, L, XL",
        ),
        ("agents:\n  autocompact: 50k\n", "is not a size from 100k to 1M"),
        ("setup: other.yml\n", "setup: is read only from <repo>/.agents/loop.local.yml"),
        ("cloud:\n  envs: {not-a-slug: e}\n", "not an owner/repo name"),
        ("agents: [a, b]\n", "agents: must be a map"),
        ("agents:\n  model: [unclosed\n", "not YAML"),
    ],
)
def test_validation_refuses_a_bad_value_naming_its_file_and_key(
    repo: Path, text: str, error: str
) -> None:
    files(Path.home(), repo, setup=text)
    with pytest.raises(LC.ConfigError, match=re.escape(error)) as refused:
        LC.load_config(repo)
    assert str(Path.home() / ".agents/loop.yml") in str(refused.value)


def test_validation_a_bad_file_fails_a_start_loudly_never_as_no_setting(tmp_path: Path) -> None:
    files(Path.home(), tmp_path, setup="agents:\n  model: [m]\n")
    with pytest.raises(omnigent_agent.Fail, match="agents.model: must be a non-empty string"):
        omnigent_agent.start(FakeOmnigent(), "codex", "t", "do X", tmp_path / "r.md", None, 0)


# ── roles and harness ───────────────────────────────────────────────────────────────────────────────────────────────


def test_roles_and_harness_autocompact_at_the_top_applies_to_every_role_and_narrows(
    repo: Path,
) -> None:
    files(Path.home(), repo, setup="agents:\n  autocompact: 300k\n")
    config = LC.load_config(repo)
    assert {r: LC.resolve(config, r)["autocompact"] for r in LC.ROLES} == dict.fromkeys(
        LC.ROLES, ("300k", "setup")
    )
    files(
        Path.home(),
        repo,
        setup="agents:\n  autocompact: 300k\n  worker: {autocompact: 150k}\n",
        repo="agents:\n  lead: {autocompact: 500k}\n",
    )
    config = LC.load_config(repo)
    assert LC.resolve(config, "worker")["autocompact"] == ("150k", "setup")
    assert LC.resolve(config, "lead")["autocompact"] == ("500k", "repo")
    assert LC.resolve(config, "helper")["autocompact"] == ("300k", "setup")


def test_roles_and_harness_a_lead_start_compacts_at_the_configured_size(
    tmp_path: Path, repo: Path
) -> None:
    files(
        Path.home(),
        repo,
        setup="agents:\n  autocompact: 300k\n",
        repo="agents:\n  lead: {autocompact: 400k}\n",
    )
    assert omnigent_agent.autocompact_args(str(repo)) == ["--autocompact", "400k"]
    files(Path.home(), repo, repo="agents: {}\n")
    assert omnigent_agent.autocompact_args(str(repo)) == ["--autocompact", "300k"]


@pytest.fixture
def created(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """`Omnigent.create` of a Claude session through its real body, the server faked: the launch args it sends."""
    bodies: list[dict] = []

    def call(self: object, method: str, path: str, body: dict | None = None) -> object:
        bodies.append(body or {})
        agents = [{"name": n, "id": a} for a, n in omnigent_agent.AGENTS.items()]
        return {
            "/v1/agents": agents,
            "/v1/agents?scope=user": [],
            "/v1/projects": {"data": []},
            "/v1/sessions": {"id": "s1"},
        }[path]

    monkeypatch.setattr(omnigent_agent.Omnigent, "call", call)
    monkeypatch.setattr(
        omnigent_agent.Omnigent, "__init__", lambda self: setattr(self, "host_id", "h")
    )
    monkeypatch.delenv("OMNIGENT_PERMISSION_MODE", raising=False)

    def create(workspace: Path, role: str | None = None, top_level: bool = False) -> list[str]:
        omnigent_agent.Omnigent().create(
            "claude", "t", workspace=str(workspace), role=role, top_level=top_level
        )
        return list(bodies[-1].get("terminal_launch_args") or [])

    return create


def compacts_at(args: list[str]) -> str | None:
    return args[args.index("--autocompact") + 1] if "--autocompact" in args else None


def test_roles_and_harness_every_claude_session_gets_its_roles_autocompact(
    repo: Path, created: Callable[..., list[str]], role_file: Callable[[str], str]
) -> None:
    worker, verifier = role_file("worker.md"), role_file("verifier.md")
    assert compacts_at(created(repo, top_level=True)) is None  # nothing set: the user's own window
    files(Path.home(), repo, setup="agents:\n  autocompact: 300k\n")
    assert compacts_at(created(repo, top_level=True)) == "300k"  # the lead
    assert compacts_at(created(repo, worker)) == "300k"
    assert compacts_at(created(repo, verifier)) == "300k"
    assert compacts_at(created(repo)) == "300k"  # a child with no role reads the top level
    files(
        Path.home(),
        repo,
        repo="agents:\n  worker: {autocompact: 150k}\n  verifier: {autocompact: 500k}\n",
    )
    assert compacts_at(created(repo, worker)) == "150k"
    assert compacts_at(created(repo, verifier)) == "500k"
    assert compacts_at(created(repo, top_level=True)) == "300k"


def test_roles_and_harness_each_fallback_pairs_its_harness_with_its_own_model(repo: Path) -> None:
    files(
        Path.home(),
        repo,
        setup=(
            "agents:\n  verifier:\n    harness: codex\n    model: m-codex\n    effort: high\n    fallback:\n"
            "      - {harness: agy, model: m-agy}\n      - {harness: claude, model: m-claude, effort: low}\n"
        ),
    )
    got = LC.resolve(LC.load_config(repo), "verifier")
    assert LC.for_harness(got, "codex") == ("m-codex", "high", "setup")
    assert LC.for_harness(got, "agy") == ("m-agy", None, "setup fallback")
    assert LC.for_harness(got, "claude") == ("m-claude", "low", "setup fallback")
    assert LC.for_harness(got, "claude-cloud") == (None, None, "harness")
    candidates = omnigent_agent.verifier_candidates(
        omnigent_agent.resolve(LC.load_config(repo), "verifier", dict)
    )
    assert [(c["harness"], c["model"], c["effort"]) for c in candidates] == [
        ("codex", "m-codex", "high"),
        ("agy", "m-agy", None),
        ("claude", "m-claude", "low"),
    ]


@pytest.mark.parametrize(
    ("harness", "agent"),
    [
        ("claude", "claude"),
        ("claude-cloud", "claude-cloud"),
        ("codex", "codex"),
        ("agy", "antigravity-native-ui"),
    ],
)
def test_roles_and_harness_auto_starts_the_agent_the_roles_harness_names(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role_file: Callable[[str], str],
    capsys: pytest.CaptureFixture[str],
    harness: str,
    agent: str,
) -> None:
    files(
        Path.home(),
        tmp_path,
        setup=f"agents:\n  harness: codex\n  worker: {{harness: {harness}}}\n",
    )
    og = FakeOmnigent()
    og.harnesses.update(
        {"antigravity-native-ui": "antigravity-native", "claude-cloud": "acp:claude-cloud"}
    )
    started: list[str] = []

    def stop() -> None:
        raise omnigent_agent.Fail("started")

    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setattr(
        omnigent_agent, "start", lambda og, agent, *a, **k: started.append(agent) or stop()
    )
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("do X\n- Budget: 40 tool calls\n")
    argv = ["start", "auto", "t", "b.md", str(tmp_path / "r.md"), "--role", role_file("worker.md")]
    omnigent_agent.main(argv)
    assert started[:1] == [agent]
    assert f"agent: {agent} (harness {harness}, from setup)" in capsys.readouterr().err


def test_roles_and_harness_auto_with_no_harness_set_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("do X\n")
    assert (
        omnigent_agent.main(["start", "auto", "t", "b.md", str(tmp_path / "r.md"), "--top-level"])
        == 1
    )
    assert "sets no agents.lead.harness" in capsys.readouterr().err and og.sessions == {}


def test_roles_and_harness_claude_cloud_run_takes_model_or_the_helpers_and_refuses_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[dict] = []
    monkeypatch.setattr(
        omnigent_agent,
        "run_head",
        lambda checkout, command, pr=0: (tmp_path, "b", "origin", "b", "h" * 40),
    )
    monkeypatch.setattr(omnigent_agent, "cloud_run_route", lambda *a: seen.append(a[-1]) or 0)
    run = lambda *argv: omnigent_agent.main(
        ["claude-cloud-run", "--checkout", str(tmp_path), *argv, "--", "true"]
    )
    assert (
        run() == omnigent_agent.CLOUD_RUN_FAILED and seen == []
    )  # no model anywhere: refused before anything moves
    err = capsys.readouterr().err
    assert "no model: pass --model, or set agents.helper.model" in err and "blocked_models" in err
    assert run("--model", "m-flag", "--effort", "low") == 0
    assert (seen[-1]["model"], seen[-1]["effort"]) == (("m-flag", "flag"), ("low", "flag"))
    files(Path.home(), tmp_path, setup="agents:\n  helper: {model: m-helper, effort: low}\n")
    assert run() == 0
    assert (seen[-1]["model"], seen[-1]["effort"]) == (("m-helper", "setup"), ("low", "setup"))


# ── cloud and reload ────────────────────────────────────────────────────────────────────────────────────────────────


def test_cloud_and_reload_the_repos_entry_beats_cloud_env_and_the_flag_beats_both(
    repo: Path,
) -> None:
    files(Path.home(), repo, setup="cloud:\n  env: env-any\n  envs: {acme/widget: env-widget}\n")
    config = LC.load_config(repo)
    assert LC.cloud_env(config, "acme/widget")[0] == "env-widget"
    assert LC.cloud_env(config, "acme/other")[0] == "env-any"
    files(Path.home(), repo, repo="cloud:\n  env: env-repo\n")
    assert (
        LC.cloud_env(LC.load_config(repo), "acme/widget")[0] == "env-repo"
    )  # a higher layer's env wins
    assert LC.cloud_env(LC.load_config(repo, flags={"env": "env-flag"}), "acme/widget") == (
        "env-flag",
        "flag (cloud.env)",
    )


def test_cloud_and_reload_no_environment_configured_fails_closed_and_a_stale_pin_is_not_read(
    repo: Path,
) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/acme/widget.git"],
        check=True,
    )
    (repo / ".claude").mkdir()
    (repo / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_stale"}}'
    )
    assert LC.cloud_env(LC.load_config(repo), "acme/widget") == ("", "")
    with pytest.raises(omnigent_agent.Fail, match="names no cloud environment") as refused:
        omnigent_agent.cloud_target(repo)
    assert "Default" not in str(refused.value)
    files(Path.home(), repo, setup="cloud:\n  envs: {acme/widget: env_conf}\n")
    assert omnigent_agent.cloud_target(repo)["cloud_environment_id"] == "env_conf"


def test_cloud_and_reload_watched_files_are_the_setups_two() -> None:
    assert LC.watched_files() == [
        Path.home() / ".agents/loop.yml",
        Path.home() / ".agents/loop.local.yml",
    ]


def reload_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new: str) -> list:
    """Supervise with a setup loop.yml that gets `new` after the first poll: the execs."""
    script = tmp_path / "omnigent_agent.py"
    script.write_text("x = 1\n")
    values = tmp_path / "cos.yml"
    values.write_text("direct_idle_minutes: 10\n")
    monkeypatch.setenv("COS_VALUES", str(values))
    setup = Path.home() / ".agents" / "loop.yml"
    setup.parent.mkdir(exist_ok=True)
    setup.write_text("agents:\n  helper: {model: m-a}\n")
    registry = following(tmp_path)
    execs: list[list[str]] = []

    def execv(path: str, argv: list[str]) -> None:
        execs.append(argv)
        raise Stop

    def edit(poll: int) -> None:
        if poll == 1:
            setup.write_text(new)
            os.utime(setup, ns=(10**18, 10**18))

    monkeypatch.setattr(omnigent_agent.os, "execv", execv)
    monkeypatch.setattr(omnigent_agent.sys, "argv", ["agent.py", "supervise", "--registry", "r"])
    supervised(Lead(told("brief", 60)), registry, monkeypatch, 7, edit, console=True, script=script)
    return execs


def test_cloud_and_reload_the_supervisor_restarts_when_the_setups_loop_yml_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    execs = reload_run(tmp_path, monkeypatch, "agents:\n  helper: {model: m-b}\n")
    assert execs == [
        [sys.executable, str(tmp_path / "omnigent_agent.py"), "supervise", "--registry", "r"]
    ]
    assert f"restarting: {Path.home() / '.agents/loop.yml'} changed" in capsys.readouterr().out


def test_cloud_and_reload_an_invalid_loop_yml_keeps_the_running_supervisor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert reload_run(tmp_path, monkeypatch, "agents:\n  helper: {harness: gemini}\n") == []
    err = capsys.readouterr().err
    assert err.count("loop.yml changed but does not load") == 1 and "'gemini' is not one of" in err


def test_cloud_and_reload_export_keeps_the_setup_and_drops_host_keys_and_secrets(
    tmp_path: Path, repo: Path
) -> None:
    home = tmp_path / "home"
    token = "ghp_" + "a" * 36
    files(
        home,
        repo,
        setup=f"agents:\n  verifier: {{model: m-v, session: {token}}}\ncloud:\n  env: env-x\n",
        machine="agents:\n  model: m-this-machine\nhost: {name: here, capabilities: [os:linux]}\n",
        checkout="agents:\n  model: m-this-checkout\n",
    )
    done = cli("export", "--repo", str(repo), home=home)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("# loop_config.py export of")
    assert "m-v" in done.stdout and "env-x" in done.stdout
    for absent in (token, "here", "m-this-machine", "m-this-checkout"):
        assert absent not in done.stdout
    assert (
        "left out of the export: agents.verifier.session" in done.stderr
    )  # host: is this machine's
    # what it exports is a valid setup file: a VM reads it back as its ~/.agents/loop.yml
    vm = tmp_path / "vm"
    files(vm, repo, setup=done.stdout)
    assert cli("check", "--repo", str(repo), home=vm).returncode == 0


# ── the launcher's own flags: --setup, --harness, --env ─────────────────────────────────────────────────────────────


@pytest.fixture
def launch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict]:
    """`main([cmd, agent, ...flags])` with the session start stubbed: what the start was handed, and what the loop
    config resolved for a worker as the start ran (so a flag that reaches the config read shows)."""
    import test_omnigent_cloud_direct_3432 as direct

    monkeypatch.setattr(
        omnigent_agent, "SETUP_FLAG", [""]
    )  # main sets it; put it back after the test
    root = direct.checkout(tmp_path)
    og = direct.posting()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda *a: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))
    monkeypatch.chdir(root)
    (root / "b.md").write_text("do X\n- Budget: 40 tool calls\n")
    seen: dict = {}

    def start(og: object, agent: str, *a: object, **k: object) -> None:
        config = omnigent_agent.agent_config(str(root))
        seen.update(
            agent=agent,
            cloud=k.get("cloud_body"),
            model=omnigent_agent.resolve(config, "worker", dict)["model"],
        )
        raise omnigent_agent.Fail("started")

    monkeypatch.setattr(omnigent_agent, "start", start)

    def run(cmd: str, agent: str, *flags: str) -> dict:
        seen.clear()
        omnigent_agent.main([cmd, agent, "t", "b.md", str(root / "tmp" / "r.md"), *flags])
        return dict(seen)

    return run


@pytest.mark.parametrize("cmd", ["start", "run"])
def test_precedence_the_setup_flag_replaces_the_setup_file_on_start_and_run(
    tmp_path: Path, launch: Callable[..., dict], cmd: str
) -> None:
    files(Path.home(), tmp_path, setup="agents:\n  worker: {model: m-home}\n")
    other = tmp_path / "work.yml"
    other.write_text("agents:\n  worker: {model: m-work}\n")
    assert launch(cmd, "codex")["model"] == ("m-home", "setup")
    assert launch(cmd, "codex", "--setup", str(other))["model"] == ("m-work", "setup")
    twin = (
        tmp_path / "twin.yml"
    )  # another setup file of the same mtime: never the first one's cached read
    twin.write_text("agents:\n  worker: {model: m-twin}\n")
    os.utime(twin, ns=(other.stat().st_mtime_ns, other.stat().st_mtime_ns))
    assert launch(cmd, "codex", "--setup", str(twin))["model"] == ("m-twin", "setup")


@pytest.mark.parametrize("cmd", ["start", "run"])
def test_roles_and_harness_the_harness_flag_beats_the_config_and_the_positional_agent(
    tmp_path: Path, launch: Callable[..., dict], capsys: pytest.CaptureFixture[str], cmd: str
) -> None:
    files(Path.home(), tmp_path, setup="agents:\n  harness: codex\n")
    assert launch(cmd, "auto")["agent"] == "codex"
    assert launch(cmd, "auto", "--harness", "claude")["agent"] == "claude"
    assert "agent: claude (harness claude, from flag)" in capsys.readouterr().err
    assert launch(cmd, "codex", "--harness", "agy")["agent"] == "antigravity-native-ui"


def test_roles_and_harness_a_verifiers_harness_flag_is_the_candidate_it_runs(
    tmp_path: Path,
    launch: Callable[..., dict],
    role_file: Callable[[str], str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    files(Path.home(), tmp_path, setup="agents:\n  verifier: {harness: codex}\n")
    role = ["--role", role_file("verifier.md")]
    assert launch("start", "codex", *role)["agent"] == "codex"  # the config's harness
    assert launch("start", "codex", *role, "--harness", "claude")["agent"] == "claude"
    # no verifier entry: the default candidates, Codex first
    files(Path.home(), tmp_path, setup="cloud: {env: e}\n")
    assert launch("start", "codex", *role)["agent"] == "codex"
    capsys.readouterr()
    assert launch("start", "codex", *role, "--harness", "claude")["agent"] == "claude"
    assert (
        "verifier harness: claude (from flag)" in capsys.readouterr().err
    )  # the flag's harness, not the agent's


@pytest.mark.parametrize("cmd", ["start", "run"])
def test_cloud_and_reload_the_env_flag_beats_cloud_env_on_start_and_run(
    tmp_path: Path, launch: Callable[..., dict], cmd: str
) -> None:
    files(Path.home(), tmp_path, setup="cloud:\n  env: env_conf\n")
    assert launch(cmd, "claude-cloud")["cloud"]["cloud_environment_id"] == "env_conf"
    for flag in ("--env", "--cloud-env"):
        assert (
            launch(cmd, "claude-cloud", flag, "env_flag")["cloud"]["cloud_environment_id"]
            == "env_flag"
        )


def test_cloud_and_reload_claude_cloud_run_takes_env_and_setup_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "SETUP_FLAG", [""])
    seen: list[tuple] = []
    monkeypatch.setattr(
        omnigent_agent,
        "run_head",
        lambda checkout, command, pr=0: (tmp_path, "b", "origin", "b", "h" * 40),
    )
    monkeypatch.setattr(omnigent_agent, "cloud_run_route", lambda *a: seen.append(a) or 0)
    files(
        Path.home(), tmp_path, setup="agents:\n  helper: {model: m-home}\ncloud:\n  env: env_conf\n"
    )
    other = tmp_path / "work.yml"
    other.write_text("agents:\n  helper: {model: m-work}\n")
    argv = [
        "claude-cloud-run",
        "--checkout",
        str(tmp_path),
        "--env",
        "env_flag",
        "--setup",
        str(other),
        "--",
        "true",
    ]
    assert omnigent_agent.main(argv) == 0
    assert seen[-1][-2] == "env_flag" and seen[-1][-1]["model"] == ("m-work", "setup")


def test_cloud_and_reload_export_keeps_long_model_ids_and_drops_raw_tokens(repo: Path) -> None:
    kept = {
        "model": "anthropic/claude-opus-4-5-20251101",
        "effort": "claude-opus-4-5-20251101-thinking",
        "tools": "a-model-id-of-forty-or-more-characters-v2-0-1",
        "session": "meta-llama/Llama-3-70B-Instruct-Turbo-Free-v2",  # mixed case and digits, with hyphens
    }
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.c2lnbmF0dXJl"  # pragma: allowlist secret
    raw = "Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4zAb7dEf0hIj"  # 42 characters, mixed case and digits, no hyphen  # pragma: allowlist secret
    aws = "AKIA" + "ABCDEFGHIJ012345"
    files(
        Path.home(),
        repo,
        setup=(
            f"agents:\n  verifier: {{model: {kept['model']}, effort: {kept['effort']}, tools: {kept['tools']},"
            f" session: {kept['session']}}}\n"
            f"  worker: {{model: {jwt}, effort: {raw}, session: {aws}}}\n"
        ),
    )
    text, dropped = LC.export(LC.load_config(repo))
    for value in kept.values():
        assert value in text
    for secret in (jwt, raw, aws):
        assert secret not in text
    assert dropped == ["agents.worker.model", "agents.worker.effort", "agents.worker.session"]
    assert not LC.looks_secret("a" * 50) and not LC.looks_secret(
        "0123456789" * 5
    )  # one character class only


# ── no literal model ────────────────────────────────────────────────────────────────────────────────────────────────


def test_no_literal_model_id_in_a_skills_scripts() -> None:
    ids = re.compile(r"gpt-[0-9]|claude-(opus|sonnet|haiku|fable)|OMNIGENT_(MODEL|EFFORT|SMALL)")
    found = [
        f"{path.relative_to(SKILLS)}:{n}"
        for path in SKILLS.glob("[!.]*/skills/*/scripts/*.py")
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if ids.search(line) and not line.lstrip().startswith("#")
    ]
    assert found == [], "model ids live in loop.yml, never in a skill's scripts"
    assert LC.DEFAULTS == {}  # the defaults layer names no model


def test_no_literal_model_the_resolver_reads_no_environment_variable() -> None:
    assert not re.search(r"os\.environ|getenv", SCRIPT.read_text())


def test_no_literal_model_the_acceptance_script_runs_test_env_reads_whole() -> None:
    """A `-k` selection applies to every path of its run: one that names test_env_reads.py would deselect it (#4037)."""
    script = SKILLS / "acceptance" / "4037" / "01-loop-config.sh"
    runs = [line for line in script.read_text().splitlines() if line.startswith("uv run pytest")]
    assert any(line.endswith("tests/test_env_reads.py") for line in runs)
    assert not [line for line in runs if "test_env_reads.py" in line and " -k " in line]


# ── .gatekeeper.yml's land.auto_land (#4256) ────────────────────────────────────────────────────────────────────────

BLANK_AUTO_LAND = ("auto_land:", "auto_land: ~", "auto_land: null")


def test_validation_auto_land_is_a_known_boolean_land_key() -> None:
    """The gatekeeper's `land.auto_land` (#4200) passes this schema; a non-boolean is refused naming the file and key."""
    assert LC.validate_gatekeeper({"land": {"auto_land": True}}, ".gatekeeper.yml") == {
        "land": {"auto_land": True}
    }
    assert LC.validate_gatekeeper({"land": {}}, ".gatekeeper.yml") == {"land": {}}
    with pytest.raises(LC.ConfigError, match=r"\.gatekeeper\.yml: land\.auto_land"):
        LC.validate_gatekeeper({"land": {"auto_land": "yes"}}, ".gatekeeper.yml")


@pytest.mark.parametrize("line", BLANK_AUTO_LAND)
def test_validation_auto_land_blank_is_refused_as_the_gatekeeper_refuses_it(line: str) -> None:
    """A blank `auto_land:` is no setting for the operational files, but the gatekeeper cannot load it."""
    data = LC.parse(f"land:\n  {line}\n", ".gatekeeper.yml")
    with pytest.raises(LC.ConfigError, match=r"land\.auto_land: must be true or false, not empty"):
        LC.validate_gatekeeper(data, ".gatekeeper.yml")


@pytest.mark.slow  # runs `loop_config.py check` as a subprocess through uv, as pre-commit does: real checkout discovery, stderr and exit codes
def test_validation_auto_land_check_accepts_true_and_refuses_a_string_and_a_blank(
    repo: Path, tmp_path: Path
) -> None:
    """`loop_config.py check`, as pre-commit runs it, reads the checkout's .gatekeeper.yml."""
    home = tmp_path / "home"
    home.mkdir()
    policy = repo / ".gatekeeper.yml"
    for text, code in (
        ("land:\n  auto_land: true\n", 0),
        ("land:\n  needs: [env:x]\n", 0),
        ('land:\n  auto_land: "yes"\n', 1),
        *((f"land:\n  {line}\n", 1) for line in BLANK_AUTO_LAND),
    ):
        policy.write_text(text)
        run = cli("check", home=home, cwd=repo)
        assert run.returncode == code, (text, run.stderr)
        if code:
            assert "land.auto_land" in run.stderr, text


def test_validation_verifier_cross_family_is_known_and_refuses_both_spellings() -> None:
    """`verifier.cross_family` (#4550) passes the schema, the legacy `same_family: allow` too; both set, or a wrong value, is refused."""
    for given in (
        {"cross_family": "preferred"},
        {"cross_family": "required"},
        {"same_family": "allow"},
    ):
        assert LC.validate_gatekeeper({"verifier": given}, ".gatekeeper.yml") == {"verifier": given}
    with pytest.raises(LC.ConfigError, match=r"both `cross_family`"):
        LC.validate_gatekeeper(
            {"verifier": {"cross_family": "preferred", "same_family": "never"}}, ".gatekeeper.yml"
        )
    with pytest.raises(LC.ConfigError, match=r"verifier\.cross_family"):
        LC.validate_gatekeeper({"verifier": {"cross_family": "never"}}, ".gatekeeper.yml")


def test_cross_family_preferred_is_a_developer_loop_yml_choice_4632(tmp_path: Path) -> None:
    """`agents.verifier.cross_family` validates in a loop.yml, the highest layer wins, and unset is no preference."""
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True)
    (home / ".agents" / "loop.yml").write_text(
        "agents:\n  verifier:\n    cross_family: preferred\n"
    )
    assert LC.prefers_cross_family(LC.load_config(None, home=home))
    (home / ".agents" / "loop.local.yml").write_text(
        "agents:\n  verifier:\n    cross_family: off\n"
    )
    assert not LC.prefers_cross_family(LC.load_config(None, home=home))
    assert not LC.prefers_cross_family(LC.load_config(None, home=tmp_path / "none"))
    (home / ".agents" / "loop.local.yml").write_text(
        "agents:\n  verifier:\n    cross_family: required\n"
    )
    with pytest.raises(LC.ConfigError):
        LC.load_config(None, home=home)
