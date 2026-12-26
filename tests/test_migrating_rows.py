"""MIGRATING.md has a row for every old key a refusal names (#4761, Part D of #611).

The expected rows come from the refusals themselves, the tables `gatekeeper.py` (`check setup`) and `loop_config.py`
(the loop's config check, which also reads `~/.agents/`) refuse from, so a story that adds a refusal and no row fails
here, and no second list of old keys lives beside them. A row sits in the section of the change that removed the key,
a heading naming its issue, or says that issue on its own line (a change folded into another's section)."""

from __future__ import annotations

import functools
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest

REPOSITORY = Path(__file__).resolve().parents[1]
MIGRATING = REPOSITORY / "MIGRATING.md"
GATEKEEPER = REPOSITORY / "gatekeeper" / "skills" / "gatekeeper" / "scripts" / "gatekeeper.py"
LOOP_CONFIG = REPOSITORY / "omnigent" / "skills" / "omnigent-agents" / "scripts" / "loop_config.py"
ISSUE = re.compile(r"#(\d+)")
# the Part D stories whose breaking changes are refused (#4754 only adds a key)
PART_D = {4753, 4755, 4832, 4757, 4756, 4758, 4681, 4683, 4595}
# refusal tables of the two scripts that are not Part D's: older removals and tables that are not old keys. A table
# matching REFUSAL_NAME and in neither this set nor `rows()` fails, so a new one is derived below or named here
NOT_PART_D = {
    "gatekeeper": {
        "GONE_ISSUES",  # read by rows(), for GONE
        "MOVED_TO_CHECKS",  # a `loop:` check naming its `checks:` key: the same refusal as RENAMED's (#4755)
        "MOVED_TO_HOSTS",  # #4040
        "MOVED",  # verbs, #4680
        "SAID_AS",
        "OLD_RISK_TYPES",  # what the old risk keys held, checked where the base's are read (#5005)
        "OLD_LEVEL_TYPES",
        "OLD_RISK_REVIEWED_BY",  # shared refusal suffix for OLD_LEVELS and OLD_RISK_KEYS (#5126)
    },
    "loop_config": {"HOSTS_GONE", "HOST_QUEUE_GONE"},  # #4040; the text GATEKEEPER_GONE reuses
}
REFUSAL_NAME = re.compile(r"GONE|MOVED|RENAMED|TO_WORKFLOW|OLD_|SAID_AS|REMOVED")


@functools.cache
def load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(f"migrating_rows_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def dotted(section: str, key: str) -> str:
    return f"{section}.{key}" if key else section


def issue_of(text: str, default: int) -> int:
    found = ISSUE.search(text)
    return int(found.group(1)) if found else default


def rows() -> list[tuple[str, str, int]]:
    """(where it is refused, the old key as the refusal spells it, the issue that removed it)."""
    gate, loop = load("gatekeeper", GATEKEEPER), load("loop_config", LOOP_CONFIG)
    found: list[tuple[str, str, int]] = []
    for key in gate.OLD_RISK_KEYS:
        found.append(("gatekeeper OLD_RISK_KEYS", f"risk.{key}", 4753))
    found.append(("gatekeeper OLD_LEVELS", "levels", 4753))
    for old, old_key in gate.RENAMED:
        found.append(("gatekeeper RENAMED", dotted(old, old_key), 4755))
    for key in gate.TO_WORKFLOW:
        found.append(("gatekeeper TO_WORKFLOW", f"loop.{key}", 4755))
    for section, keys in gate.GONE.items():
        for key, why in keys.items():
            issue = gate.GONE_ISSUES.get((section, key), 654)
            if issue in PART_D or "MIGRATING.md" in why:
                found.append(("gatekeeper GONE", dotted(section, key), issue))
    for old, old_key in loop.RENAMED:
        found.append(("loop_config RENAMED", dotted(old, old_key), 4755))
    for key in loop.TO_WORKFLOW:
        found.append(("loop_config TO_WORKFLOW", f"loop.{key}", 4755))
    for key in loop.MOVED_TO_RESOURCES:
        found.append(("loop_config MOVED_TO_RESOURCES", f"host.{key}", 4757))
    for key, home in loop.MOVED_LOOP_KEYS.items():
        found.append(("loop_config MOVED_LOOP_KEYS", f"loop.{key}", issue_of(home, 4756)))
    for section, keys in loop.GATEKEEPER_GONE.items():
        for key, why in keys.items():
            issue = issue_of(why, 0)
            if issue in PART_D or "MIGRATING.md" in why:
                found.append(("loop_config GATEKEEPER_GONE", dotted(section, key), issue))
    for section, why in loop.GATEKEEPER_MOVED.items():
        found.append(("loop_config GATEKEEPER_MOVED", section, issue_of(why, 0)))
    found.append(
        (
            "loop_config RETIRED_LINE_GONE",
            "Engineering loop: off",
            issue_of(loop.RETIRED_LINE_GONE, 0),
        )
    )
    return found


def sections() -> list[tuple[str, list[str]]]:
    """MIGRATING.md as (heading, table lines)."""
    found: list[tuple[str, list[str]]] = []
    for line in MIGRATING.read_text().splitlines():
        if line.startswith("#"):
            found.append((line, []))
        elif line.startswith("|") and found:
            found[-1][1].append(line)
    return found


def has_row(old: str, issue: int) -> bool:
    spelled = re.compile(f"`{re.escape(old)}[`:.<]")
    return any(
        spelled.search(line)
        for heading, lines in sections()
        for line in lines
        if f"#{issue}" in heading or f"#{issue}" in line
    )


CASES = sorted(set(rows()))


@pytest.mark.parametrize(("where", "old", "issue"), CASES, ids=[f"{o}-{w}" for w, o, _ in CASES])
def test_every_refused_old_key_has_a_row_in_its_changes_section(
    where: str, old: str, issue: int
) -> None:
    assert has_row(old, issue), (
        f"{where} refuses `{old}` (#{issue}) but MIGRATING.md has no table row naming it in the section of #{issue}"
    )


def test_every_refusal_table_is_read_by_this_test_or_named_as_not_part_d() -> None:
    """A new table of removed or renamed keys, named like the ones here, fails until its rows are derived in `rows()`
    or it is named in NOT_PART_D with why it is not an old key."""
    read = {"gatekeeper": set(), "loop_config": set()}
    source = {
        "gatekeeper": (
            "OLD_RISK_KEYS",
            "OLD_LEVELS",
            "RENAMED",
            "TO_WORKFLOW",
            "GONE",
        ),
        "loop_config": (
            "RENAMED",
            "TO_WORKFLOW",
            "MOVED_TO_RESOURCES",
            "MOVED_LOOP_KEYS",
            "GATEKEEPER_GONE",
            "GATEKEEPER_MOVED",
            "RETIRED_LINE_GONE",
        ),
    }
    for name, path in (("gatekeeper", GATEKEEPER), ("loop_config", LOOP_CONFIG)):
        module = load(name, path)
        read[name] = set(source[name]) | NOT_PART_D[name]
        unknown = {
            attr
            for attr in vars(module)
            if attr.isupper() and REFUSAL_NAME.search(attr) and attr not in read[name]
        }
        assert not unknown, (
            f"{name} has refusal tables {sorted(unknown)} that tests/test_migrating_rows.py neither derives rows "
            "from nor names as not Part D's: add them to rows() (and MIGRATING.md) or to NOT_PART_D"
        )


def test_the_test_finds_the_rows_it_has_to() -> None:
    """The scan itself works: a made-up key has no row, and a real one does."""
    assert has_row("checks.gate", 4755)
    assert not has_row("checks.no_such_key", 4755)
    assert len(CASES) >= 40
