"""The install half of `release-check` (#2767): a released package installs alone.

A consumer pins one package and apm resolves its siblings from the refs in that package's `apm.yml`. A ref apm can't
resolve (a `^` range over prerelease-only tags) fails every lone install of the release, so the tag check installs the
tagged package alone in a scratch project with the apm the repository pins, and fails when it doesn't install.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
import tomllib
from collections.abc import Callable, Mapping
from pathlib import Path

import yaml

from tools.capability_pack.qualify import ConfigurationError, QualificationError
from tools.capability_pack.release import OWNER_REPO

APM_TOOL = "github:microsoft/apm"  # the key under mise.toml's [tools] that pins the apm a release is checked with
INSTALL_TIMEOUT = 600
_TAIL_LINES = 40


def pinned_apm(mise_toml: Path) -> str:
    """The apm version `mise.toml` pins under `[tools]`, as a version string or a table's `version`, or
    ConfigurationError when it pins none."""
    try:
        tools = tomllib.loads(mise_toml.read_text()).get("tools", {})
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigurationError(f"{mise_toml}: {error}") from error
    pin = tools.get(APM_TOOL) if isinstance(tools, dict) else None
    version = pin.get("version") if isinstance(pin, dict) else pin
    if not isinstance(version, str) or not version:
        raise ConfigurationError(f"{mise_toml}: no {APM_TOOL} pin")
    return version


Run = Callable[..., subprocess.CompletedProcess[str]]


def _apm_version(apm: str, env: Mapping[str, str] | None, run: Run) -> str:
    try:
        result = run(
            [apm, "--version"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env=None if env is None else dict(env),
        )
    except OSError as error:
        raise ConfigurationError(f"apm is required for the install check: {error}") from error
    match = re.search(r"\bversion[ \t]+(\S+)", result.stdout)
    if result.returncode != 0 or not match:
        raise ConfigurationError(
            f"`{apm} --version` failed ({result.returncode}): {result.stdout}{result.stderr}"
        )
    return match.group(1)


def check_installs_alone(
    package: str,
    tag: str,
    *,
    pinned: str,
    apm: str = "apm",
    env: Mapping[str, str] | None = None,
    run: Run = subprocess.run,
) -> str:
    """Install `package` at `tag`, alone, in a scratch project with apm `pinned`; return the line naming the pass, or
    raise QualificationError with the end of apm's output when it doesn't install."""
    version = _apm_version(apm, env, run)
    if version != pinned:
        raise ConfigurationError(
            f"the install check runs with the pinned apm {pinned}, but `{apm}` is {version}: run `mise install`"
        )
    with tempfile.TemporaryDirectory(prefix="release-install-") as scratch:
        project = Path(scratch)
        (project / "apm.yml").write_text(
            yaml.safe_dump(
                {
                    "name": "release-install-check",
                    "version": "0.0.0",
                    "targets": ["claude", "codex"],
                    "dependencies": {
                        "apm": [{"git": f"{OWNER_REPO}/{package}", "ref": tag}],
                        "mcp": [],
                    },
                },
                sort_keys=False,
            )
        )
        command = [apm, "install"]
        try:
            result = run(
                command,
                cwd=project,
                capture_output=True,
                text=True,
                check=False,
                timeout=INSTALL_TIMEOUT,
                env=None if env is None else dict(env),
            )
        except subprocess.TimeoutExpired as error:
            raise QualificationError(
                f"{package} at {tag} did not install alone within {INSTALL_TIMEOUT} s"
            ) from error
    if result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).splitlines()[-_TAIL_LINES:])
        raise QualificationError(
            f"{package} at {tag} does not install alone (apm {version}, `{' '.join(command)}` exit "
            f"{result.returncode}):\n{tail}"
        )
    return f"{package} at {tag} installs alone (apm {version}, exit 0)"
