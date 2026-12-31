"""#5763: a merge to gatekeeper.py while a suite runs must not turn its tests red: under the harness `main()` reads the
running scripts as current, though git says their checkout is behind."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals


def test_main_ignores_that_the_checkout_under_test_is_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real = subprocess.run

    def behind(argv: Any, *args: Any, **kw: Any) -> Any:
        if "HEAD..@{upstream}" in argv:
            return subprocess.CompletedProcess(argv, 0, "1\n", "")
        return real(argv, *args, **kw)

    monkeypatch.setattr(approvals.subprocess, "run", behind)
    monkeypatch.setattr(approvals, "refuses_stale", lambda: True)
    approvals.main(["report", str(tmp_path / "no-report.md")])
    assert "behind its upstream" not in capsys.readouterr().err
    # only the running scripts are exempt: any other path is still probed
    assert approvals.pack_behind(tmp_path / "tool.py") is not None
