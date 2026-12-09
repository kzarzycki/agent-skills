#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""The loop's operational config: one resolver for the `loop.yml` files, with where each value came from.

    uv run loop_config.py show   [--repo DIR] [--setup FILE] [--role ROLE [--size S] [--risk R]] [--model ID] [--effort E] [--harness H] [--env NAME]
    uv run loop_config.py check  [--repo DIR] [--setup FILE]
    uv run loop_config.py export [--repo DIR] [--setup FILE]

Layers, lowest first: the built-in defaults (no model id), `~/.agents/loop.yml` (the setup), `~/.agents/loop.local.yml`
(this machine), `<repo>/.agents/loop.yml` (the repo), `<repo>/.agents/loop.local.yml` (this checkout), then flags.
`setup: <file>` in the checkout's file, or `--setup`, replaces the setup file for that checkout. `show` prints the
effective config with each leaf's source, `check` validates every file strictly (exit 1), `export` prints the setup
file without host keys or secret-looking values, for a cloud VM's `~/.agents/loop.yml`. omnigent-agents' SKILL.md has the
schema; the Python API is `load_config`, `resolve`, `for_harness`, `cloud_env` and `watched_files`.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

HARNESSES = ("claude", "claude-cloud", "codex", "agy")
ROLES = ("lead", "worker", "verifier", "helper")
SIZES = ("XS", "S", "M", "L", "XL")
RISKS = ("low", "medium", "high", "critical")
ATTRS = ("harness", "model", "effort", "autocompact", "tools", "session", "fallback")
# the layers, lowest first; `defaults` names no model, so with nothing set the harness's own config decides
LAYERS = ("defaults", "setup", "machine", "repo", "checkout", "flag")
DEFAULTS: dict[str, Any] = {}
SETUP_FILE = Path(".agents") / "loop.yml"
# the variable a cloud environment carries the setup's export in (base64), which the VM writes to ~/.agents/loop.yml
SNAPSHOT_VAR = "AGENTS_LOOP_YML"
LOCAL_FILE = Path(".agents") / "loop.local.yml"
# repo policy keys: they belong in the repo policy file, never in an operational loop.yml
POLICY_KEYS = (
    "spec", "levels", "loop", "land", "risk", "select", "timeouts", "breakglass", "bot", "incubating",
    "signoff", "issue_lint", "tracker", "forge", "adapters", "practice", "plan", "policy",
)  # fmt: skip
SECRET_PREFIXES = (
    "ghp_",
    "gho_",
    "ghs_",
    "ghu_",
    "ghr_",
    "github_pat_",
    "glpat-",
    "sk-",
    "xox",
    "eyJ",
    "AKIA",
)
# an untagged token: 40+ characters of base64 or hex with no hyphen, holding lower case, upper case and digits; a model
# id (`vendor/family-tier-date`) has hyphens, so a long one stays
LONG_SECRET = re.compile(r"(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9])[A-Za-z0-9+/_=]{40,}")
REPO_SLUG = re.compile(r"[\w.-]+/[\w.-]+")


class ConfigError(Exception):
    """A config file that does not parse or does not validate: the message names the file and the key."""


# ── schema ─────────────────────────────────────────────────────────────────────────────────────────────────────────
# A node is a type word, a tuple of allowed words, a dict of keys, or ("map", key_check, node) / ("list", node).


def _text(where: str, value: Any) -> str | None:
    return (
        None if isinstance(value, str) and value.strip() else f"{where}: must be a non-empty string"
    )


def _size(where: str, value: Any) -> str | None:
    """A compaction window as Claude Code spells it (150000, 150k, 0.15M, a bare number up to 1000 as thousands),
    from 100k to 1M."""
    found = (
        re.fullmatch(r"(\d+(?:\.\d+)?)([kKmM]?)", str(value))
        if not isinstance(value, bool)
        else None
    )
    number = float(found[1]) if found else 0.0
    unit = found[2].lower() if found else ""
    tokens = number * (1e6 if unit == "m" else 1000 if unit == "k" or number <= 1000 else 1)
    return (
        None
        if 100_000 <= tokens <= 1_000_000
        else f"{where}: {value!r} is not a size from 100k to 1M, like 300k"
    )


FALLBACK = {"harness": HARNESSES, "model": _text, "effort": _text}
ENTRY: dict[str, Any] = {
    "harness": HARNESSES,
    "model": _text,
    "effort": _text,
    "autocompact": _size,
    "tools": _text,
    "session": _text,
    "fallback": ("list", FALLBACK),
}
ROLE = {**ENTRY, "by_size": ("map", SIZES, ENTRY), "by_risk": ("map", RISKS, ENTRY)}
SCHEMA: dict[str, Any] = {
    "setup": _text,
    "agents": {**ENTRY, **dict.fromkeys(ROLES, ROLE)},
    "cloud": {
        "worker": _text,
        "env": _text,
        "envs": ("map", REPO_SLUG, _text),
        "setup_script": _text,
    },
    # reserved for the host integration story: maps, checked as maps only
    "ledger": ("map", None, None),
    "host": ("map", None, None),
}


def _check(node: Any, value: Any, where: str, errors: list[str]) -> None:
    if value is None:  # a key with nothing after it (`agents:`) sets nothing
        return
    if callable(node):
        if error := node(where, value):
            errors.append(error)
    elif isinstance(node, tuple) and node[:1] == ("list",):
        if not isinstance(value, list):
            errors.append(f"{where}: must be a list")
            return
        for n, item in enumerate(value):
            if item is None:  # an empty list item (`- `, `[null]`) is no entry, never a skipped one
                errors.append(f"{where}[{n}]: must be a map, not empty")
                continue
            _check(node[1], item, f"{where}[{n}]", errors)
    elif isinstance(node, tuple) and node[:1] == ("map",):
        if not isinstance(value, dict):
            errors.append(f"{where}: must be a map")
            return
        _, keys, inner = node
        for key, item in value.items():
            if isinstance(keys, tuple) and key not in keys:
                errors.append(f"{where}.{key}: not one of {', '.join(keys)}")
            elif isinstance(keys, re.Pattern) and not keys.fullmatch(str(key)):
                errors.append(f"{where}.{key}: not an owner/repo name")
            elif inner is not None:
                _check(inner, item, f"{where}.{key}", errors)
    elif isinstance(node, tuple):
        if value not in node:
            errors.append(f"{where}: {value!r} is not one of {', '.join(node)}")
    elif isinstance(node, dict):
        if not isinstance(value, dict):
            errors.append(f"{where}: must be a map")
            return
        for key, item in value.items():
            if key not in node:
                near = difflib.get_close_matches(str(key), list(node), n=1)
                hint = f" (did you mean {near[0]}?)" if near else f" (known: {', '.join(node)})"
                errors.append(f"{where}.{key}: unknown key{hint}")
            else:
                _check(node[key], item, f"{where}.{key}", errors)


def validate(data: Any, where: str, layer: str) -> dict[str, Any]:
    """`data` checked against the schema for a file of `layer`; a `ConfigError` lists every problem."""
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{where}: must hold a map of keys, not {type(data).__name__}")
    errors: list[str] = []
    for key, value in data.items():
        if key in POLICY_KEYS:
            errors.append(
                f"{where}: {key} is a repo policy key: it belongs in the repo policy file, not in an operational loop.yml"
            )
        elif key == "setup" and layer != "checkout":
            errors.append(
                f"{where}: setup: is read only from <repo>/{LOCAL_FILE} (one checkout's escape hatch), never chained"
            )
        elif key not in SCHEMA:
            near = difflib.get_close_matches(str(key), list(SCHEMA), n=1)
            hint = f" (did you mean {near[0]}?)" if near else f" (known: {', '.join(SCHEMA)})"
            errors.append(f"{where}: {key}: unknown key{hint}")
        else:
            _check(SCHEMA[key], value, f"{where}: {key}", errors)
    if errors:
        raise ConfigError("\n".join(errors))
    return data


# ── parsing ────────────────────────────────────────────────────────────────────────────────────────────────────────


def _loader() -> Any:
    import yaml

    class Loader(yaml.SafeLoader):
        """YAML 1.2 booleans: only true/false, so a bare on/off/yes/no stays a string."""

    Loader.yaml_implicit_resolvers = {
        ch: [(tag, rx) for tag, rx in rs if tag != "tag:yaml.org,2002:bool"]
        for ch, rs in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    Loader.add_implicit_resolver(
        "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$"), list("tf")
    )
    return Loader


def parse(text: str, where: str) -> Any:
    """`text` as YAML 1.2. Where this interpreter has no PyYAML (a script run as plain python3), this file runs
    itself through uv, whose script header installs it, and hands the parse back as JSON."""
    try:
        import yaml
    except ImportError:
        return _parse_through_uv(text, where)
    try:
        return yaml.load(text, Loader=_loader())
    except yaml.YAMLError as e:
        raise ConfigError(f"{where}: not YAML: {e}") from None


def _parse_through_uv(text: str, where: str) -> Any:
    try:
        done = subprocess.run(
            ["uv", "run", "-q", "--script", str(Path(__file__).resolve()), "parse", where],
            input=text,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ConfigError(f"{where}: no PyYAML here and uv could not run to read it: {e}") from None
    if done.returncode:
        raise ConfigError(done.stderr.strip() or f"{where}: not read (uv exited {done.returncode})")
    return json.loads(done.stdout)


# ── layers ─────────────────────────────────────────────────────────────────────────────────────────────────────────


class Layer:
    """One layer: its name (`LAYERS`), its source as `show` prints it, and its validated data."""

    def __init__(self, name: str, path: str, data: dict[str, Any]) -> None:
        self.name, self.path, self.data = name, path, data


class Config:
    """The layers, lowest first (the flag layer last), and every file looked for, present or not. A plain class, not a
    dataclass: a caller loads this file by path, where a dataclass would need it registered in sys.modules."""

    def __init__(self, layers: list[Layer], files: list[str] | None = None) -> None:
        self.layers, self.files = layers, files or []

    def value(self, *path: str) -> tuple[Any, str]:
        """The highest layer's value at `path` and its source, else (None, "")."""
        for layer in reversed(self.layers):
            node: Any = layer.data
            for key in path:
                node = node.get(key) if isinstance(node, dict) else None
            if node is not None:
                return node, layer.path
        return None, ""

    def leaves(self) -> list[tuple[str, Any, str]]:
        """Every leaf any layer sets, with the value and source the highest layer gives it. A key with nothing after
        it (`model:`) sets nothing, as in `value` and `resolve`, so it never hides a lower layer's value."""
        seen: dict[str, tuple[Any, str]] = {}

        def walk(node: Any, at: list[str], source: str) -> None:
            if isinstance(node, dict):
                for key, item in node.items():
                    walk(item, [*at, str(key)], source)
            elif node is not None:
                seen[".".join(at)] = (node, source)

        for layer in self.layers:
            walk(layer.data, [], layer.path)
        return [(k, v, s) for k, (v, s) in sorted(seen.items())]


def home_dir(home: Path | None = None) -> Path:
    return home if home is not None else Path.home()


def watched_files(home: Path | None = None) -> list[Path]:
    """The setup's files a long-running reader reloads on: `~/.agents/loop.yml` and `~/.agents/loop.local.yml`."""
    return [home_dir(home) / SETUP_FILE, home_dir(home) / LOCAL_FILE]


def _read_file(path: Path) -> str | None:
    try:
        return path.read_text()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise ConfigError(f"{path}: not readable: {e}") from None


def load_config(
    repo: str | Path | None = None,
    setup: str | Path | None = None,
    flags: dict[str, Any] | None = None,
    read: Callable[[Path], str | None] | None = None,
    home: Path | None = None,
) -> Config:
    """Every layer, read and validated: a file that is not there is no layer, one that does not parse or validate is
    a `ConfigError`. `repo` is the checkout's root (None: no repo layers); `read` reads a repo file by its path under
    the root (another host's checkout), else the files are read here. `setup` (the `--setup` flag) beats the checkout's
    `setup:`, and both replace `~/.agents/loop.yml`. `flags` (`model`, `effort`, `harness`, `env`) are the top layer."""
    home = home_dir(home)
    root = Path(repo) if repo else None

    def repo_text(rel: Path) -> str | None:
        if root is None:
            return None
        return read(rel) if read else _read_file(root / rel)

    found: dict[str, tuple[str, str | None]] = {}
    found["checkout"] = (str(root / LOCAL_FILE) if root else "", repo_text(LOCAL_FILE))
    found["repo"] = (str(root / SETUP_FILE) if root else "", repo_text(SETUP_FILE))
    found["machine"] = (str(home / LOCAL_FILE), _read_file(home / LOCAL_FILE))
    data = {
        name: validate(parse(text, where), where, name)
        for name, (where, text) in found.items()
        if text is not None
    }
    chosen = setup or (data.get("checkout") or {}).get("setup")
    if chosen:
        path = Path(str(chosen)).expanduser()
        if not path.is_absolute() and root is not None and not setup:
            path = root / path
        text = _read_file(path)
        if text is None:
            source = "--setup" if setup else found["checkout"][0]
            raise ConfigError(f"{source}: the setup file {path} is not there")
        found["setup"] = (str(path), text)
    else:
        found["setup"] = (str(home / SETUP_FILE), _read_file(home / SETUP_FILE))
    if found["setup"][1] is not None:
        data["setup"] = validate(
            parse(found["setup"][1], found["setup"][0]), found["setup"][0], "setup"
        )
    layers = [Layer("defaults", "defaults", DEFAULTS)]
    layers += [Layer(n, found[n][0], data[n]) for n in LAYERS[1:5] if n in data]
    flag = {k: v for k, v in (flags or {}).items() if v}
    if flag:
        layers.append(Layer("flag", "flag", _flag_tree(flag)))
    files = [found[n][0] for n in LAYERS[1:5] if found[n][0]]
    return Config(layers, files)


def _flag_tree(flags: dict[str, Any]) -> dict[str, Any]:
    tree: dict[str, Any] = {}
    agents = {k: flags[k] for k in ("harness", "model", "effort") if flags.get(k)}
    if agents:
        tree["agents"] = agents
    if flags.get("env"):
        tree["cloud"] = {"env": flags["env"]}
    return tree


# ── resolution ─────────────────────────────────────────────────────────────────────────────────────────────────────


def resolve(
    config: Config,
    role: str,
    job: Callable[[], dict[str, str | None]] = dict,
    flags: dict[str, Any] | None = None,
) -> dict[str, tuple[Any, str]]:
    """Each of `ATTRS` for `role` as (value, source), source `harness` where nothing sets it (the harness's own
    config decides). Layer first: the highest layer that sets the attribute anywhere that applies wins; within one
    layer the deepest scope wins, a `by_risk` or `by_size` entry `job()` matches (`by_risk` over `by_size` when both do), then the
    role's block, then the top of `agents:`. So a lower layer's `by_risk` entry never beats a higher layer's role value.
    `job()` is asked only where some layer's role block has a `by_` entry. `flags` beat every layer."""
    attrs: dict[str, str | None] | None = None

    def scopes(agents: dict[str, Any]) -> list[dict[str, Any]]:
        nonlocal attrs
        block = agents.get(role) if isinstance(agents.get(role), dict) else {}
        deeper = []
        for key in ("size", "risk"):
            entries = block.get(f"by_{key}")
            if isinstance(entries, dict) and entries:
                if attrs is None:
                    attrs = job()
                if isinstance(hit := entries.get((attrs or {}).get(key)), dict):
                    deeper.append(hit)
        return [*reversed(deeper), block, agents]  # deepest first

    out: dict[str, tuple[Any, str]] = {}
    for attr in ATTRS:
        if (flags or {}).get(attr):
            out[attr] = (flags[attr], "flag")  # type: ignore[index]
            continue
        out[attr] = (None, "harness")
        for layer in reversed(config.layers):
            agents = layer.data.get("agents")
            if not isinstance(agents, dict):
                continue
            hit = next((s[attr] for s in scopes(agents) if s.get(attr) not in (None, "", [])), None)
            if hit is not None:
                out[attr] = (hit, layer.name)
                break
    return out


def for_harness(
    resolved: dict[str, tuple[Any, str]], harness: str
) -> tuple[str | None, str | None, str]:
    """The model and effort `resolved` names for running on `harness`, and their source: the role's own where its harness is
    `harness` (or it names none), else the first `fallback` entry on `harness`, else nothing."""
    own = resolved.get("harness", (None, ""))[0]
    if own in (None, harness):
        return resolved["model"][0], resolved["effort"][0], resolved["model"][1]
    for entry in resolved.get("fallback", (None, ""))[0] or []:
        if isinstance(entry, dict) and entry.get("harness") == harness:
            return entry.get("model"), entry.get("effort"), f"{resolved['fallback'][1]} fallback"
    return None, None, "harness"


def cloud_env(config: Config, slug: str = "") -> tuple[str, str]:
    """The cloud environment a session of repo `slug` (owner/repo) runs in and its source: the `--env` flag, else
    the highest layer's `cloud.envs.<slug>` or `cloud.env` (within a layer the repo's own entry first); ("", "") for
    none, which a caller refuses: nothing falls back to the account's default environment."""
    for layer in reversed(config.layers):
        cloud = layer.data.get("cloud") if isinstance(layer.data.get("cloud"), dict) else {}
        envs = cloud.get("envs") if isinstance(cloud.get("envs"), dict) else {}
        if slug and envs.get(slug):
            return str(envs[slug]), f"{layer.path} (cloud.envs.{slug})"
        if cloud.get("env"):
            return str(cloud["env"]), f"{layer.path} (cloud.env)"
    return "", ""


# ── export ─────────────────────────────────────────────────────────────────────────────────────────────────────────


def looks_secret(value: Any) -> bool:
    return isinstance(value, str) and (
        value.startswith(SECRET_PREFIXES) or bool(LONG_SECRET.fullmatch(value))
    )


def export(config: Config) -> tuple[str, list[str]]:
    """The setup layer as YAML for a cloud VM's `~/.agents/loop.yml`, and the dotted keys left out: `host` (this host's
    own) and every value that looks like a token. This machine's and the checkout's files stay here: they are this
    machine's, and a launcher passes what they resolve as flags."""
    setup = next((layer for layer in config.layers if layer.name == "setup"), None)
    dropped: list[str] = []

    def clean(node: Any, at: str) -> Any:
        if isinstance(node, dict):
            kept = {}
            for key, item in node.items():
                where = f"{at}.{key}" if at else str(key)
                if not at and key == "host":
                    dropped.append(where)
                    continue
                value = clean(item, where)
                if value is not _DROP:
                    kept[key] = value
            return kept
        if isinstance(node, list):
            return [
                v for i, item in enumerate(node) if (v := clean(item, f"{at}[{i}]")) is not _DROP
            ]
        if looks_secret(node):
            dropped.append(at)
            return _DROP
        return node

    data = clean(setup.data, "") if setup else {}
    head = f"# loop_config.py export of {setup.path if setup else 'no setup file'}: the setup for a cloud VM\n"
    try:
        import yaml

        body = yaml.safe_dump(data, sort_keys=False, default_flow_style=False) if data else ""
    except ImportError:  # JSON is YAML 1.2: the same data, read back the same
        body = json.dumps(data, indent=2) + "\n" if data else ""
    return head + body, dropped


_DROP = object()


# ── CLI ────────────────────────────────────────────────────────────────────────────────────────────────────────────


def repo_root(start: str | Path | None) -> Path | None:
    """The checkout holding `start` (the working directory by default), else None."""
    done = subprocess.run(
        ["git", "-C", str(start or "."), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    return Path(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else None


def _show_value(value: Any) -> str:
    return (
        json.dumps(value) if isinstance(value, (list, dict, bool)) or value is None else str(value)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("show", "the effective config, each leaf with its source"),
        ("check", "validate every file strictly: exit 1 on any problem"),
        (
            "export",
            "the setup file for a cloud VM's ~/.agents/loop.yml, without host keys or secret-looking values",
        ),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument(
            "--repo", help="the checkout (default: the one holding the working directory)"
        )
        p.add_argument("--setup", help="a setup file in place of ~/.agents/loop.yml")
        if name == "show":
            p.add_argument("--role", choices=ROLES, help="also print what this role resolves")
            p.add_argument("--size", choices=SIZES)
            p.add_argument("--risk", choices=RISKS)
            p.add_argument("--model")
            p.add_argument("--effort")
            p.add_argument("--harness", choices=HARNESSES)
            p.add_argument("--env", help="the cloud environment, beating cloud.env")
    parse_p = sub.add_parser("parse", help=argparse.SUPPRESS)
    parse_p.add_argument("where")
    args = parser.parse_args(argv)
    try:
        import yaml  # noqa: F401
    except ImportError:  # run as plain python3: uv's run of this file's header has PyYAML
        return subprocess.run(
            ["uv", "run", "-q", "--script", __file__, *(argv or sys.argv[1:])], check=False
        ).returncode
    if args.command == "parse":
        try:
            print(json.dumps(parse(sys.stdin.read(), args.where), default=str))
        except ConfigError as e:
            print(e, file=sys.stderr)
            return 1
        return 0
    root = Path(args.repo) if args.repo else repo_root(None)
    flags = {k: getattr(args, k, None) for k in ("model", "effort", "harness", "env")}
    try:
        config = load_config(root, args.setup, flags)
    except ConfigError as e:
        print(f"loop_config: {e}", file=sys.stderr)
        return 1 if args.command == "check" else 2
    if args.command == "check":
        read = [f for f in config.files if Path(f).is_file()]
        print(f"ok: {', '.join(read) if read else 'no loop.yml file'}")
        return 0
    if args.command == "export":
        text, dropped = export(config)
        if dropped:
            print(f"loop_config: left out of the export: {', '.join(dropped)}", file=sys.stderr)
        print(text, end="")
        return 0
    for key, value, source in config.leaves():
        print(f"{key}: {_show_value(value)}  # {source}")
    if args.role:
        job = lambda: {"size": args.size, "risk": args.risk}
        for attr, (value, source) in resolve(config, args.role, job).items():
            path = next((layer.path for layer in config.layers if layer.name == source), source)
            print(f"{args.role}.{attr}: {_show_value(value)}  # {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
