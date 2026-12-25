#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Select the tests a change affects from a repo's declared targets; any language, any runner.

    uv run select_affected.py (--base <ref> | --files <path>... | paths on stdin)
        [--config <file>] [--format json|lines|args] [--template <t>] [--full-token <t>]

references/select-affected.md has the config, the output and how to wire it into `checks.changed`.
When it can't tell, the answer is `full`. Exit 0 for any selection, 2 for a usage or config error
(which still prints a `full` answer for a bad config).
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple

import yaml

CONFIG = ".agents/affected-tests.yml"
FULL_TOKEN = "__FULL__"
PLACEHOLDER = re.compile(r"\{(\*\*)?([A-Za-z_]\w*)\}")
TOKEN = re.compile(r"\{\*\*[A-Za-z_]\w*\}/?|\{[A-Za-z_]\w*\}|\*\*/|\*\*|\*|\?")


class ConfigError(Exception):
    pass


class GitError(Exception):
    pass


class Rule(NamedTuple):
    source: re.Pattern[str]
    test: str
    suite: str


class Target(NamedTuple):
    name: str
    paths: list[re.Pattern[str]]
    tests: list[str]
    depends_on: list[str]
    rules: list[Rule]


class Config(NamedTuple):
    full: list[re.Pattern[str]]
    ignore: list[re.Pattern[str]]
    targets: list[Target]


def compile_glob(glob: str) -> re.Pattern[str]:
    """A path glob: `*` and `?` stay inside a segment, `**` crosses them, `{x}` captures part of a
    segment and `{**x}/` any number of directories; everything else, `[` included, is literal."""
    if glob.endswith("/"):
        glob += "**"
    if "{" in TOKEN.sub("", glob) or "}" in TOKEN.sub("", glob):
        # `{a,b}` would be literal and match nothing, so a full_suite_globs entry would never fire
        raise ConfigError(f"{glob}: braces only name a placeholder, list each alternative")
    out, seen, at = [], set(), 0
    for match in TOKEN.finditer(glob):
        out.append(re.escape(glob[at : match.start()]))
        at, token = match.end(), match.group()
        if token == "**/":
            out.append("(?:.*/)?")
        elif token == "**":
            out.append(".*")
        elif token == "*":
            out.append("[^/]*")
        elif token == "?":
            out.append("[^/]")
        else:
            deep, name = PLACEHOLDER.match(token).groups()
            body = f"(?P={name})" if name in seen else f"(?P<{name}>{'.+' if deep else '[^/]+'})"
            seen.add(name)
            if deep and token.endswith("/"):
                out.append(f"(?:{body}/)?")
            else:
                out.append(body + ("/" if token.endswith("/") else ""))
    out.append(re.escape(glob[at:]))
    return re.compile("".join(out), re.DOTALL)


def matches(path: str, globs: list[re.Pattern[str]]) -> bool:
    return any(glob.fullmatch(path) for glob in globs)


def fill(template: str, values: dict[str, str | None]) -> str:
    """`template` with each placeholder replaced; an empty `{**x}/` takes its slash with it."""

    def replace(match: re.Match[str]) -> str:
        value = values[match.group(1)]
        return value + match.group(2) if value else ""

    return re.sub(r"\{(?:\*\*)?([A-Za-z_]\w*)\}(/?)", replace, template)


class UniqueKeys(yaml.SafeLoader):
    """A repeated key would silently drop the first one's paths."""


def _mapping(loader: UniqueKeys, node: yaml.MappingNode) -> dict[Any, Any]:
    keys = [loader.construct_object(key, deep=True) for key, _ in node.value]
    repeated = sorted({str(key) for key in keys if keys.count(key) > 1})
    if repeated:
        raise ConfigError(f"repeated key: {', '.join(repeated)}")
    return loader.construct_mapping(node, deep=True)


UniqueKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def table(value: Any, where: str, required: tuple[str, ...], optional: tuple[str, ...]) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a mapping")
    unknown = sorted(str(key) for key in value if key not in required + optional)
    if unknown:
        raise ConfigError(f"{where} has an unknown key: {', '.join(unknown)}")
    missing = [key for key in required if key not in value]
    if missing:
        raise ConfigError(f"{where} lacks: {', '.join(missing)}")
    return value


def strings(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"{where} must be a list of non-empty strings")
    return value


def string(value: Any, where: str) -> str:
    return strings([value], where)[0]


def globs(value: Any, where: str) -> list[re.Pattern[str]]:
    try:
        return [compile_glob(glob) for glob in strings(value, where)]
    except re.error as error:
        raise ConfigError(f"{where}: {error}") from error


def rule(value: Any, where: str) -> Rule:
    keys = table(value, where, ("source", "test"), ("suite",))
    source = string(keys["source"], f"{where}.source")
    test = string(keys["test"], f"{where}.test")
    suite = string(keys.get("suite", test), f"{where}.suite")
    names = {name for _, name in PLACEHOLDER.findall(source)}
    unknown = sorted({name for _, name in PLACEHOLDER.findall(test + suite)} - names)
    if unknown:
        raise ConfigError(f"{where} uses a placeholder its source lacks: {', '.join(unknown)}")
    return Rule(globs([source], f"{where}.source")[0], test, suite)


def load(path: Path) -> Config:
    try:
        raw = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueKeys)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, TypeError) as error:
        raise ConfigError(f"can't read {path}: {' '.join(str(error).split())}") from error
    top = table(raw, "the config", ("targets",), ("full_suite_globs", "ignore_globs"))
    if not isinstance(top["targets"], list) or not top["targets"]:
        raise ConfigError("targets must be a non-empty list")
    targets = []
    for index, value in enumerate(top["targets"]):
        where = f"targets[{index}]"
        keys = table(value, where, ("name", "paths", "tests"), ("depends_on", "naming_rules"))
        rules = keys.get("naming_rules", [])
        if not isinstance(rules, list):
            raise ConfigError(f"{where}.naming_rules must be a list")
        targets.append(
            Target(
                string(keys["name"], f"{where}.name"),
                globs(keys["paths"], f"{where}.paths"),
                strings(keys["tests"], f"{where}.tests"),
                strings(keys.get("depends_on", []), f"{where}.depends_on"),
                [rule(r, f"{where}.naming_rules[{i}]") for i, r in enumerate(rules)],
            )
        )
    names = [target.name for target in targets]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ConfigError(f"two targets are named: {', '.join(repeated)}")
    unknown = sorted({d for target in targets for d in target.depends_on} - set(names))
    if unknown:
        raise ConfigError(f"depends_on names no target: {', '.join(unknown)}")
    return Config(
        globs(top.get("full_suite_globs", []), "full_suite_globs"),
        globs(top.get("ignore_globs", []), "ignore_globs"),
        targets,
    )


def git(root: Path, *args: str) -> str:
    try:
        run = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            check=False,
            encoding="utf-8",
            errors="surrogateescape",
        )
    except OSError as error:
        raise GitError(str(error)) from error
    if run.returncode:
        raise GitError(run.stderr.strip() or f"git {args[0]} exited {run.returncode}")
    return run.stdout


def nul(output: str) -> list[str]:
    return [item for item in output.split("\0") if item]


def changed_since(root: Path, base: str) -> list[str]:
    """Commits since the merge base plus what is uncommitted or untracked; a move counts under
    both of its names."""
    merge_base = git(root, "merge-base", "--end-of-options", base, "HEAD").strip()
    diff = ("diff", "--name-only", "-z", "--no-renames", "--no-relative")
    tracked = git(root, *diff, "--ignore-submodules=none", merge_base, "--")
    untracked = git(root, "ls-files", "-z", "--others", "--exclude-standard")
    return sorted(set(nul(tracked) + nul(untracked)))


def repo_files(root: Path) -> list[str]:
    try:
        listed = nul(git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"))
    except GitError:
        listed = [path.relative_to(root).as_posix() for path in root.rglob("*")]
    return sorted(path for path in set(listed) if (root / path).is_file())


def result(
    mode: str,
    reason: str,
    targets: list[str] | None = None,
    suites: list[str] | None = None,
    unmapped: list[str] | None = None,
    suite_reasons: dict[str, list[str]] | None = None,
    full_files: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "mode": mode,
        "reason": reason,
        "targets": targets or [],
        "suites": suites or [],
        "unmapped": unmapped or [],
        "suite_reasons": suite_reasons or {},
        "full_files": full_files or [],
    }


def narrowed(root: Path, target: Target, files: list[str]) -> list[tuple[str, str]] | None:
    """The (suite, changed file) pairs the naming rules give for a target's changed files; None when any file has no
    rule whose test exists, so the target runs whole (a suite that doesn't exist runs no test)."""
    suites: list[tuple[str, str]] = []
    for path in files:
        found = []
        for naming in target.rules:
            match = naming.source.fullmatch(path)
            if match and (root / fill(naming.test, match.groupdict())).is_file():
                found.append(fill(naming.suite, match.groupdict()))
        if not found or not (root / path).is_file():
            return None
        suites += [(suite, path) for suite in found]
    return suites


def select(config: Config, root: Path, changed: list[str], config_path: str) -> dict[str, Any]:
    full, unmapped, causes = [], [], []
    direct: dict[str, list[str]] = {}
    for path in changed:
        owners = [target for target in config.targets if matches(path, target.paths)]
        if path == config_path:
            full.append(f"the selector's config changed: {path}")
            causes.append(path)
        elif matches(path, config.full):
            full.append(f"full_suite_globs matches {path}")
            causes.append(path)
        elif matches(path, config.ignore):
            continue
        elif owners:
            for target in owners:
                direct.setdefault(target.name, []).append(path)
        else:
            unmapped.append(path)
    if unmapped:
        full.append(f"no target or ignore glob matches {', '.join(unmapped)}")
    if full:
        return result("full", "; ".join(full), unmapped=unmapped, full_files=causes + unmapped)
    if not direct:
        return result("none", "every changed file is ignored" if changed else "no file changed")

    # each dependent, with the changed targets it depends on
    dependents: dict[str, list[str]] = {}
    for origin in (t.name for t in config.targets if t.name in direct):
        queue, seen = [origin], set()
        while queue:
            name = queue.pop()
            for target in config.targets:
                if name in target.depends_on and target.name not in seen:
                    seen.add(target.name)
                    queue.append(target.name)
                    dependents.setdefault(target.name, []).append(origin)

    names: list[str] = []
    reasons: dict[str, list[str]] = {}

    def pick(suite: str, why: str) -> None:
        if why not in reasons.setdefault(suite, []):
            reasons[suite].append(why)

    changed_files = list(dict.fromkeys(path for files in direct.values() for path in files))
    listed: list[str] | None = None
    for target in config.targets:
        if target.name not in direct and target.name not in dependents:
            continue
        names.append(target.name)
        own = None
        if target.name not in dependents:
            own = narrowed(root, target, direct[target.name])
        if own is not None:
            for suite, path in own:
                pick(suite, f"naming rule of {target.name} for {path}")
            continue
        why = (
            [f"{target.name} changed: {', '.join(direct[target.name])}"]
            if target.name in direct
            else []
        )
        why += [
            f"{target.name} depends on {origin}, changed: {', '.join(direct[origin])}"
            for origin in dependents.get(target.name, [])
            if origin != target.name
        ]
        for entry in target.tests:
            found = [entry]
            if "*" in entry:
                listed = repo_files(root) if listed is None else listed
                pattern = compile_glob(entry)
                found = [path for path in listed if pattern.fullmatch(path)]
                if not found:
                    return result(
                        "full",
                        f"target {target.name}: tests glob {entry} matches no file",
                        full_files=changed_files,
                    )
            for suite in found:
                for reason in why:
                    pick(suite, reason)
    if not reasons:
        return result(
            "full",
            f"the affected targets declare no tests: {', '.join(names)}",
            full_files=changed_files,
        )
    changed_in = ", ".join(t.name for t in config.targets if t.name in direct)
    return result("selected", f"changed: {changed_in}", names, list(reasons), suite_reasons=reasons)


def render(answer: dict[str, Any], form: str, template: str, full_token: str) -> str:
    """Empty output means `none` only: `full` prints `full_token`, which no runner accepts."""
    if form == "json":
        return json.dumps(answer, indent=2)
    if answer["mode"] == "full":
        return full_token
    if form == "lines":
        return "\n".join(template.replace("{suite}", suite) for suite in answer["suites"])
    parts = shlex.split(template)
    return shlex.join(
        part.replace("{suite}", suite) for suite in answer["suites"] for part in parts
    )


def arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", help=f"default: {CONFIG} at the repo root")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--base", help="select for the changes since this ref's merge base")
    source.add_argument("--files", nargs="+", help="changed paths, relative to the repo root")
    parser.add_argument("--format", choices=("json", "lines", "args"), default="json")
    parser.add_argument("--template", default="{suite}", help="e.g. --only-testing:{suite}")
    parser.add_argument("--full-token", default=FULL_TOKEN, help="printed for `full`")
    # argparse reads `--template --only-testing:{suite}` as two options, so join them
    words = list(sys.argv[1:] if argv is None else argv)
    if "--template" in words[:-1]:
        at = words.index("--template")
        words[at : at + 2] = [f"--template={words[at + 1]}"]
    args = parser.parse_args(words)
    if "{suite}" not in args.template:
        parser.error("--template needs {suite}")
    try:
        shlex.split(args.template)
    except ValueError as error:
        parser.error(f"--template: {error}")
    if not args.full_token:
        parser.error("--full-token can't be empty, which means no test")
    if args.base is None and args.files is None and sys.stdin.isatty():
        parser.error("give --base, --files or paths on stdin")
    return args


def main(argv: list[str] | None = None) -> int:
    args = arguments(argv)
    try:
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").rstrip("\n"))
    except GitError:
        root = Path.cwd()
    path = Path(args.config).resolve() if args.config else root / CONFIG
    code = 0
    try:
        config = load(path)
        try:
            config_path = path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            config_path = ""
        if args.base is not None:
            answer = select(config, root, changed_since(root, args.base), config_path)
        else:
            given = args.files if args.files is not None else sys.stdin.read().splitlines()
            changed = [p.removeprefix("./") for p in given if p]
            if args.files is None and not changed:
                # an empty pipe is as likely a failed producer as an empty change
                answer = result("full", "no path on stdin")
            else:
                answer = select(config, root, changed, config_path)
    except ConfigError as error:
        answer, code = result("full", f"invalid config: {error}"), 2
    except GitError as error:
        answer = result("full", f"git failed: {' '.join(str(error).split())}")
    output = render(answer, args.format, args.template, args.full_token)
    if output:
        print(output)
    if args.format != "json" or code:
        print(f"select_affected: {answer['mode']}: {answer['reason']}", file=sys.stderr)
        for suite, why in answer["suite_reasons"].items():
            print(f"select_affected:   {suite}: {'; '.join(why)}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
