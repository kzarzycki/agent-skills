#!/usr/bin/env python3
"""Keep agy's network secrets fresh in each Claude cloud environment that opts in to agy proxy auth (#4655).

    python3 scripts/agy_cloud_token.py [--checkout PATH]...

Run on the host that holds the owner's agy login, about every 30 minutes (an Omnigent scheduled task, as
engineering-loop's `cloud_verifier.py seed` runs). Each `--checkout` (default: the current directory) names an
environment through its committed `.claude/claude-cloud-environment.json`: one with `"agy_proxy_auth": true` is opted
in, and its environment is the one `omnigent_agent.py claude-cloud-env` resolves for it (`environment_name`: the loop
config's `cloud.envs.<owner/repo>` or `cloud.env`, else the definition's `name`, else the repository's). Every other
checkout is skipped, its environment untouched.

It reads the host's agy login file (`~/.gemini/antigravity-cli/antigravity-oauth-token`: `auth_method`,
`id_token_email` and a `token` object of Go's oauth2 shape, `access_token` and `expiry` in RFC 3339 among its keys). When
the access token has
under `REFRESH_UNDER` left, it marks the file's token expired and runs `agy models`, which refreshes an expired file
login; a token that did not change, or has under `PUSH_MIN` left, stops the run (exit 1) before any secret changes,
so a stale token is never pushed as a fresh one. Then, per opted-in environment, it replaces the bearer network
secret on each of `AGY_SECRET_HOSTS` with the access token (`claude_cloud.Secrets.replace`): one secret per host.

The token stays in this process: never on a command line, in a file other than agy's own, in the output or in an
error message (each is masked). Exit 0 every environment updated, 1 the login or an environment failed (each named),
2 no checkout opts in.

Standard library only, plus `agy`, `git` and `claude` (the Claude Code login, for the environment API).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path


def _load(name: str):
    path = Path(__file__).resolve().with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"{__name__}_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CC = _load("claude_cloud")
ENVS = CC.ENVS
AGENT = _load("omnigent_agent")
Refused = ENVS.Refused
LOGIN = Path(".gemini/antigravity-cli/antigravity-oauth-token")  # under the home directory
# seconds left under which the login is refreshed: past the next 30-minute run
REFRESH_UNDER = 40 * 60
PUSH_MIN = 10 * 60  # seconds left under which a token is stale, never pushed
EXPIRED = "2000-01-01T00:00:00Z"  # a past `expiry`


def token_of(login: object) -> dict:
    """The login's `token` object, else {}."""
    token = login.get("token") if isinstance(login, dict) else None
    return token if isinstance(token, dict) else {}


def read_login(path: Path, say) -> tuple[dict, str, float]:
    """The login file, its access token and its expiry. Every token in it is handed to ``say`` first."""
    try:
        login = json.loads(path.read_text())
    except OSError:
        raise Refused(f"no agy login at ~/{LOGIN}: run `agy` on this host and sign in") from None
    except ValueError:
        raise Refused(f"~/{LOGIN} is not JSON: run `agy` on this host and sign in again") from None
    if not isinstance(login, dict):
        raise Refused(f"~/{LOGIN} is not an agy login: run `agy` on this host and sign in again")
    inner = token_of(login)
    for key in ("access_token", "refresh_token"):
        if isinstance(inner.get(key), str) and inner[key]:
            say.hide(inner[key])
    token = inner.get("access_token")
    if not isinstance(token, str) or not token:
        raise Refused(f"~/{LOGIN} holds no access token: run `agy` on this host and sign in again")
    try:
        expiry = datetime.fromisoformat(inner["expiry"]).timestamp()
    except (KeyError, ValueError, TypeError, OverflowError):
        raise Refused(
            f"~/{LOGIN} has no readable expiry, so its token can't be told fresh"
        ) from None
    return login, token, expiry


def mark_expired(path: Path, login: dict, token: str) -> None:
    """Rewrite the login with a past `token.expiry`, every other key as it is, in one atomic replace, so `agy models`
    refreshes it. A login agy changed meanwhile is left alone."""
    if token_of(json.loads(path.read_text())).get("access_token") != token:
        return
    marked = {**login, "token": {**token_of(login), "expiry": EXPIRED}}
    tmp = path.with_name(f".{path.name}.refresh")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        json.dump(marked, out)
    os.replace(tmp, path)


def fresh_token(
    home: Path,
    run: Callable[..., object],
    say,
    clock: Callable[[], float] = time.time,
) -> tuple[str, float]:
    """The host login's access token and its expiry, refreshed first when it has under ``REFRESH_UNDER`` left."""
    path = home / LOGIN
    login, token, expiry = read_login(path, say)
    if expiry - clock() >= REFRESH_UNDER:
        return token, expiry
    agy = shutil.which("agy", path=f"{home / '.local/bin'}{os.pathsep}{os.environ.get('PATH', '')}")
    if not agy:
        raise Refused(
            "the agy login needs a refresh and agy is not on this host's PATH: install agy"
        )
    mark_expired(path, login, token)
    done = run(
        agy,
        "models",
        check=False,
        env={**os.environ, "HOME": str(home), "AGY_CLI_FORCE_FILE_TOKEN_STORAGE": "1"},
    )
    _, new, expiry = read_login(path, say)
    left = expiry - clock()
    if new == token or left < PUSH_MIN:
        raise Refused(
            f"the host's agy login did not refresh (`agy models` exited {done.returncode},"  # type: ignore[attr-defined]
            f" {max(0, int(left // 60))} min left): run `agy` on this host and sign in again; no secret was changed"
        )
    return new, expiry


def opted_in(checkouts: list[str], say) -> list[tuple[str, str]]:
    """``(checkout, environment name)`` for each checkout whose committed definition opts in to agy proxy auth."""
    found: list[tuple[str, str]] = []
    for path in checkouts:
        root = CC.checkout(path)
        text = ENVS.committed(root, ENVS.DEFINITION)
        definition = ENVS.definition_of(text) if text is not None else {}
        if definition.get(ENVS.AGY_OPT_IN) is not True:
            say(f"{root}: {ENVS.DEFINITION} does not opt in to agy proxy auth: skipped")
            continue
        name, _ = AGENT.environment_name(root, definition)
        if not name:
            raise Refused(
                f"{root} names no environment: set cloud.env (or cloud.envs.<owner/repo>) in its .agents/loop.yml"
            )
        found.append((str(root), name))
    return found


def refresh(
    checkouts: list[str],
    run: Callable[..., object] = CC._run,
    say=None,
    call: Callable[..., dict] | None = None,
    home: Path | None = None,
    clock: Callable[[], float] = time.time,
) -> int:
    say = say or CC.Out()
    try:
        targets = opted_in(checkouts or ["."], say)
        if not targets:
            say("no checkout opts in to agy proxy auth: nothing to refresh", err=True)
            return 2
        token, expiry = fresh_token(home or Path.home(), run, say, clock)
        auth = ENVS.headers(run, say.hide)
        envs = ENVS.environments(auth)
    except Refused as e:
        say(f"agy-cloud-token: {e}", err=True)
        return 1
    failed = []
    for root, name in targets:
        try:
            env = ENVS.named(envs, name)
            if env is None:
                raise Refused(f"no cloud environment named {name!r} on this host's claude login")
            secrets = CC.Secrets(auth, str(env["environment_id"]), call or ENVS.call)
            for host in ENVS.AGY_SECRET_HOSTS:
                secrets.replace(host, token)
            say(
                f"{name} ({env['environment_id']}): agy secrets set on {', '.join(ENVS.AGY_SECRET_HOSTS)},"
                f" token valid {int((expiry - clock()) // 60)} min"
            )
        except Refused as e:
            failed.append(name)
            say(f"agy-cloud-token: {name} (from {root}): {e}", err=True)
    if failed:
        say(f"agy-cloud-token: not updated: {', '.join(failed)}", err=True)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--checkout",
        action="append",
        default=[],
        help="a checkout whose definition names an environment (repeatable; default: .)",
    )
    args = p.parse_args(argv)
    say = CC.Out()
    try:
        return refresh(args.checkout, say=say)
    except Exception as e:  # noqa: BLE001 - an unforeseen error is printed masked, never as a raw traceback
        say(f"agy-cloud-token: {type(e).__name__}: {e}", err=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
