"""#4919: this repo runs its own packs, so a pin in `apm.yml` that falls far behind the packs on main fails here.

Main holds each package's last released version in `<package>/apm.yml`, so the check needs no network. A pin may trail
by `MAX_LAG` patch releases (the dev line releases often, and a bump PR needs time to land) and never by a minor."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPOSITORY = Path(__file__).resolve().parents[1]
MAX_LAG = 30
PIN = re.compile(r"^kzarzycki/agent-skills/(?P<package>[a-z-]+)$")
TAG = re.compile(r"^(?P<package>[a-z-]+)-v(?P<version>\d+\.\d+\.\d+)-dev$")


def version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def pins() -> list[tuple[str, str, tuple[int, ...]]]:
    """Each (package, ref, version) this repo's own apm.yml pins from this repository."""
    found = []
    for entry in yaml.safe_load((REPOSITORY / "apm.yml").read_text())["dependencies"]["apm"]:
        match = PIN.match(entry["git"])
        if match is None:
            continue
        tag = TAG.match(entry["ref"])
        assert tag and tag["package"] == match["package"], (
            f"{entry['git']} pins {entry['ref']}, not <package>-vX.Y.Z-dev"
        )
        found.append((match["package"], entry["ref"], version(tag["version"])))
    return found


def test_apm_pins_name_packages_that_exist() -> None:
    """A retired package (engineering-hooks) has no folder on main, so a pin of it fails here."""
    pinned = pins()
    assert pinned
    for package, ref, _ in pinned:
        assert (REPOSITORY / package / "apm.yml").is_file(), f"{ref}: no {package}/ package on main"


def test_apm_pins_are_not_far_behind_main() -> None:
    for package, ref, pinned in pins():
        current = version(yaml.safe_load((REPOSITORY / package / "apm.yml").read_text())["version"])
        assert pinned[:2] == current[:2], (
            f"{ref} is a different minor line from {package} {current}: bump it in apm.yml"
        )
        assert current[2] - pinned[2] <= MAX_LAG, (
            f"{ref} trails {package} {'.'.join(map(str, current))} by more than {MAX_LAG} releases: "
            "bump the pins in apm.yml, run mise run agent:sync and commit its output"
        )
