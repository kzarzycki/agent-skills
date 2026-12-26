"""#5285: `ask.py list|check --repo` reads one repo's GitHub store from a folder that is no checkout."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASK = ROOT / "gatekeeper/skills/gatekeeper/scripts/ask.py"


def load() -> Any:
    spec = importlib.util.spec_from_file_location("ask_under_test_repo", ASK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_repo_reads_that_repos_github_store_outside_a_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ask = load()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GH_REPO", raising=False)
    monkeypatch.setattr(ask, "adapter_store", lambda: None)
    seen = []

    def refs(self: Any, sweep: bool) -> list[str]:
        seen.append(os.environ["GH_REPO"])
        return []

    monkeypatch.setattr(ask.GitHubStore, "refs", refs)
    assert ask.main(["list", "--repo", "o/r"]) == 0
    assert (json.loads(capsys.readouterr().out), seen) == ([], ["o/r"])


def test_repo_is_refused_where_an_adapter_holds_the_asks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ask = load()
    monkeypatch.setattr(ask, "adapter_store", lambda: tmp_path / "adapter.py")
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a))
    assert ask.main(["list", "--repo", "o/r"]) == 1
    assert "adapter" in capsys.readouterr().err and ran == []
