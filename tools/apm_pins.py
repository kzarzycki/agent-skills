"""#5350: how far this repo's own `apm.yml` pins trail its releases, and the bump that brings them up.

    uv run python -m tools.apm_pins check   # exit 1 when a pin trails main by more than MAX_LAG releases
    uv run python -m tools.apm_pins plan    # decide whether to open a bump; writes `version=` to GITHUB_OUTPUT
    uv run python -m tools.apm_pins bump X.Y.Z  # move every pin in apm.yml to <package>-vX.Y.Z-dev

`.github/workflows/self-bump.yml` runs all three after each release. `check` is not a pytest assertion on the repo's
own pins: on a PR it failed release batches and any PR touching a package's `apm.yml`, none of which can fix the lag."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

REPOSITORY = Path(__file__).resolve().parents[1]
MAX_LAG = 30  # patch releases a pin may trail before the check goes red, and never a minor
BUMP_AT = 10  # releases behind at which a bump is opened, and an open one is replaced
BUMP_PREFIX = "claude/ready-pack-bump-"
PIN = re.compile(r"^kzarzycki/agent-skills/(?P<package>[a-z-]+)$")
TAG = re.compile(r"^(?P<package>[a-z-]+)-v(?P<version>\d+\.\d+\.\d+)-dev$")

Version = tuple[int, ...]


def version(text: str) -> Version:
    return tuple(int(part) for part in text.split("."))


def dotted(value: Version) -> str:
    return ".".join(map(str, value))


def pins(root: Path = REPOSITORY) -> list[tuple[str, str, Version]]:
    """Each (package, ref, version) `root`'s apm.yml pins from this repository."""
    found = []
    for entry in yaml.safe_load((root / "apm.yml").read_text())["dependencies"]["apm"]:
        match = PIN.match(entry["git"])
        if match is None:
            continue
        tag = TAG.match(entry["ref"])
        if not tag or tag["package"] != match["package"]:
            raise ValueError(f"{entry['git']} pins {entry['ref']}, not <package>-vX.Y.Z-dev")
        found.append((match["package"], entry["ref"], version(tag["version"])))
    return found


def behind(pinned: Version, current: Version, limit: int) -> bool:
    """Whether `pinned` is on another minor line than `current`, or more than `limit` patches behind it."""
    return pinned[:2] != current[:2] or current[2] - pinned[2] > limit


def too_far_behind(root: Path = REPOSITORY) -> list[str]:
    """One line per pin that trails its package's version on this checkout by more than MAX_LAG."""
    lines = []
    for package, ref, pinned in pins(root):
        current = version(yaml.safe_load((root / package / "apm.yml").read_text())["version"])
        if behind(pinned, current, MAX_LAG):
            lines.append(f"{ref} trails {package} {dotted(current)}")
    return lines


def newest_release(tags: list[str], packages: list[str]) -> Version | None:
    """The newest version every one of `packages` has a `-dev` tag for: a release still being tagged counts for none."""
    released: dict[str, set[Version]] = {package: set() for package in packages}
    for tag in tags:
        if (match := TAG.match(tag)) and match["package"] in released:
            released[match["package"]].add(version(match["version"]))
    common = set.intersection(*released.values()) if released else set()
    return max(common, default=None)


def plan(
    pinned: list[tuple[str, str, Version]], tags: list[str], branches: list[str]
) -> tuple[str, str]:
    """(version to bump to, or "" for none; why). `branches` are the remote's open bump branches."""
    newest = newest_release(tags, [package for package, _, _ in pinned])
    if newest is None:
        return "", "no release is tagged for every pinned package"
    oldest = min(value for _, _, value in pinned)
    if not behind(oldest, newest, BUMP_AT - 1):
        return "", f"the oldest pin {dotted(oldest)} is under {BUMP_AT} behind {dotted(newest)}"
    for branch in branches:
        match = TAG.match(branch.removeprefix(BUMP_PREFIX))
        if match and not behind(version(match["version"]), newest, BUMP_AT - 1):
            return "", f"a bump is already open on {branch}"
    return dotted(newest), f"the oldest pin {dotted(oldest)} trails {dotted(newest)}"


def bump(target: str, root: Path = REPOSITORY) -> None:
    """Rewrite each pin's ref in place, leaving the rest of apm.yml as written."""
    path = root / "apm.yml"
    text = path.read_text()
    for package, ref, _ in pins(root):
        text, count = re.subn(
            rf"(?m)^(\s*ref:\s*){re.escape(ref)}[ \t]*$", rf"\g<1>{package}-v{target}-dev", text
        )
        if not count:
            raise ValueError(f"apm.yml has no `ref: {ref}` line to rewrite")
    path.write_text(text)


def _lines(*arguments: str) -> list[str]:
    done = subprocess.run(
        ["git", *arguments], cwd=REPOSITORY, check=True, capture_output=True, text=True
    )
    return done.stdout.splitlines()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("plan")
    commands.add_parser("bump").add_argument("version")
    args = parser.parse_args(argv)
    if args.command == "check":
        lagging = too_far_behind()
        for line in lagging:
            print(f"::error::{line} by more than {MAX_LAG} releases: land the open bump PR")
        return 1 if lagging else 0
    if args.command == "plan":
        heads = _lines("ls-remote", "--heads", "origin", f"refs/heads/{BUMP_PREFIX}*")
        target, why = plan(
            pins(), _lines("tag", "--list"), [line.split("refs/heads/", 1)[1] for line in heads]
        )
        print(f"self-bump: {why}")
        with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as output:
            output.write(f"version={target}\n")
        return 0
    bump(args.version)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
