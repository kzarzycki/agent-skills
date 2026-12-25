"""factory.py reads every PR of a session's `omni.pr` label, one or several joined by commas (#5343)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import factory as module

    return module


@pytest.mark.parametrize(
    ("label", "items"),
    [
        ("o/r#5", [("o/r", 5)]),
        ("o/r#5,o/r#6, a/b#7", [("o/r", 5), ("o/r", 6), ("a/b", 7)]),
        ("#4,o/r#6", [("o/r", 6)]),  # a start that could not name the repository left `#4`
        ("", []),
    ],
)
def test_every_pr_of_the_label_is_an_item(factory, label: str, items: list) -> None:
    session = {"id": "s", "title": "x", "labels": {"omni.pr": label}}
    assert factory.items_of(session, None) == items
    assert factory.pr_of(session, None) == (items[0] if items else None)
