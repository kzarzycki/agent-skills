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
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    new: str,
    script_new: tuple[int, str] | None = None,
    **kwargs: object,
) -> tuple[Path, Path, list]:
    """Supervise with a values file that gets ``new`` after the first poll, and the script ``script_new``'s text
    after its poll: the values path, registry and execs."""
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
        if script_new and poll == script_new[0]:
            script.write_text(script_new[1])
            os.utime(script, ns=(10**18, 10**18))

    monkeypatch.setattr(omnigent_agent.os, "execv", execv)
    monkeypatch.setattr(omnigent_agent.sys, "argv", ["agent.py", "supervise", "--registry", "r"])
    supervised(
        Lead(told("brief", 60)),
        registry,
        monkeypatch,
        7,
        edit,
        console=True,
        script=script,
        **kwargs,
    )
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


@pytest.mark.parametrize("new", ["direct_idle_minutes: soon\n", "queue_duty: [o/r\n"])
def test_a_values_file_that_does_not_load_keeps_the_running_supervisor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], new: str
) -> None:
    values, _, execs = values_run(tmp_path, monkeypatch, new)
    assert execs == []
    err = capsys.readouterr().err
    assert err.count(f"{values} changed but does not load") == 1
    assert "keeping the running one" in err


@pytest.mark.parametrize(
    "values_new, script_new",
    [
        ("direct_idle_minutes: soon\n", (1, "x = 2\n")),  # a ready script, a refused values file
        ("direct_idle_minutes: soon\n", (4, "x = 2\n")),  # the script replaced after the refusal
        (
            "direct_idle_minutes: 60\n",
            (1, "def broken(:\n"),
        ),  # ready values, a script that does not compile
    ],
)
def test_a_ready_file_does_not_restart_into_a_refused_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, values_new: str, script_new: tuple[int, str]
) -> None:
    _, _, execs = values_run(tmp_path, monkeypatch, values_new, script_new)
    assert execs == []


def test_a_changed_values_file_is_checked_with_the_flags_the_supervisor_started_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A setting its flag overrides is not read at the start, so its value in the file does not block the restart."""
    started_with = lambda: omnigent_agent.supervise_settings(10, None)
    _, _, execs = values_run(
        tmp_path, monkeypatch, "direct_idle_minutes: soon\nqueue_duty: []\n", settings=started_with
    )
    assert len(execs) == 1
    with pytest.raises(omnigent_agent.Fail):
        omnigent_agent.supervise_settings(
            None, ["o/r"]
        )  # without the flag, the file's value is refused
