import sys

import pytest


@pytest.fixture(autouse=True)
def no_origin_reads(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No supervisor test reads the checkout's origin, since a real read can hang to the 60 s timeout on a slow
    network and makes a test's result depend on the checkout it runs in (#2384):
    - `read_loop_events` is a real `ls-remote` and fetch, which also moves the tests' clocks (#1377): it reads none.
      A module that reads a real bare remote sets `READS_LOOP_EVENTS = True`.
    - `lead_emit` writes the lead's event on its branch (a real `ls-remote` and push): it writes none. A module that
      tests the writer sets `WRITES_LEAD_EVENTS = True`.
    - `remote_holds_branch` is a claude-cloud start's real `ls-remote` (#4511): every branch is held. A module that
      tests the check sets `READS_CLOUD_REF_REMOTE = True`.
    - `login_watch` runs the real `omnigent login-status` CLI against a supervised fleet's `base`, which is slow and
      reads the host's logins: it does nothing. A module that tests the watch sets `WATCHES_LOGIN = True`.
    It lives here, not in test_omnigent_agent.py, because an autouse fixture applies only to the module that defines
    or imports it."""
    agent = sys.modules.get("omnigent_agent")
    if agent is None:
        return
    if not getattr(request.module, "READS_LOOP_EVENTS", False):
        monkeypatch.setattr(agent, "read_loop_events", lambda cwd=None: None)
    if not getattr(request.module, "WRITES_LEAD_EVENTS", False):
        # `wait-on` and the `end-on` lines write the lead's event on its branch: a real `ls-remote` and push (#1386)
        monkeypatch.setattr(agent, "lead_emit", lambda *_, **__: None)
    if not getattr(request.module, "WATCHES_LOGIN", False):
        monkeypatch.setattr(agent, "login_watch", lambda *_, **__: None)
    if not getattr(request.module, "READS_CLOUD_REF_REMOTE", False):
        # a claude-cloud start's ref check is a real `ls-remote` of the checkout's origin (#4511): the tests'
        # origins are unreachable URLs, so the remote holds every branch. A module that tests it sets the flag.
        monkeypatch.setattr(agent, "remote_holds_branch", lambda *_: (True, ""))


LOOP_LOGIN = "loop-bot"  # the account the tests' gatekeeper says runs the loop


@pytest.fixture(autouse=True)
def loop_account(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gatekeeper's ``viewer`` (the account running the loop) is ``LOOP_LOGIN``, since no test reaches GitHub and
    the PR-stall watch raises nothing without it (#3868). A test of another account patches ``viewer`` over it."""
    agent = sys.modules.get("omnigent_agent")
    if agent is None:
        return
    try:
        gk = agent.gatekeeper_module("the tests")
    except agent.Fail:
        return
    monkeypatch.setattr(gk, "viewer", lambda: LOOP_LOGIN)


@pytest.fixture(autouse=True)
def harness_config_home(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The effort a session signs with comes from the harness's own config when a start names none (#2838), so a
    test must not read the developer's: HOME is a folder holding a Codex config at medium effort and
    Claude Code settings at high (a verifier start is refused without a resolvable effort), and the effort variables are unset."""
    for var in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "CLAUDE_EFFORT", "CLAUDE_CODE_EFFORT_LEVEL"):
        monkeypatch.delenv(var, raising=False)
    # nor message the session the suite runs in: `--notify` with no $LOOP_NOTIFY relays to it (#3872)
    for var in ("LOOP_NOTIFY", "OMNIGENT_SESSION_ID", "OMNIGENT_TERMINAL_LAUNCH_SESSION_ID"):
        monkeypatch.delenv(var, raising=False)
    home = tmp_path_factory.mktemp("home")
    (home / ".codex").mkdir()
    (home / ".codex/config.toml").write_text('model_reasoning_effort = "medium"\n')
    (home / ".claude").mkdir()
    (home / ".claude/settings.json").write_text('{"effortLevel": "high"}')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))


@pytest.fixture(autouse=True)
def fresh_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with no GraphQL bucket read and no bucket known empty, since both are module state the
    supervisor keeps for the process: one test's empty bucket would hold another's reads."""
    agent = sys.modules.get("omnigent_agent")
    if agent is not None:
        monkeypatch.setattr(agent, "DRY", {})
        monkeypatch.setattr(agent, "GRAPHQL_QUOTA", {"remaining": 0, "limit": 0})


@pytest.fixture(autouse=True)
def fresh_configs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each test starts with no loop config read, since `agent_config` keeps each for the process by workspace and
    host: a far host's `/srv/repo` read in one test would be another's, whose files differ."""
    agent = sys.modules.get("omnigent_agent")
    if agent is not None:
        monkeypatch.setattr(agent, "_CONFIGS", {})


@pytest.fixture(autouse=True)
def lead_start_needs_no_heartbeat(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`start --top-level --role lead` refuses when no supervisor's heartbeat is fresh (#4263); a test that starts a lead
    runs no supervisor, so the check finds one. A module that tests the check sets `CHECKS_HEARTBEAT = True`."""
    agent = sys.modules.get("omnigent_agent")
    if agent is None or getattr(request.module, "CHECKS_HEARTBEAT", False):
        return
    monkeypatch.setattr(agent, "heartbeat_problem", lambda *_, **__: None)
