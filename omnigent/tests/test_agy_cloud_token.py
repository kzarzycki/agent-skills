"""scripts/agy_cloud_token.py: the host refresher keeps one agy bearer secret per Google host in each Claude cloud
environment that opts in to agy proxy auth, refreshes the host's agy login first when it is near expiry, and never
prints, passes on a command line or pushes a stale token, against test_claude_cloud's network-secret fake (#4655)."""

from __future__ import annotations

import http.server
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import yaml
from test_claude_cloud import World, git, make_repo

SCRIPT = Path(__file__).resolve().parents[1] / "skills/omnigent-agents/scripts/agy_cloud_token.py"
spec = importlib.util.spec_from_file_location("agy_cloud_token", SCRIPT)
assert spec and spec.loader
act = importlib.util.module_from_spec(spec)
spec.loader.exec_module(act)

TOKEN = "ya29.a0" + "Host" * 10 + "AccessTail"
NEW = "ya29.a0" + "Next" * 10 + "RefreshedTail"
REFRESH = "1//0g" + "Refresh" * 6
HOSTS = act.ENVS.AGY_SECRET_HOSTS
NOW = 1_800_000_000.0


# a test that runs the fake agy (a Python process) to refresh the login
SPAWNS_AGY = pytest.mark.slow  # spawns the fake `agy models`, a process of its own


def rfc3339(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def write_login(home: Path, token: str, left: float, now: float = NOW) -> Path:
    path = home / act.LOGIN
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(login_of(token, rfc3339(now + left))))
    path.chmod(0o600)
    return path


def login_of(token: str, expiry: str | None) -> dict:
    """An agy login in the shape agy writes: its auth method, the account and Go's oauth2 token object."""
    inner = {
        "access_token": token,
        "expires_in": 3599,
        "refresh_token": REFRESH,
        "token_type": "Bearer",
    }
    if expiry is not None:
        inner["expiry"] = expiry
    return {"auth_method": "consumer", "id_token_email": "owner@example.com", "token": inner}


# agy's refresh: an expired login gets a new access token, an hour long, and agy logs its argv and environment
FAKE_AGY = """#!/usr/bin/env python3
import json, os, sys, time
from datetime import datetime
log = os.environ["FAKE_LOG"]
with open(log + "/agy-argv", "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "file_storage": os.environ.get("AGY_CLI_FORCE_FILE_TOKEN_STORAGE")}) + "\\n")
path = os.path.join(os.environ["HOME"], ".gemini/antigravity-cli/antigravity-oauth-token")
login = json.load(open(path))
now = float(os.environ.get("FAKE_NOW") or time.time())
if os.environ.get("FAKE_AGY_FAIL"):
    print("refresh failed: invalid_grant", file=sys.stderr)
    sys.exit(1)
token = login["token"]
if datetime.fromisoformat(token["expiry"]).timestamp() <= now:
    token["access_token"] = os.environ["FAKE_NEW_TOKEN"]
    lives = float(os.environ.get("FAKE_NEW_LIVES") or 3600)
    token["expiry"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + lives))
    token["expires_in"] = int(lives)
    json.dump(login, open(path, "w"))
print("gemini-3-pro")
"""


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, repos: Path) -> World:
    TEMPLATE[:] = [repos]
    w = World()
    monkeypatch.setattr(act.ENVS, "call", w.call)
    monkeypatch.setattr(act.ENVS, "headers", lambda *a, **k: {"Authorization": "Bearer login"})
    w.envs = {
        "env_a": {"name": "alpha", "description": "", "config": {}},
        "env_b": {"name": "beta", "description": "", "config": {}},
        "env_x": {"name": "other", "description": "", "config": {}},
    }
    # an environment that has not opted in keeps whatever it holds
    w.creds = [{"id": "keep", "host": HOSTS[0], "environment_id": "env_x", "value": "theirs"}]
    home = tmp_path / "home"
    (home / ".local/bin").mkdir(parents=True)
    agy = home / ".local/bin/agy"
    agy.write_text(FAKE_AGY)
    agy.chmod(stat.S_IRWXU)
    log = tmp_path / "log"
    log.mkdir()
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("HOME", str(home))  # no machine loop.yml names an environment
    monkeypatch.setenv("FAKE_NOW", str(NOW))
    monkeypatch.setenv("FAKE_NEW_TOKEN", NEW)
    monkeypatch.delenv("FAKE_AGY_FAIL", raising=False)
    w.home, w.log = home, log  # type: ignore[attr-defined]
    return w


TEMPLATE: list[Path] = []  # the session's fixture checkouts, built once (`repos`)


@pytest.fixture(scope="session")
def repos(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The fixture checkouts, made once per session and copied into each test (`checkouts`): two that opt in (alpha,
    beta), two that don't (x, y), and g, whose committed loop config names the environment gamma."""
    base = tmp_path_factory.mktemp("agy-repos")
    make_repo(base, {"name": "alpha", "agy_proxy_auth": True}, name="a")
    make_repo(base, {"name": "beta", "agy_proxy_auth": True}, name="b")
    make_repo(base, {"name": "other"}, name="x")
    make_repo(base, {"name": "other", "agy_proxy_auth": False}, name="y")
    g = make_repo(base, {"name": "alpha", "agy_proxy_auth": True}, name="g")
    (g / ".agents/loop.yml").write_text("cloud:\n  env: gamma\n")
    git("add", "-A", cwd=g)
    git("commit", "-q", "-m", "cloud env", cwd=g)
    return base


def copy_of(tmp_path: Path) -> Path:
    here = tmp_path / "repos"
    if not here.exists():
        shutil.copytree(TEMPLATE[0], here, symlinks=True)
    return here


def checkouts(tmp_path: Path) -> list[str]:
    here = copy_of(tmp_path)
    return [str(here / name) for name in ("a", "b", "x", "y")]


def run_refresh(world: World, paths: list[str], ran: list | None = None) -> int:
    def run(*cmd, **kw):
        if ran is not None:
            ran.append(cmd)
        return act.CC._run(*cmd, **kw)

    return act.refresh(paths, run=run, home=world.home, clock=lambda: NOW)  # type: ignore[attr-defined]


def secrets_of(world: World, env: str) -> dict[str, list[str]]:
    return {
        h: [c["value"] for c in world.creds if c["host"] == h and c.get("environment_id") == env]
        for h in HOSTS
    }


def assert_hidden(text: str, *tokens: str) -> None:
    for token in tokens:
        assert token not in text and token[-12:] not in text


def test_two_runs_leave_one_secret_per_host_per_opted_in_environment_and_touch_no_other(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    write_login(world.home, TOKEN, left=3000)  # type: ignore[attr-defined]
    paths = checkouts(tmp_path)
    ran: list = []
    assert run_refresh(world, paths, ran) == 0
    assert run_refresh(world, paths, ran) == 0
    for env in ("env_a", "env_b"):
        assert secrets_of(world, env) == {h: [TOKEN] for h in HOSTS}
    # the environment that did not opt in: no request names it, and its secret stays
    assert not [p for _, p, _ in world.requests if "env_x" in p]
    assert not [b for _, _, b in world.requests if b and b.get("environment_id") == "env_x"]
    assert [c for c in world.creds if c["environment_id"] == "env_x"] == [
        {"id": "keep", "host": HOSTS[0], "environment_id": "env_x", "value": "theirs"}
    ]
    out = capfd.readouterr()
    assert out.out.count("alpha (env_a): agy secrets set on") == 2
    assert out.out.count("does not opt in to agy proxy auth: skipped") == 4
    assert_hidden(out.out + out.err, TOKEN, REFRESH)
    # a fresh login is pushed as it is: agy never runs, and no command line holds the token
    assert not (world.log / "agy-argv").exists()  # type: ignore[attr-defined]
    assert_hidden(json.dumps(ran), TOKEN, REFRESH)


@SPAWNS_AGY  # spawns the fake `agy models`
def test_a_login_near_expiry_is_refreshed_through_agy_and_the_new_token_is_pushed(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    login = write_login(world.home, TOKEN, left=20 * 60)  # type: ignore[attr-defined]
    paths = checkouts(tmp_path)[:1]
    ran: list = []
    assert run_refresh(world, paths, ran) == 0
    assert secrets_of(world, "env_a") == {h: [NEW] for h in HOSTS}
    assert all(TOKEN != c["value"] for c in world.creds)
    agy = [json.loads(x) for x in (world.log / "agy-argv").read_text().splitlines()]  # type: ignore[attr-defined]
    assert agy == [{"argv": ["models"], "file_storage": "1"}]
    stored = json.loads(login.read_text())
    assert stored["token"]["access_token"] == NEW and stored["token"]["refresh_token"] == REFRESH
    assert stored["auth_method"] == "consumer"
    assert login.stat().st_mode & 0o777 == 0o600
    out = capfd.readouterr()
    assert "token valid 60 min" in out.out
    assert_hidden(out.out + out.err + json.dumps(ran), TOKEN, NEW, REFRESH)


@pytest.mark.parametrize(
    ("case", "line"),
    [
        pytest.param(
            "refresh fails", "did not refresh (`agy models` exited 1, 5 min left)", marks=SPAWNS_AGY
        ),
        pytest.param(
            "expired, refresh fails", "did not refresh (`agy models` exited 1", marks=SPAWNS_AGY
        ),
        ("no login", "no agy login at ~/.gemini/antigravity-cli/antigravity-oauth-token"),
        ("no expiry", "no readable expiry"),
        ("empty token", "holds no access token"),
        # agy exits 0 but hands back the same token with a new expiry: not a refresh
        pytest.param("same token back", "did not refresh (`agy models` exited 0", marks=SPAWNS_AGY),
        # a new token that is already near its end is as stale as the old one
        pytest.param(
            "new token short-lived",
            "did not refresh (`agy models` exited 0, 5 min left)",
            marks=SPAWNS_AGY,
        ),
    ],
)
def test_a_failed_or_stale_login_exits_non_zero_and_changes_no_secret(
    tmp_path: Path,
    world: World,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    line: str,
) -> None:
    home = world.home  # type: ignore[attr-defined]
    if case == "same token back":
        monkeypatch.setenv("FAKE_NEW_TOKEN", TOKEN)
        write_login(home, TOKEN, left=5 * 60)
    elif case == "new token short-lived":
        monkeypatch.setenv("FAKE_NEW_LIVES", "300")
        write_login(home, TOKEN, left=5 * 60)
    else:
        monkeypatch.setenv("FAKE_AGY_FAIL", "1")
    if case == "refresh fails":
        write_login(home, TOKEN, left=5 * 60)
    elif case == "expired, refresh fails":
        write_login(home, TOKEN, left=-600)
    elif case == "no expiry":
        path = write_login(home, TOKEN, left=3000)
        path.write_text(json.dumps(login_of(TOKEN, None)))
    elif case == "empty token":
        write_login(home, "", left=3000)
    login = home / act.LOGIN
    before = login.read_text() if login.exists() else ""
    assert run_refresh(world, checkouts(tmp_path)[:2]) == 1
    if "fails" in case:  # a refresh that did not happen leaves the host login as it was
        assert json.loads(login.read_text()) == json.loads(before)
    if case == "same token back":  # agy rewrote the login itself: its version stays
        assert act.token_of(json.loads(login.read_text()))["expiry"] == rfc3339(NOW + 3600)
    assert not [r for r in world.requests if r[1].startswith(act.CC.CREDENTIALS)]
    out = capfd.readouterr()
    assert line in out.err
    assert "agy secrets set" not in out.out
    assert_hidden(out.out + out.err, TOKEN, REFRESH)


def test_an_endpoint_error_echoing_the_token_is_masked_and_names_the_environment(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    write_login(world.home, TOKEN, left=3000)  # type: ignore[attr-defined]

    def echo(path, body, auth, masked=(), method=""):
        if path.startswith(act.CC.CREDENTIALS) and body:
            raise act.Refused(f"POST {path}: HTTP 400: bad value {body['bearer']['value']}")
        return world.call(path, body, auth, masked, method)

    monkeypatch.setattr(act.ENVS, "call", echo)
    assert run_refresh(world, checkouts(tmp_path)[:2]) == 1
    out = capfd.readouterr()
    assert (
        "alpha (from" in out.err
        and "beta (from" in out.err
        and "not updated: alpha, beta" in out.err
    )
    assert "bad value [secret]" in out.err
    assert_hidden(out.out + out.err, TOKEN)


def test_no_checkout_opted_in_exits_2_and_sends_nothing(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    write_login(world.home, TOKEN, left=3000)  # type: ignore[attr-defined]
    assert run_refresh(world, checkouts(tmp_path)[2:]) == 2
    assert world.requests == []
    assert "nothing to refresh" in capfd.readouterr().err


def test_an_environment_missing_on_the_login_fails_only_its_own_line(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    write_login(world.home, TOKEN, left=3000)  # type: ignore[attr-defined]
    del world.envs["env_b"]
    assert run_refresh(world, checkouts(tmp_path)[:2]) == 1
    assert secrets_of(world, "env_a") == {h: [TOKEN] for h in HOSTS}
    assert "no cloud environment named 'beta'" in capfd.readouterr().err


# ── e2e: the command a scheduled task runs, against the fake served over HTTP ────────────────────────────────────


def serve(world: World) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.BaseHTTPRequestHandler):
        def answer(self) -> None:
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(size)) if size else None
            try:
                out = world.call(self.path, body, dict(self.headers), (), self.command)
                code = 200
            except act.Refused as e:
                out, code = {"error": str(e)}, 500
            raw = json.dumps(out).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = do_DELETE = answer

        def log_message(self, *_args) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.mark.slow  # spawns the refresher twice, and with it the fake agy and claude
def test_the_command_run_twice_through_its_cli_keeps_one_secret_per_host_and_prints_no_token(
    tmp_path: Path, world: World
) -> None:
    home = world.home  # type: ignore[attr-defined]
    write_login(home, TOKEN, left=20 * 60, now=time.time())
    (home / ".claude").mkdir()
    claude_login = {
        "claudeAiOauth": {"accessToken": "claude-login", "expiresAt": (time.time() + 3600) * 1000}
    }
    (home / ".claude/.credentials.json").write_text(json.dumps(claude_login))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text('#!/bin/sh\necho \'{"orgId": "org"}\'\n')
    (bin_dir / "claude").chmod(stat.S_IRWXU)
    server = serve(world)
    env = {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "CLAUDE_CLOUD_API_BASE": f"http://127.0.0.1:{server.server_address[1]}",
        "FAKE_NOW": "",
    }
    paths = checkouts(tmp_path)
    argv = [sys.executable, str(SCRIPT), *(a for p in paths for a in ("--checkout", p))]
    try:
        runs = [
            subprocess.run(argv, env=env, capture_output=True, text=True, timeout=60, check=False)
            for _ in range(2)
        ]
    finally:
        server.shutdown()
    for done in runs:
        assert done.returncode == 0, done.stderr
        assert "alpha (env_a): agy secrets set on" in done.stdout and "beta (env_b)" in done.stdout
        assert_hidden(done.stdout + done.stderr, TOKEN, NEW, REFRESH)
    # the first run refreshed the near-expiry login through agy; the second pushed the same fresh token
    for env_id in ("env_a", "env_b"):
        assert secrets_of(world, env_id) == {h: [NEW] for h in HOSTS}
    assert [c["value"] for c in world.creds if c["environment_id"] == "env_x"] == ["theirs"]
    assert len((world.log / "agy-argv").read_text().splitlines()) == 1  # type: ignore[attr-defined]


# ── the definition: the opt-in allows agy's hosts ────────────────────────────────────────────────────────────────


def test_the_opt_in_allows_both_secret_hosts_and_nothing_else_changes_without_it() -> None:
    envs = act.ENVS
    base = {"network_config": {"allowed_hosts": ["kept.example"], "allow_default_hosts": True}}
    on = envs.merged(base, "s", {"agy_proxy_auth": True})["network_config"]["allowed_hosts"]
    assert set(HOSTS) <= set(on)
    off = envs.merged(base, "s", {"agy_proxy_auth": False})["network_config"]["allowed_hosts"]
    assert not set(HOSTS) & set(off) and "kept.example" in off
    with pytest.raises(envs.Refused, match="agy_proxy_auth"):
        envs.definition_of('{"agy_proxy_auth": "yes"}')


def test_this_repository_opts_in_and_allows_the_agy_install_hosts() -> None:
    text = (Path(__file__).resolve().parents[2] / act.ENVS.DEFINITION).read_text()
    definition = act.ENVS.definition_of(text)
    assert definition[act.ENVS.AGY_OPT_IN] is True
    hosts = definition["network"]["allowed_hosts"]
    assert "antigravity.google" in hosts
    assert any(
        h.startswith("antigravity-cli-auto-updater-") and h.endswith(".run.app") for h in hosts
    )


@pytest.mark.parametrize(
    "login",
    [
        {"access_token": TOKEN, "expiry": "2099-01-01T00:00:00Z"},  # flat: not agy's shape
        {"token": {"access_token": TOKEN, "expiry_date": 4070908800000}},  # no `expiry`
    ],
    ids=["flat", "millisecond expiry_date"],
)
def test_a_login_not_in_agys_shape_is_refused_and_pushes_nothing(
    tmp_path: Path, world: World, login: dict
) -> None:
    path = world.home / act.LOGIN  # type: ignore[attr-defined]
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(login))
    assert run_refresh(world, checkouts(tmp_path)[:1]) == 1
    assert not [r for r in world.requests if r[1].startswith(act.CC.CREDENTIALS)]


def test_marking_the_login_expired_leaves_a_login_agy_changed_meanwhile(tmp_path: Path) -> None:
    say = act.CC.Out()
    path = write_login(tmp_path, TOKEN, left=300)
    login, token, _ = act.read_login(path, say)
    write_login(tmp_path, NEW, left=3600)  # agy refreshed it between the read and the mark
    before = path.read_text()
    act.mark_expired(path, login, token)
    assert path.read_text() == before
    act.mark_expired(path, *act.read_login(path, say)[:2])
    assert act.read_login(path, say)[2] < NOW - 86400
    marked = json.loads(path.read_text())
    assert marked["token"]["access_token"] == NEW and marked["token"]["refresh_token"] == REFRESH
    assert marked["auth_method"] == "consumer" and marked["id_token_email"] == "owner@example.com"


def test_the_environment_is_the_one_claude_cloud_env_resolves_from_the_loop_config(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """One name, one source: the loop config's cloud.env wins over the definition's name, as in `claude-cloud-env`."""
    monkeypatch.setenv("HOME", str(tmp_path / "no-setup"))  # no machine loop.yml
    write_login(world.home, TOKEN, left=3000)  # type: ignore[attr-defined]
    world.envs["env_g"] = {"name": "gamma", "description": "", "config": {}}
    root = copy_of(tmp_path) / "g"
    assert act.configured_env(root)[0] == "gamma"
    assert run_refresh(world, [str(root)]) == 0
    assert secrets_of(world, "env_g") == {h: [TOKEN] for h in HOSTS}
    assert secrets_of(world, "env_a") == {h: [] for h in HOSTS}
    assert "gamma (env_g): agy secrets set" in capfd.readouterr().out


def test_this_repositorys_definition_names_the_environment_its_loop_config_names() -> None:
    """`claude_cloud.py` reads no loop config, so the definition carries the name too (#4986): the two never differ."""
    root = Path(__file__).resolve().parents[2]
    config = yaml.safe_load((root / ".agents" / "loop.yml").read_text())
    name = json.loads((root / act.ENVS.DEFINITION).read_text())["name"]
    assert name == config["cloud"]["env"] == "agent-skills-dev"


@pytest.mark.parametrize("opted", [True, False])
def test_applying_an_opted_in_definition_drops_the_old_agy_variable(opted: bool) -> None:
    envs = act.ENVS
    config = {"environment": {"AGY_OAUTH_JSON": "old", "MINE": "kept"}}
    definition = {"agy_proxy_auth": opted, "variables": {"SET": "x"}}
    got = envs.merged(config, "s", definition)["environment"]
    want = {"MINE": "kept", "SET": "x"} | ({} if opted else {"AGY_OAUTH_JSON": "old"})
    assert got == want
    # with no variables of its own the definition still drops it
    got = envs.merged(config, "s", {"agy_proxy_auth": opted})["environment"]
    assert ("AGY_OAUTH_JSON" in got) is not opted and got["MINE"] == "kept"


def test_reading_the_login_registers_its_access_and_refresh_tokens_for_masking(
    tmp_path: Path,
) -> None:
    say = act.CC.Out()
    act.read_login(write_login(tmp_path, TOKEN, left=3000), say)
    assert say.clean(f"a {TOKEN} b {REFRESH} c") == "a [secret] b [secret] c"


def test_the_environment_name_is_the_loop_configs_else_the_definitions_else_the_repositorys() -> (
    None
):
    name = act.ENVS.environment_name
    assert name({"name": "alpha"}, ("gamma", "loop.yml (cloud.env)"), "widget") == (
        "gamma",
        "loop.yml (cloud.env)",
    )
    assert name({"name": "alpha"}, ("", ""), "widget")[0] == "alpha"
    assert name({}, ("", ""), "widget") == ("widget", "the repository's name")
    assert name({}, ("", ""), "") == ("", "")


def test_unmarking_restores_the_expiry_only_while_the_file_holds_the_marked_login(
    tmp_path: Path,
) -> None:
    say = act.CC.Out()
    path = write_login(tmp_path, TOKEN, left=300)
    original = path.read_text()
    login, token, _ = act.read_login(path, say)
    act.mark_expired(path, login, token)
    act.unmark(path, login, token)
    assert json.loads(path.read_text()) == json.loads(original)
    assert path.stat().st_mode & 0o777 == 0o600
    # agy wrote a new login after the mark: it stays
    act.mark_expired(path, login, token)
    write_login(tmp_path, NEW, left=3600)
    refreshed = path.read_text()
    act.unmark(path, login, token)
    assert path.read_text() == refreshed
    # another token in the file, even one marked past, is not this run's to restore
    other = login_of(NEW, act.EXPIRED)
    path.write_text(json.dumps(other))
    act.unmark(path, login, token)
    assert json.loads(path.read_text()) == other


def test_agy_that_cannot_run_leaves_the_login_as_it_was(tmp_path: Path, world: World) -> None:
    path = write_login(world.home, TOKEN, left=300)  # type: ignore[attr-defined]
    original = path.read_text()

    def run(*cmd, **kw):
        if "models" in cmd:
            raise OSError("exec format error")
        return act.CC._run(*cmd, **kw)

    with pytest.raises(OSError):
        act.fresh_token(world.home, run, act.CC.Out(), lambda: NOW)  # type: ignore[attr-defined]
    assert json.loads(path.read_text()) == json.loads(original)


def test_the_loop_config_entry_for_the_checkouts_own_repository_names_its_environment(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "no-setup"))
    root = copy_of(tmp_path) / "a"
    git("remote", "set-url", "origin", "git@github.com:acme/widget.git", cwd=root)
    (root / ".agents").mkdir(exist_ok=True)
    (root / ".agents/loop.yml").write_text(
        "cloud:\n  envs:\n    acme/widget: delta\n    other/repo: nope\n"
    )
    assert act.configured_env(root)[0] == "delta"
