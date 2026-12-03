"""Every chief-of-staff script that imports cos_values declares PyYAML for `uv run` (#2698)."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
IMPORTERS = sorted(
    p
    for p in SCRIPTS.glob("*.py")
    if re.search(r"^import cos_values\b", p.read_text(), re.MULTILINE)
) + [SCRIPTS / "cos_values.py"]
BLOCK = re.compile(r"^# /// script\n((?:#.*\n)+?)# ///$", re.MULTILINE)


def test_the_importers_are_found() -> None:
    assert {p.name for p in IMPORTERS} >= {
        "start_gate.py",
        "decisions.py",
        "hygiene.py",
        "pin_update.py",
        "cos_values.py",
    }


@pytest.mark.parametrize("script", IMPORTERS, ids=lambda p: p.name)
def test_declares_pyyaml(script: Path) -> None:
    m = BLOCK.search(script.read_text())
    assert m, f"{script.name} has no PEP 723 block"
    meta = tomllib.loads(
        "\n".join(line[2:] if line.startswith("# ") else "" for line in m[1].splitlines())
    )
    assert any(d.lower().startswith("pyyaml") for d in meta["dependencies"])
