"""scripts/claude_cloud.py: `setup` makes a colleague's cloud environment, its network secrets and pin, and `start`
runs a cloud session with no terminal, against a fake environment API and fake `fnox`, `gh` and `claude` (#1278)."""

from __future__ import annotations

import base64
import contextlib
import importlib.util
import json
import os
import shutil
import signal
import stat
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/cloud-run/scripts/claude_cloud.py"
spec = importlib.util.spec_from_file_location("claude_cloud", SCRIPT)
assert spec and spec.loader
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)

TOKEN = "ghp_" + "Zq" * 18 + "tokenTail"
B64 = base64.b64encode(TOKEN.encode()).decode()
HOST = "ghcr.io"
DEFINITION = {
    "network": {"access": "default", "allowed_hosts": ["pypi.org"]},
    "variables": {"REGISTRY_USER": "example"},
    "registries": [{"host": HOST, "secret": "GHCR_TOKEN"}],  # pragma: allowlist secret
    "proof": ["docker pull ghcr.io/example/private-image", "mise run test"],
}
SETUP = "#!/bin/bash\nmise install\n"


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def make_repo(tmp_path: Path, definition: dict | None = DEFINITION, name: str = "co") -> Path:
    bare = tmp_path / "origin" / "widget.git"
    bare.parent.mkdir(exist_ok=True)
    git("init", "-q", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    root = tmp_path / name
    root.mkdir()
    git("init", "-q", "-b", "main", cwd=root)
    git("remote", "add", "origin", str(bare), cwd=root)
    (root / ".claude").mkdir()
    (root / ".agents/scripts").mkdir(parents=True)
    (root / ".agents/scripts/cloud-setup.sh").write_text(SETUP)
    if definition is not None:
        (root / ".claude/claude-cloud-environment.json").write_text(json.dumps(definition))
    git("add", "-A", cwd=root)
    git("commit", "-q", "-m", "one", cwd=root)
    return root


class World:
    """The fake environment API and the network-secret endpoint, every request kept."""

    def __init__(self) -> None:
        self.envs: dict[str, dict] = {}
        self.creds: list[
            dict
        ] = []  # {id, host, environment_id, value}; one without an environment is in each
        self.requests: list[tuple[str, str, Any]] = []
        self.fail_credentials = ""

    def call(self, path, body, auth, masked=(), method=""):
        verb = method or ("GET" if body is None else "POST")
        self.requests.append((verb, path, body))
        route, _, query = path.partition("?")
        if route == "/v1/environment_providers":
            return {
                "environments": [
                    {"environment_id": i, "name": e["name"], "kind": "anthropic_cloud"}
                    for i, e in self.envs.items()
                ],
                "has_more": False,
            }
        if route == "/v1/environment_providers/cloud/create":
            self.envs["env_new"] = {k: body[k] for k in ("name", "description", "config")}
            return {"environment_id": "env_new"}
        if route.startswith("/v1/environment_providers/"):
            env = route.rsplit("/", 1)[-1]
            if body is None:
                return {"environment_id": env, **self.envs[env]}
            self.envs[env] = {k: body[k] for k in ("name", "description", "config")}
            return {"environment_id": env}
        if route.startswith(cc.CREDENTIALS):
            if self.fail_credentials:
                raise cc.Refused(f"{verb} {cc.CREDENTIALS}: HTTP {self.fail_credentials}: nope")
            env = query.removeprefix("environment_id=")
            if verb == "GET":  # the live listing's row shape, one environment's
                return {
                    "credentials": [
                        {
                            "credential": {
                                "id": c["id"],
                                "host_constraint": [c["host"]],
                                "spec_type": "bearer",
                            },
                            "header_names": ["Authorization"],
                        }
                        for c in self.creds
                        if c.get("environment_id", env) == env
                    ]
                }
            if verb == "DELETE":
                ident = route.rsplit("/", 1)[-1]
                self.creds = [c for c in self.creds if c["id"] != ident]
                return {}
            self.creds.append(
                {
                    "id": f"cred{len(self.requests)}",
                    "host": body["host"],
                    "environment_id": body["environment_id"],
                    "value": body["bearer"]["value"],
                }
            )
            return {}
        raise AssertionError(path)


FAKES = {
    "fnox": """#!/bin/sh
echo "$FNOX_AGE_KEY_FILE" >> "$FAKE_LOG/fnox-key"
echo "$@" >> "$FAKE_LOG/fnox-args"
[ -n "$FAKE_FNOX_TOKEN" ] && echo "$FAKE_FNOX_TOKEN" && exit 0
exit 1
""",
    "gh": "#!/bin/sh\necho ana\n",
    "claude": """#!/bin/sh
echo "$@" >> "$FAKE_LOG/claude-args"
if [ -n "$FAKE_PROOF" ]; then
  c=$(git commit-tree 'HEAD^{tree}' -p HEAD -m "$FAKE_PROOF")
  ref=$(echo "$@" | grep -o 'claude-cloud-[a-z]*/ana[A-Za-z0-9/_-]*' | head -1)
  git push -q origin "$c:refs/heads/$ref"
fi
printf '\\033[1mSession\\033[0m https://claude.ai/code/session_01Abc23 started\\r\\n'
exit ${FAKE_EXIT:-0}
""",
}


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    w = World()
    monkeypatch.setattr(cc.ENVS, "call", w.call)
    monkeypatch.setattr(cc.ENVS, "headers", lambda *a, **k: {"Authorization": "Bearer login"})
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in FAKES.items():
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(stat.S_IRWXU)
    log = tmp_path / "log"
    log.mkdir()
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.delenv("FNOX_AGE_KEY_FILE", raising=False)
    monkeypatch.setenv("FAKE_FNOX_TOKEN", TOKEN)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv(
        "CLAUDECODE", "1"
    )  # the invoking harness, so with no `harnesses:` list claude is allowed
    for name in ("CODEX_THREAD_ID", "ANTIGRAVITY_AGENT"):
        monkeypatch.delenv(name, raising=False)
    for who in ("AUTHOR", "COMMITTER"):  # the fake session commits
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")
    w.log = log  # type: ignore[attr-defined]
    return w


def no_wait() -> dict:
    return {"sleep": lambda _s: None}


def run_setup(root: Path, flag: bool = False, **kw: Any) -> int:
    return cc.setup(flag, path=str(root), ask=kw.pop("ask", lambda _p: ""), **no_wait(), **kw)


def assert_no_token(text: str) -> None:
    assert TOKEN not in text and B64 not in text and TOKEN[-12:] not in text


def test_setup_makes_the_environment_the_secret_as_its_raw_value_and_the_pin_and_hides_the_token(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    (root / ".claude/settings.local.json").write_text('{"model": "x", "remote": {"a": 1}}')
    assert run_setup(root, proof=False) == 0
    out = capfd.readouterr()
    assert "created cloud environment widget (env_new)" in out.out
    config = world.envs["env_new"]["config"]
    assert config["init_script"] == SETUP
    assert config["environment"] == {"REGISTRY_USER": "example"}
    assert config["network_config"] == {
        "allowed_hosts": ["pypi.org", HOST, *cc.ENVS.MISE_HOSTS],
        "allow_default_hosts": True,
    }
    # the host's secret: a bearer of the raw token, on the registry host, since the proxy sends it as it is
    posts = [b for v, p, b in world.requests if v == "POST" and p == cc.CREDENTIALS]
    assert posts == [
        {
            "environment_id": "env_new",
            "host": HOST,
            "bearer": {"header_name": "Authorization", "prefix": "Bearer ", "value": TOKEN},
        }
    ]
    # no other body, no printed line, no argument list holds it, in plain text or base64
    others = [json.dumps(b) for v, p, b in world.requests if p != cc.CREDENTIALS]
    assert_no_token("\n".join(others) + out.out + out.err)
    assert B64 not in json.dumps(posts)
    # the pin keeps the file's other keys
    pin = json.loads((root / ".claude/settings.local.json").read_text())
    assert pin == {"model": "x", "remote": {"a": 1, "defaultEnvironmentId": "env_new"}}


def test_a_secret_already_on_the_host_by_host_constraint_is_deleted_then_posted_and_an_update_keeps_other_variables(
    tmp_path: Path, world: World
) -> None:
    root = make_repo(tmp_path)
    world.envs["env_old"] = {
        "name": "widget",
        "description": "d",
        "config": {
            "init_script": "old",
            "environment": {"MINE": "kept", "REGISTRY_USER": "stale"},
            "network_config": {"allowed_hosts": [], "allow_default_hosts": True},
        },
    }
    # two on the host, as re-runs before the fix left them, and one elsewhere
    world.creds = [
        {"id": "c1", "host": HOST},
        {"id": "c2", "host": "other.example"},
        {"id": "c3", "host": HOST},
    ]
    assert run_setup(root, proof=False) == 0
    cred = [(v, p) for v, p, _ in world.requests if p.startswith(cc.CREDENTIALS)]
    assert cred == [
        ("GET", f"{cc.CREDENTIALS}?environment_id=env_old"),
        ("DELETE", f"{cc.CREDENTIALS}/c1?environment_id=env_old"),
        ("DELETE", f"{cc.CREDENTIALS}/c3?environment_id=env_old"),
        ("POST", cc.CREDENTIALS),
    ]
    assert [c["id"] for c in world.creds if c["host"] == HOST] != ["c1"]
    assert any(c["id"] == "c2" for c in world.creds)
    config = world.envs["env_old"]["config"]
    assert config["init_script"] == SETUP
    assert config["environment"] == {"MINE": "kept", "REGISTRY_USER": "example"}
    assert pin_of(root) == "env_old"
    # a second run changes nothing in the environment
    before = json.dumps(world.envs)
    assert run_setup(root, proof=False) == 0
    assert json.dumps(world.envs) == before
    # and leaves one secret on the host
    assert len([c for c in world.creds if c["host"] == HOST]) == 1


def pin_of(root: Path) -> str:
    return json.loads((root / ".claude/settings.local.json").read_text())["remote"][
        "defaultEnvironmentId"
    ]


def test_the_token_comes_from_fnox_with_the_default_key_file_else_a_hidden_prompt(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    asked: list[str] = []
    assert run_setup(root, proof=False, ask=lambda p: asked.append(p) or "never") == 0
    assert asked == []
    key = (world.log / "fnox-key").read_text().strip()  # type: ignore[attr-defined]
    assert key == str(tmp_path / "home/.ssh/id_ed25519")
    assert (world.log / "fnox-args").read_text().strip() == "-P claude-cloud get GHCR_TOKEN"  # type: ignore[attr-defined]
    # a key file already set is kept
    monkeypatch.setenv("FNOX_AGE_KEY_FILE", "/keys/mine")
    (world.log / "fnox-key").unlink()  # type: ignore[attr-defined]
    assert run_setup(root, proof=False) == 0
    assert (world.log / "fnox-key").read_text().strip() == "/keys/mine"  # type: ignore[attr-defined]
    # no token from fnox: the prompt, whose answer is used, never printed
    monkeypatch.setenv("FAKE_FNOX_TOKEN", "")
    world.requests.clear()
    capfd.readouterr()
    assert run_setup(root, proof=False, ask=lambda p: asked.append(p) or f" {TOKEN} ") == 0
    assert len(asked) == 1 and HOST in asked[0]
    out = capfd.readouterr()
    assert_no_token(out.out + out.err)
    post = [b for v, p, b in world.requests if v == "POST" and p == cc.CREDENTIALS]
    assert post[0]["bearer"]["value"] == TOKEN
    # neither: refused, nothing sent
    world.requests.clear()
    assert run_setup(root, proof=False, ask=lambda _p: "") == 1
    assert "no token for ghcr.io" in capfd.readouterr().err
    assert world.requests == []


def test_a_failed_secrets_endpoint_stops_setup_and_only_the_flag_puts_the_token_in_a_variable(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    world.fail_credentials = "403"
    assert run_setup(root, proof=False) == 1
    out = capfd.readouterr()
    assert "HTTP 403" in out.err and "--secret-as-variable" in out.err
    assert_no_token(json.dumps(world.envs) + out.out + out.err)
    assert not (root / ".claude/settings.local.json").exists()
    # with the flag: no endpoint call, the token is the variable `<secret>`, and setup says so
    world.requests.clear()
    world.envs.clear()
    assert run_setup(root, flag=True, proof=False) == 0
    out = capfd.readouterr()
    assert world.envs["env_new"]["config"]["environment"]["GHCR_TOKEN"] == TOKEN
    assert not [p for _, p, _ in world.requests if p.startswith(cc.CREDENTIALS)]
    assert "token is now inside the VM" in out.out
    assert_no_token(out.out + out.err)


def test_a_variable_that_looks_like_a_token_is_refused_before_any_request(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    for bad in (
        "ghp_" + "a" * 36,
        "gho_abc",
        "github_pat_11AAAA",
        "sk-ant-api03-xyz",
        "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVowMTIzNDU2Nzg5",  # pragma: allowlist secret
        "0123456789abcdef0123456789abcdef01234567",  # pragma: allowlist secret
    ):
        root = make_repo(
            tmp_path, {**DEFINITION, "variables": {"X": bad}}, name=f"r{len(bad)}{bad[:3]}"
        )
        assert run_setup(root, proof=False) == 1
        assert "looks like a token" in capfd.readouterr().err
    assert world.requests == []
    assert not cc.ENVS.looks_secret("https://example.com/a/b")
    assert not cc.ENVS.looks_secret("example")


def test_a_checkout_with_no_setup_script_committed_is_refused_naming_where_it_goes(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    """#4039: the setup script is .agents/scripts/cloud-setup.sh (or the definition's `setup_script`); a checkout that
    commits neither is refused naming that path, before any request."""
    root = make_repo(tmp_path)
    git("rm", "-q", ".agents/scripts/cloud-setup.sh", cwd=root)
    git("commit", "-q", "-m", "no script", cwd=root)
    assert run_setup(root, proof=False) == 1
    assert "has no setup script committed (.agents/scripts/cloud-setup.sh" in capfd.readouterr().err
    assert world.requests == []


def test_proof_polls_the_branch_prints_each_exit_code_and_deletes_it(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    monkeypatch.setenv(
        "FAKE_PROOF", "docker pull ghcr.io/example/private-image: exit 0\nmise run test: exit 0"
    )
    assert run_setup(root) == 0
    out = capfd.readouterr().out
    assert "session session_01Abc23" in out
    assert "proof: docker pull ghcr.io/example/private-image: exit 0" in out
    assert "proof: mise run test: exit 0" in out
    bare = tmp_path / "origin/widget.git"
    assert git("branch", "--list", "claude-cloud-proof/*", cwd=bare) == ""
    assert "claude --cloud" not in out  # the task is the claude argument, never echoed
    args = (world.log / "claude-args").read_text()  # type: ignore[attr-defined]
    assert "--cloud" in args and "docker pull ghcr.io/example/private-image" in args
    assert "claude-cloud-proof/ana" in args
    # a failing command makes setup exit 1; a branch that never appears is refused
    monkeypatch.setenv("FAKE_PROOF", "docker pull ghcr.io/example/private-image: exit 1")
    assert run_setup(root) == 1
    assert "proof: docker pull ghcr.io/example/private-image: exit 1" in capfd.readouterr().out
    monkeypatch.delenv("FAKE_PROOF")
    ticks = iter(range(0, 10_000, 400))
    code = cc.setup(
        False,
        path=str(root),
        sleep=lambda _s: None,
        clock=lambda: next(ticks),
    )
    assert code == 1 and "did not appear in 10 minutes" in capfd.readouterr().err


@pytest.mark.skipif(shutil.which("script") is None, reason="needs util-linux or BSD script")
def test_start_pushes_runs_claude_under_a_pseudo_terminal_prints_the_session_and_exits_with_its_code(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    git("checkout", "-q", "-b", "feature", cwd=root)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    task = tmp_path / "task.md"
    task.write_text("run the suite\n")
    assert cc.start(str(task), path=str(root)) == 0
    out = capfd.readouterr().out.splitlines()
    assert out == [
        "session session_01Abc23",
        "url https://claude.ai/code/session_01Abc23",
    ]
    assert "feature" in git("branch", "--list", cwd=tmp_path / "origin/widget.git")
    args = (world.log / "claude-args").read_text()  # type: ignore[attr-defined]
    assert args.startswith("--cloud run the suite") and "pull request" in args
    # claude's exit code is the command's
    monkeypatch.setenv("FAKE_EXIT", "7")
    assert cc.start(str(task), path=str(root)) == 7


def test_start_wraps_claude_in_script_as_each_platform_takes_it(
    tmp_path: Path, world: World
) -> None:
    root = make_repo(tmp_path)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    seen: list[tuple[str, ...]] = []

    def run(*cmd: str, check: bool = True, **kw: Any) -> subprocess.CompletedProcess:
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 3, "https://claude.ai/code/session_Z9\n", "")

    say = cc.Out()
    assert cc.start_session("do it", root, "main", run, say, platform="darwin") == 3
    assert seen[0] == ("git", "-C", str(root), "push", "-u", "origin", "main")
    assert seen[1] == ("script", "-q", "/dev/null", "claude", "--cloud", "do it")
    seen.clear()
    assert cc.start_session("do it", root, "main", run, say, platform="linux") == 3
    assert seen[1] == ("script", "-qec", "claude --cloud 'do it'", "/dev/null")


def test_a_project_without_an_environment_gets_one_line_naming_setup_and_nothing_hangs(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    task = tmp_path / "task.md"
    task.write_text("x")
    assert cc.start(str(task), path=str(root)) == 2
    err = capfd.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "claude-cloud:setup" in err[0] and "locally" in err[0]
    assert not (tmp_path / "origin/widget.git/refs/heads/main").exists()  # nothing pushed
    # the environment named after the repository is found and pinned instead
    world.envs["env_w"] = {"name": "widget", "description": "", "config": {}}
    seen: list[tuple[str, ...]] = []

    def run(*cmd: str, check: bool = True, **kw: Any) -> subprocess.CompletedProcess:
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    assert cc.start_session("x", root, "main", run, cc.Out()) == 0
    assert pin_of(root) == "env_w"


def test_access_none_allows_only_the_listed_hosts(tmp_path: Path, world: World) -> None:
    root = make_repo(
        tmp_path, {**DEFINITION, "network": {"access": "none", "allowed_hosts": ["pypi.org"]}}
    )
    assert run_setup(root, proof=False) == 0
    network = world.envs["env_new"]["config"]["network_config"]
    assert network == {"allowed_hosts": ["pypi.org", HOST], "allow_default_hosts": False}
    bad = make_repo(tmp_path, {**DEFINITION, "network": {"access": "full"}}, name="bad")
    assert run_setup(bad, proof=False) == 1


def test_the_output_masks_a_token_and_its_base64_and_the_prompt_is_hidden_input() -> None:
    import inspect

    say = cc.Out()
    say.hide(TOKEN)
    assert say.clean(f"a {TOKEN} b {B64} c") == "a [secret] b [secret] c"
    assert inspect.signature(cc.setup).parameters["ask"].default is cc.getpass.getpass


def test_headers_hands_each_login_token_to_the_output_one_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    access, refresh = "sk-ant-oat01-" + "a1" * 20, "sk-ant-ort01-" + "b2" * 20
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / ".credentials.json").write_text(
        json.dumps(
            {
                "claudeAiOauth": {
                    "accessToken": access,
                    "refreshToken": refresh,
                    "expiresAt": 4_000_000_000_000,
                }
            }
        )
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(cc.ENVS.sys, "platform", "linux")

    def run(*cmd: str, **kw: Any) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"orgId": "org_x"}), "")

    say = cc.Out()
    auth = cc.ENVS.headers(run, say.hide)
    assert auth["Authorization"] == f"Bearer {access}"
    assert say.clean(f"{access} {refresh}") == "[secret] [secret]"


def test_the_session_url_is_read_through_terminal_escapes(tmp_path: Path, world: World) -> None:
    root = make_repo(tmp_path)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )

    def run(*cmd: str, check: bool = True, **kw: Any) -> subprocess.CompletedProcess:
        out = "\x1b[1mhttps://claude.ai/code/\x1b[0msession_Z9\x1b[0m\r\n"
        return subprocess.CompletedProcess(cmd, 0, out, "")

    lines: list[str] = []
    say = cc.Out()
    say.stream = type("S", (), {"write": lambda _s, t: lines.append(t), "flush": lambda _s: None})()
    assert cc.start_session("x", root, "main", run, say) == 0
    assert "session session_Z9" in "".join(lines)


@pytest.mark.skipif(shutil.which("script") is None, reason="needs util-linux or BSD script")
def test_run_exits_with_the_commands_code_from_the_handoff_commit_and_125_when_the_route_fails(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    git("checkout", "-q", "-b", "feature", cwd=root)
    git("push", "-q", "origin", "feature", cwd=root)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    monkeypatch.setenv("FAKE_PROOF", "exit 3\n\nboom: the last line")
    assert cc.run_command("sh -c 'exit 3'", path=str(root), **no_wait()) == 3
    out, err = capfd.readouterr()
    assert "boom: the last line" in out and "claude-cloud run: exit 3" in err
    args = (world.log / "claude-args").read_text()  # type: ignore[attr-defined]
    assert "sh -c 'exit 3'" in args and "claude-cloud-run/ana/" in args
    bare = tmp_path / "origin/widget.git"
    assert (
        git("branch", "--list", "claude-cloud-run/*", cwd=bare) == ""
    )  # the handoff branch is deleted
    monkeypatch.setenv("FAKE_PROOF", "no code here")
    assert cc.run_command("true", path=str(root), **no_wait()) == 125
    monkeypatch.setenv("FAKE_EXIT", "1")  # claude never started a session
    assert cc.run_command("true", path=str(root), **no_wait()) == 125
    monkeypatch.delenv("FAKE_EXIT")
    monkeypatch.delenv("FAKE_PROOF")
    ticks = iter(range(0, 10_000, 400))
    assert (
        cc.run_command(
            "true", wait=600, path=str(root), sleep=lambda _s: None, clock=lambda: next(ticks)
        )
        == 125
    )
    assert "did not appear in 10 minutes" in capfd.readouterr().err


def test_run_and_check_refuse_what_a_cloud_session_cannot_see_and_never_push(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    git("checkout", "-q", "-b", "feature", cwd=root)
    # no pinned environment: an unpinned `claude --cloud` would start in another project's environment
    assert cc.run_command("true", path=str(root), **no_wait()) == cc.RUN_FAILED
    assert "no cloud environment for this project" in capfd.readouterr().err
    assert cc.check(str(root)) == 1
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    # a HEAD the remote branch does not hold: refused, and nothing pushed for the user
    assert cc.run_command("true", path=str(root), **no_wait()) == cc.RUN_FAILED
    assert "is not on origin/feature" in capfd.readouterr().err
    assert git("branch", "--list", "feature", cwd=tmp_path / "origin/widget.git") == ""
    git("push", "-q", "origin", "feature", cwd=root)
    assert cc.check(str(root)) == 0
    assert "ok, environment env_x" in capfd.readouterr().out
    # tracked changes are never seen by the session
    (root / ".agents/scripts/cloud-setup.sh").write_text("changed\n")
    assert cc.run_command("true", path=str(root), **no_wait()) == cc.RUN_FAILED
    err = capfd.readouterr().err
    assert "tracked changes" in err and "run it on this host instead: true" in err
    assert cc.check(str(root)) == 1


@pytest.mark.skipif(shutil.which("script") is None, reason="needs util-linux or BSD script")
def test_run_passes_when_the_remote_branch_is_ahead_and_never_pushes(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_repo(tmp_path)
    git("checkout", "-q", "-b", "feature", cwd=root)
    git("push", "-q", "origin", "feature", cwd=root)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    other = tmp_path / "other"
    git(
        "clone",
        "-q",
        "-b",
        "feature",
        str(tmp_path / "origin/widget.git"),
        str(other),
        cwd=tmp_path,
    )
    (other / "more.txt").write_text("x")
    git("add", "-A", cwd=other)
    git("commit", "-q", "-m", "ahead", cwd=other)
    git("push", "-q", "origin", "feature", cwd=other)  # the remote is ahead of the checkout's HEAD
    monkeypatch.setenv("FAKE_PROOF", "exit 0\n\nok")
    assert cc.run_command("true", path=str(root), **no_wait()) == 0


def reap(pids: Path) -> None:
    """Kill what the fake ``claude`` left: a failing run of these tests must not leave it holding the output open."""
    for pid in pids.read_text().split() if pids.exists() else []:
        with contextlib.suppress(ProcessLookupError):
            os.kill(int(pid), signal.SIGKILL)


def alive(pid: int) -> bool:
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
    ).stdout.strip()
    return bool(state) and not state.startswith("Z")


@pytest.mark.skipif(shutil.which("script") is None, reason="needs util-linux or BSD script")
def test_start_time_limit_stops_claude_and_its_children_and_exits_125_with_its_last_lines(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path)
    git("checkout", "-q", "-b", "feature", cwd=root)
    git("push", "-q", "origin", "feature", cwd=root)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    pids = world.log / "pids"  # type: ignore[attr-defined]
    (tmp_path / "bin/claude").write_text(
        '#!/bin/sh\ntrap "" HUP\n(sleep 600 & echo $! > "$FAKE_LOG/pids")\nsleep 600 &\necho "$$ $!" >> "$FAKE_LOG/pids"\n'
        'echo "waiting at the terminal"\nwait\n'
    )
    monkeypatch.setattr(cc, "START_LIMIT", 3)
    began = time.monotonic()
    try:
        assert cc.run_command("true", path=str(root), **no_wait()) == 125
        assert time.monotonic() - began < 30
        err = capfd.readouterr().err
        assert "waiting at the terminal" in err and "still running after 0.05 minutes" in err
        assert not [pid for pid in map(int, pids.read_text().split()) if alive(pid)]
    finally:
        reap(pids)


@pytest.mark.skipif(shutil.which("script") is None, reason="needs util-linux or BSD script")
def test_start_time_limit_leaves_the_session_url_printed_while_claude_still_runs(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_repo(tmp_path)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    pid = world.log / "pid"  # type: ignore[attr-defined]
    (tmp_path / "bin/claude").write_text(
        '#!/bin/sh\necho $$ > "$FAKE_LOG/pid"\nprintf "https://claude.ai/code/session_01A"\nsleep 1\necho bc23\nexec sleep 600\n'
    )
    monkeypatch.setattr(cc, "START_LIMIT", 3)
    said: list[tuple[str, bool]] = []

    class Say(cc.Out):
        def __call__(self, line: str = "", err: bool = False) -> None:
            said.append((line, alive(int(pid.read_text()))))

    try:
        assert cc.start_session("x", root, "main", cc._run, Say(), push=False) == 125
        assert ("url https://claude.ai/code/session_01Abc23", True) in said
        assert [line for line, _ in said].count("session session_01Abc23") == 1
        assert not alive(int(pid.read_text()))
    finally:
        reap(pid)


@pytest.mark.skipif(shutil.which("script") is None, reason="needs util-linux or BSD script")
@pytest.mark.parametrize(
    "question,yes",
    [
        ("folder", "I\\033[11Gtrust\\033[17Gthis\\033[22Gfolder"),  # as claude 2.1.355 draws it
        ("repository", "I trust this repository and my home folder"),
    ],
)
def test_start_stops_at_the_trust_dialog_naming_it_and_the_repository_and_writes_no_trust(
    question: str,
    yes: str,
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    root = make_repo(tmp_path)
    git("checkout", "-q", "-b", "feature", cwd=root)
    git("worktree", "add", "-q", "-b", "wt", str(tmp_path / "wt"), cwd=root)
    tree = tmp_path / "wt"
    (tree / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    task = tmp_path / "task.md"
    task.write_text("run the suite\n")
    pid = world.log / "pid"  # type: ignore[attr-defined]
    (tmp_path / "bin/claude").write_text(
        '#!/bin/sh\necho $$ > "$FAKE_LOG/pid"\n'
        f"printf '\\033[2GTrust\\033[8Gthis\\033[13G{question}?\\r\\n> No,\\033[8Gexit\\r\\n  Yes,\\033[9G{yes}\\r\\n'\n"
        "exec sleep 600\n"
    )
    monkeypatch.setattr(cc, "START_LIMIT", 40)
    began = time.monotonic()
    try:
        assert cc.start(str(task), path=str(tree)) == 125
        assert time.monotonic() - began < 30  # before the time limit
        err = capfd.readouterr().err
        assert "trust dialog" in err and f"{root.resolve()} is not trusted" in err
        assert not alive(int(pid.read_text()))
        assert not (home / ".claude.json").exists() and not (home / ".claude").exists()
    finally:
        reap(pid)


@pytest.mark.skipif(shutil.which("script") is None, reason="needs util-linux or BSD script")
@pytest.mark.parametrize(
    "printed",
    [
        "echo 'Task: report Trust this repository?'\nsleep 1\necho https://claude.ai/code/session_01Abc23\n",
        # the whole dialog, quoted once the session exists
        "echo https://claude.ai/code/session_01Abc23\necho 'Trust this folder? Yes, I trust this folder'\nsleep 1\n",
    ],
)
def test_output_that_only_quotes_the_trust_dialog_does_not_stop_claude(
    printed: str, tmp_path: Path, world: World
) -> None:
    root = make_repo(tmp_path)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    (tmp_path / "bin/claude").write_text(f"#!/bin/sh\n{printed}")
    assert cc.start_session("x", root, "main", cc._run, cc.Out(), push=False) == 0


def test_start_time_limit_kills_the_started_process_in_the_callers_own_group() -> None:
    proc = subprocess.Popen(["sleep", "600"])  # as `script` is: no group of its own to kill
    try:
        cc._stop_tree(proc.pid)
        assert proc.wait(10) == -signal.SIGKILL
    finally:
        proc.kill()


def listed(text: str) -> Path:
    path = Path.home() / ".agents/loop.local.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def pinned_repo(tmp_path: Path) -> tuple[Path, Path]:
    root = make_repo(tmp_path)
    (root / ".claude/settings.local.json").write_text(
        '{"remote": {"defaultEnvironmentId": "env_x"}}'
    )
    git("checkout", "-q", "-b", "unpushed", cwd=root)
    task = tmp_path / "task.md"
    task.write_text("do it\n")
    return root, task


def assert_nothing_launched(tmp_path: Path, world: World) -> None:
    assert not (world.log / "claude-args").exists()  # type: ignore[attr-defined]
    assert git("branch", "--list", "unpushed", cwd=tmp_path / "origin/widget.git") == ""
    assert world.requests == []


@pytest.mark.parametrize("cmd", ["start", "run"])
@pytest.mark.parametrize(
    "listing, invoker, said",
    [
        ("harnesses: [codex]\n", "CLAUDECODE", "harness claude is not allowed"),
        ("", "CODEX_THREAD_ID", "only the invoking harness (codex) is"),
        ("", "", "invoking harness can't be determined"),
        ("harnesses: [claude\n", "CLAUDECODE", "loop config:"),
    ],
)
def test_start_and_run_launch_nothing_where_claude_is_not_allowed(
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    cmd: str,
    listing: str,
    invoker: str,
    said: str,
) -> None:
    root, task = pinned_repo(tmp_path)
    monkeypatch.delenv("CLAUDECODE")
    if invoker:
        monkeypatch.setenv(invoker, "1")
    if listing:
        listed(listing)
    monkeypatch.chdir(root)
    argv = ["start", str(task)] if cmd == "start" else ["run", "--", "mise", "run", "test"]
    assert cc.main(argv) == (1 if cmd == "start" else 125)
    err = capfd.readouterr().err
    assert said in err
    # the guard hook would send a bare host run back here
    assert ("LOOP_HOST_RUN=harness-not-allowed mise run test" in err) == (cmd == "run")
    assert_nothing_launched(tmp_path, world)


def test_check_says_that_run_would_refuse_an_unlisted_claude(
    tmp_path: Path, world: World, capfd: pytest.CaptureFixture[str]
) -> None:
    root, _ = pinned_repo(tmp_path)
    path = listed("harnesses: [codex]\n")
    assert cc.check(str(root)) == 1
    assert str(path) in capfd.readouterr().err


def no_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cc.INSTALLED, "found", lambda _skill: None)


def worktree(tmp_path: Path) -> tuple[Path, Path]:
    main = make_repo(tmp_path)
    tree = tmp_path / "tree"
    git("worktree", "add", "-q", "-b", "side", str(tree), cwd=main)
    return main, tree


@pytest.mark.parametrize("name", ["loop.yml", "loop.local.yml"])
@pytest.mark.parametrize("where", ["checkout", "main checkout", "home"])
def test_without_the_reader_any_file_that_sets_the_list_refuses_naming_it(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, where: str, name: str
) -> None:
    main, tree = worktree(tmp_path)
    base = {"checkout": tree, "main checkout": main, "home": Path.home()}[where]
    path = base / ".agents" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("cloud:\n  env: x\nharnesses: [claude, codex]\n")
    no_reader(monkeypatch)
    with pytest.raises(cc.NotAllowed) as refused:
        cc.refuse_unlisted(tree)
    assert str(path.resolve()) in str(refused.value)
    assert "omnigent-agents skill" in str(refused.value)


@pytest.mark.parametrize(
    "text",
    [
        "harnesses:\n- claude\n",
        "{harnesses: [claude]}\n",
        "{backend: native, harnesses: [codex]}\n",
        "  harnesses: [codex]\n",
        '"harn\\u0065sses": [codex]\n',
        '"harn\\x65sses": [codex]\n',
        '"harn\\U00000065sses": [codex]\n',
        '{"harn\\\n  esses": [codex]}\n',
        "? harnesses\n: [codex]\n",
        "\ufeffharnesses: [claude]\r\n",
        "# a note\u2028harnesses: [codex]\n",
        "{setup: mine.yml}\n",
        "  setup: mine.yml\n",
        "? setup\n: mine.yml\n",
        "setup: >-\n  mine.yml\n",
        "setup: mine\n  .yml\n",
        "setup: *file\n",
        "setup: gone.yml\n",
    ],
)
def test_without_the_reader_a_local_file_that_may_set_the_list_refuses(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    root = make_repo(tmp_path)
    (root / "mine.yml").write_text("harnesses: [codex]\n")
    (root / "mine").write_text("cloud:\n  env: x\n")
    (root / ".agents/loop.local.yml").write_bytes(text.encode())
    no_reader(monkeypatch)
    with pytest.raises(cc.NotAllowed):
        cc.refuse_unlisted(root)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "# harnesses: [claude]\n  # setup: {\ncloud:\n  env: x\n",
        "cloud:\n  setup_script: .agents/scripts/cloud-setup.sh\n",
        "setup: none.yml  # mine\ncloud:\n  env: x\n",
        "\ufeff# harnesses: [claude]\ncloud:\n  env: x\n",
    ],
)
def test_without_the_reader_a_local_file_that_cannot_set_the_list_goes_on(
    tmp_path: Path, world: World, text: str
) -> None:
    root = make_repo(tmp_path)
    (root / "none.yml").write_text("cloud:\n  env: y\n")
    (root / ".agents/loop.local.yml").write_text(text)
    assert cc.list_file(root) is None


def test_without_the_reader_setup_is_judged_in_a_local_file_only_as_the_reader_reads_it(
    tmp_path: Path, world: World
) -> None:
    root = make_repo(tmp_path)
    (root / ".agents/loop.yml").write_text("cloud:\n  setup: true\n")
    assert cc.list_file(root) is None


def test_without_the_reader_the_packs_own_loop_file_goes_on(tmp_path: Path, world: World) -> None:
    root = make_repo(tmp_path)
    own = Path(__file__).resolve().parents[2] / ".agents/loop.yml"
    (root / ".agents/loop.yml").write_bytes(own.read_bytes())
    assert cc.list_file(root) is None


def test_without_the_reader_a_dangling_link_is_no_file(tmp_path: Path, world: World) -> None:
    root = make_repo(tmp_path)
    (root / ".agents/loop.local.yml").symlink_to("missing")
    assert cc.list_file(root) is None


@pytest.mark.parametrize("named", ["mine.yml", "'mine.yml'  # my own"])
def test_without_the_reader_the_setup_file_a_checkout_names_is_looked_at_too(
    tmp_path: Path, world: World, named: str
) -> None:
    root = make_repo(tmp_path)
    (root / ".agents/loop.local.yml").write_text(f"setup: {named}\n")
    (root / "mine.yml").write_text("cloud:\n  env: x\n")
    assert cc.list_file(root) is None
    (root / "mine.yml").write_text("harnesses: [codex]\n")
    assert cc.list_file(root) == root.resolve() / "mine.yml"


def test_without_the_reader_a_file_that_is_not_utf8_refuses(tmp_path: Path, world: World) -> None:
    root = make_repo(tmp_path)
    (root / ".agents/loop.yml").write_bytes(b"cloud:\n  env: caf\xe9\n")
    assert cc.list_file(root) == root.resolve() / ".agents/loop.yml"


def test_without_the_reader_the_homes_setup_key_is_not_followed_as_the_reader_does_not(
    tmp_path: Path, world: World
) -> None:
    root = make_repo(tmp_path)
    (Path.home() / ".agents").mkdir(parents=True)
    (Path.home() / ".agents/loop.local.yml").write_text("setup: other.yml\n")
    (Path.home() / "other.yml").write_text("harnesses: [codex]\n")
    assert cc.list_file(root) is None


def test_without_the_reader_a_config_file_that_cannot_be_read_refuses(
    tmp_path: Path, world: World
) -> None:
    root = make_repo(tmp_path)
    (root / ".agents/loop.yml").mkdir()
    assert cc.list_file(root) == root.resolve() / ".agents/loop.yml"


@pytest.mark.skipif(shutil.which("script") is None, reason="needs util-linux or BSD script")
def test_without_the_reader_and_with_no_list_start_goes_on_saying_nothing_of_it(
    tmp_path: Path, world: World, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    root, task = pinned_repo(tmp_path)
    no_reader(monkeypatch)
    assert cc.start(str(task), path=str(root)) == 0
    assert "harnesses" not in capfd.readouterr().err


@pytest.mark.parametrize("reader", [True, False], ids=["reader", "no-reader"])
def test_setup_changes_and_launches_nothing_where_claude_is_not_allowed(
    tmp_path: Path,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    reader: bool,
) -> None:
    root = make_repo(tmp_path)
    path = listed("harnesses: [codex]\n")
    if not reader:
        no_reader(monkeypatch)
    assert run_setup(root) == 1
    assert str(path) in capfd.readouterr().err
    assert world.requests == []
    assert not (root / ".claude/settings.local.json").exists()
    assert not (world.log / "claude-args").exists()  # type: ignore[attr-defined]


def test_every_session_launch_checks_the_list(tmp_path: Path, world: World) -> None:
    """The one place ``start``, ``run`` and ``setup``'s proof all go through."""
    root, _ = pinned_repo(tmp_path)
    listed("harnesses: [codex]\n")

    def never(*_: object, **__: object) -> subprocess.CompletedProcess:
        raise AssertionError("nothing may run")

    with pytest.raises(cc.NotAllowed):
        cc.start_session("task", root, "unpushed", never, cc.Out())
