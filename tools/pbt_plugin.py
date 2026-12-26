"""Pytest plugin registering Hypothesis profiles (pr, verify, nightly) and fresh-seed logging.

Loaded via pyproject.toml `addopts` (`-p tools.pbt_plugin`) and imported from root `conftest.py`
so both repo runs and nested/isolated test runs using the repo's `addopts` have the profiles
registered before Hypothesis parses `--hypothesis-profile`.
"""

from __future__ import annotations

import secrets
import shlex
from typing import Any

import pytest
from hypothesis import HealthCheck, Verbosity, settings


def register_profiles() -> None:
    """Register the pr (default), verify, and nightly Hypothesis profiles."""
    settings.register_profile(
        "pr",
        max_examples=75,
        derandomize=True,
        deadline=None,
        suppress_health_check=[HealthCheck.too_slow],
    )
    settings.register_profile(
        "verify",
        max_examples=250,
        derandomize=False,
        deadline=None,
        print_blob=True,
    )
    settings.register_profile(
        "nightly",
        max_examples=1000,
        derandomize=False,
        deadline=None,
        print_blob=True,
        verbosity=Verbosity.normal,
    )
    settings.load_profile("pr")


register_profiles()


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    profile = getattr(config.option, "hypothesis_profile", None) or "pr"
    if profile not in ("verify", "nightly"):
        return
    seed = getattr(config.option, "hypothesis_seed", None)
    if seed is None:
        workerinput = getattr(config, "workerinput", None)
        seed = (
            workerinput["pbt_seed"]
            if workerinput and "pbt_seed" in workerinput
            else secrets.randbits(64)
        )
        config.option.hypothesis_seed = seed
    config._pbt_seed = seed
    config._pbt_profile = profile


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node: Any) -> None:
    seed = getattr(node.config, "_pbt_seed", None)
    if seed is not None:
        node.workerinput["pbt_seed"] = seed


_VALUE_FLAGS = frozenset(
    {"-n", "--numprocesses", "--dist", "--hypothesis-profile", "--hypothesis-seed"}
)
_PREFIX_FLAGS = (
    "--numprocesses=",
    "--dist=",
    "--hypothesis-profile=",
    "--hypothesis-seed=",
)


def _strip_emitted_flags(args: tuple[str, ...]) -> list[str]:
    """Drop flags that _replay_line emits explicitly so the replay command preserves all other args without duplicates."""
    out: list[str] = []
    skip_next = False
    for arg in args:
        if skip_next:
            skip_next = False
            continue
        if arg in _VALUE_FLAGS:
            skip_next = True
            continue
        if arg.startswith(_PREFIX_FLAGS):
            continue
        if arg.startswith("-n") and len(arg) > 2 and not arg.startswith("--"):
            continue
        out.append(arg)
    return out


def _replay_line(config: pytest.Config) -> str | None:
    seed = getattr(config, "_pbt_seed", None)
    if seed is None:
        return None
    profile = getattr(config, "_pbt_profile", "nightly")
    numprocesses = getattr(config.option, "numprocesses", None)
    dist = getattr(config.option, "dist", None)
    parts = ["pytest"]
    if numprocesses in (None, 0, "0"):
        parts.extend(["-n", "0"])
    else:
        parts.extend(["-n", str(numprocesses)])
        if dist and dist != "no":
            parts.extend(["--dist", str(dist)])
    parts.extend([f"--hypothesis-profile={profile}", f"--hypothesis-seed={seed}"])
    parts.extend(_strip_emitted_flags(config.invocation_params.args))
    shard = getattr(config, "stash_shard", None)
    prefix = f"SHARD_INDEX={shard[0]} SHARD_COUNT={shard[1]} " if shard else ""
    return f"PBT profile={profile} seed={seed} — replay: {prefix}{shlex.join(parts)}"


def pytest_report_header(config: pytest.Config) -> list[str]:
    line = _replay_line(config)
    return [line] if line is not None else []


def pytest_terminal_summary(terminalreporter: Any, exitstatus: int, config: pytest.Config) -> None:
    line = _replay_line(config)
    if line is not None:
        terminalreporter.write_line(line)
