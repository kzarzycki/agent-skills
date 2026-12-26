import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from approvals_harness import unborn_dir


@pytest.fixture(autouse=True)
def no_origin_reads(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reads the checkout's origin, since a real read can hang to the 60 s timeout on a slow
    network and makes a test's result depend on the checkout it runs in (#2384):
    - `remote_holds_branch` is a claude-cloud start's real `ls-remote` (#4511): every branch is held. A module that
      tests the check sets `READS_CLOUD_REF_REMOTE = True`.
    - `far_mac_sample`: never a real ssh (#4857).
    - `pack_behind`: never reads the developer's checkout upstream state (#4825).
    - `unhanded_work`, the archive guard, lists a repository's comments and PRs (#5039): a session holds nothing. A
      module that tests the guard sets `READS_OPEN_WORK = True`.
    It lives here, not in test_omnigent_agent.py, because an autouse fixture applies only to the module that defines
    or imports it."""
    agent = sys.modules.get("omnigent_agent")
    if agent is None:
        return
    monkeypatch.setattr(agent, "far_mac_sample", lambda name: None)  # never a real ssh (#4857)
    monkeypatch.setattr(
        agent, "pack_behind", lambda *_: None
    )  # never read the real checkout (#4825)
    if not getattr(request.module, "READS_OPEN_WORK", False):
        monkeypatch.setattr(agent, "unhanded_work", lambda *_: [])
    if not getattr(request.module, "READS_CLOUD_REF_REMOTE", False):
        # a claude-cloud start's ref check is a real `ls-remote` of the checkout's origin (#4511): the tests'
        # origins are unreachable URLs, so the remote holds every branch. A module that tests it sets the flag.
        monkeypatch.setattr(agent, "remote_holds_branch", lambda *_: (True, ""))


LOOP_LOGIN = "loop-bot"  # the account the tests' gatekeeper says runs the loop


@pytest.fixture(autouse=True)
def loop_account(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gatekeeper's ``viewer`` (the account running the loop) is ``LOOP_LOGIN``, since no test reaches GitHub. A test of another account patches ``viewer`` over it."""
    agent = sys.modules.get("omnigent_agent")
    if agent is None:
        return
    try:
        gk = agent.gatekeeper_module("the tests")
    except agent.Fail:
        return
    monkeypatch.setattr(gk, "viewer", lambda: LOOP_LOGIN)


def write_harness_configs(home: Path) -> None:
    (home / ".codex").mkdir()
    (home / ".codex/config.toml").write_text('model_reasoning_effort = "medium"\n')
    (home / ".claude").mkdir()
    (home / ".claude/settings.json").write_text('{"effortLevel": "high"}')


@pytest.fixture(scope="session")
def seed_home(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """The home every omnigent test starts in, built once per worker and read-only: a Codex config at medium effort
    and Claude Code settings at high (a verifier start is refused without a resolvable effort). A test that writes
    under HOME sets `WRITES_HOME` in its module; any other write fails loudly instead of reaching the next test (#4748)."""
    home = tmp_path_factory.mktemp("seed-home")
    write_harness_configs(home)
    folders = (home, home / ".codex", home / ".claude")
    for path in (home / ".codex/config.toml", home / ".claude/settings.json"):
        path.chmod(0o444)
    for folder in folders[::-1]:
        folder.chmod(0o555)
    yield home
    for folder in folders:
        folder.chmod(0o755)


@pytest.fixture(autouse=True)
def harness_config_home(
    request: pytest.FixtureRequest,
    seed_home: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The effort a session signs with comes from the harness's own config when a start names none (#2838), so a
    test must not read the developer's: HOME is the read-only seed_home and the effort variables are unset. The XDG
    folders are a test's own, made on its first write. A module that writes under HOME (a loop.yml, a trust file)
    sets `WRITES_HOME = True` and gets a copy of its own per test."""
    for var in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "CLAUDE_EFFORT", "CLAUDE_CODE_EFFORT_LEVEL"):
        monkeypatch.delenv(var, raising=False)
    # nor message the session the suite runs in: `--notify` with no $LOOP_NOTIFY relays to it (#3872)
    for var in ("LOOP_NOTIFY", "OMNIGENT_SESSION_ID", "OMNIGENT_TERMINAL_LAUNCH_SESSION_ID"):
        monkeypatch.delenv(var, raising=False)
    if getattr(request.module, "WRITES_HOME", False):
        home = tmp_path_factory.mktemp("home")
        write_harness_configs(home)
        monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
        monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    else:
        home = seed_home
        monkeypatch.setenv("XDG_CONFIG_HOME", str(unborn_dir(tmp_path_factory, "config")))
        monkeypatch.setenv("XDG_CACHE_HOME", str(unborn_dir(tmp_path_factory, "cache")))
    monkeypatch.setenv("HOME", str(home))


@pytest.fixture(autouse=True)
def harness_list(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A start is refused on a harness `harnesses:` leaves out (#5009), and with no list on any but the invoking one,
    which a test run may have none of. The driver's tests start all three, so their developer lists all three, in the
    lowest layer, which any file a test writes beats. A module that tests the list sets `READS_HARNESSES = True`."""
    agent = sys.modules.get("omnigent_agent")
    if agent is not None and not getattr(request.module, "READS_HARNESSES", False):
        monkeypatch.setattr(
            agent.LOOP_CONFIG, "DEFAULTS", {"harnesses": ["codex", "agy", "claude"]}
        )


@pytest.fixture(autouse=True)
def fresh_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with no bucket known empty, since it is module state kept for the process: one test's empty
    bucket would hold another's reads."""
    agent = sys.modules.get("omnigent_agent")
    if agent is not None:
        monkeypatch.setattr(agent, "DRY", {})


@pytest.fixture(autouse=True)
def fresh_configs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with no loop config read, since `agent_config` keeps each for the process by workspace and
    host: a far host's `/srv/repo` read in one test would be another's, whose files differ."""
    agent = sys.modules.get("omnigent_agent")
    if agent is not None:
        monkeypatch.setattr(agent, "_CONFIGS", {})
