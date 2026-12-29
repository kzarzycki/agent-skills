"""Fixtures of the loop's script tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from _pytest.pathlib import import_path

MACHINE_HOME = Path.home()


class ByPath(pytest.Module):
    """A module imported under its path's own dotted name: `test_harness_allow.py` is in omnigent's tests too, and two
    modules of one basename can't both be imported by it (#5009 names both files)."""

    def _getobj(self) -> Any:
        return import_path(
            self.path,
            mode="importlib",
            root=self.config.rootpath,
            consider_namespace_packages=False,
        )


def pytest_pycollect_makemodule(
    module_path: Path, parent: pytest.Collector
) -> pytest.Module | None:
    if module_path.name == "test_harness_allow.py":
        return ByPath.from_parent(parent, path=module_path)
    return None


@pytest.fixture(autouse=True)
def harness_list(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pass is refused on a harness `harnesses:` leaves out (#5009), and with no list on any but the invoking one,
    which a test run may have none of. The verifier's tests launch all three, so their developer lists all three, in
    the lowest layer, which any file a test writes beats; the machine's own ~/.agents/loop.yml would beat it too, so
    it is read only where a test sets HOME. A module that tests the list sets `READS_HARNESSES = True`."""
    cv = getattr(request.module, "cv", None)
    if (
        cv is None
        or not hasattr(cv, "loop_config")
        or getattr(request.module, "READS_HARNESSES", False)
    ):
        return
    load = cv.loop_config

    def listed() -> Any:
        module = load()  # a fresh module at each call, so nothing to restore
        module.DEFAULTS["harnesses"] = ["codex", "claude", "agy"]
        if Path.home() == MACHINE_HOME:
            module.home_dir = lambda home=None: home or MACHINE_HOME / "no-loop-config"
        return module

    monkeypatch.setattr(cv, "loop_config", listed)
