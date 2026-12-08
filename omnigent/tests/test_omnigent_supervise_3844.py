"""#3844: a running supervisor re-executes itself when its values file changes, as it does for its own script, so a
setting takes effect without a hand restart; a values file whose settings it would refuse is kept out."""

import os
import sys
from pathlib import Path

import pytest
from test_omnigent_agent import (
    Lead,
    Stop,
    following,
    no_model,  # noqa: F401
    no_sleep,  # noqa: F401
    omnigent_agent,
    state_of,
    supervised,
    told,
)


def values_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new: str
) -> tuple[Path, Path, list]:
    """Supervise with a values file that gets ``new`` after the first poll: the values path, registry and execs."""
    script = tmp_path / "omnigent_agent.py"
    script.write_text("x = 1\n")
    values = tmp_path / "cos-values.yml"
    values.write_text("direct_idle_minutes: 10\n")
    monkeypatch.setenv("COS_VALUES", str(values))
    registry = following(tmp_path)
    execs: list[list[str]] = []

    def execv(path: str, argv: list[str]) -> None:
        execs.append(argv)
        raise Stop

    def edit(poll: int) -> None:
        if poll == 1:
            values.write_text(new)
            os.utime(values, ns=(10**18, 10**18))

    monkeypatch.setattr(omnigent_agent.os, "execv", execv)
    monkeypatch.setattr(omnigent_agent.sys, "argv", ["agent.py", "supervise", "--registry", "r"])
    supervised(Lead(told("brief", 60)), registry, monkeypatch, 5, edit, console=True, script=script)
    return values, registry, execs


def test_the_supervisor_re_executes_itself_when_its_values_file_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    values, registry, execs = values_run(tmp_path, monkeypatch, "direct_idle_minutes: 60\n")
    assert execs == [
        [sys.executable, str(tmp_path / "omnigent_agent.py"), "supervise", "--registry", "r"]
    ]
    assert f"restarting: {values} changed" in capsys.readouterr().out
    assert state_of(registry)["leads"]["a"]  # written before the exec


def test_a_values_file_that_does_not_load_keeps_the_running_supervisor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    values, _, execs = values_run(tmp_path, monkeypatch, "direct_idle_minutes: soon\n")
    assert execs == []
    err = capsys.readouterr().err
    assert err.count(f"{values} changed but does not load") == 1
    assert "keeping the running one" in err
