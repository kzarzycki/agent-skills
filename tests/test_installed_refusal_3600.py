"""#3600: a resolver that skips a pack checkout's own skills (#2485) says so when it refuses, so a caller running the
pack's scripts from a clone can tell the rule from a missing install."""

import subprocess
from pathlib import Path

import pytest
from test_installed_pack import REPOSITORY, RESOLVERS, checkout_with_skill, function, load_at

EXITING = [script for script in RESOLVERS if "sys.exit(" in function(REPOSITORY / script)[1]]
NOTE = "AGENT_SKILLS_CHECKOUT=1"


def refusal(root: Path, script: str) -> str:
    with pytest.raises(SystemExit) as stop:
        load_at(root, script, REPOSITORY / script)("absent-skill")
    return str(stop.value.code)


@pytest.mark.parametrize("script", EXITING)
def test_a_refusal_in_a_pack_checkout_names_the_variable(
    script: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGENT_SKILLS_CHECKOUT", raising=False)
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert NOTE in refusal(checkout_with_skill(tmp_path), script)


@pytest.mark.parametrize("script", EXITING)
def test_a_refusal_outside_a_checkout_or_with_the_variable_set_does_not(
    script: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("AGENT_SKILLS_CHECKOUT", "1")
    assert NOTE not in refusal(checkout_with_skill(tmp_path / "set"), script)
    monkeypatch.delenv("AGENT_SKILLS_CHECKOUT")
    plain = tmp_path / "project"
    plain.mkdir()
    assert NOTE not in refusal(plain, script)


def test_every_install_refusal_in_the_pack_names_the_variable() -> None:
    """A copy that refuses without the note brings back a refusal that sends the caller to install what is there.
    `.agents` and `.claude` hold this repo's install of a released pack, not its source."""
    files = subprocess.run(
        [
            "git",
            "grep",
            "-l",
            "install the package that ships it",
            "--",
            "*.py",
            ":(exclude,glob)**/tests/**",
            ":!.agents",
            ":!.claude",
        ],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert files
    assert [f for f in files if NOTE not in (REPOSITORY / f).read_text()] == []


@pytest.mark.parametrize(
    ("layout", "noted"),
    [("checkout", True), ("installed", False), ("opted-in", False), ("ci", False)],
)
def test_pin_update_names_the_variable_only_in_a_skipped_checkout(
    layout: str, noted: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """pin_update keeps its own short resolver (its name is not `installed`), so it is run here, not through RESOLVERS.
    Where the checkout counts (opted in, or the CI workspace) it resolves the checkout's sibling skill."""
    import importlib.util
    import shutil

    source = REPOSITORY / "chief-of-staff/skills/chief-of-staff/scripts"
    root = (
        checkout_with_skill(tmp_path, "absent") if layout != "installed" else tmp_path / "project"
    )
    target = root / "chief-of-staff/skills/chief-of-staff/scripts/pin_update.py"
    target.parent.mkdir(parents=True)
    shutil.copy(source / "pin_update.py", target)
    monkeypatch.syspath_prepend(str(source))  # its sibling cos_values
    monkeypatch.delenv("AGENT_SKILLS_CHECKOUT", raising=False)
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    if layout == "opted-in":
        monkeypatch.setenv("AGENT_SKILLS_CHECKOUT", "1")
    if layout == "ci":
        monkeypatch.setenv("GITHUB_WORKSPACE", str(root))
    spec = importlib.util.spec_from_file_location("pin_update_3600", target)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(module.PinError) as refused:
        module.installed_omnigent()
    assert (NOTE in str(refused.value)) is noted
    sibling = root / "chief-of-staff/skills/omnigent-agents/scripts/omnigent_agent.py"
    sibling.parent.mkdir(parents=True)
    sibling.write_text("")
    if layout == "checkout":
        with pytest.raises(module.PinError):
            module.installed_omnigent()
    else:
        assert module.installed_omnigent() == sibling.resolve()


@pytest.mark.parametrize(
    ("layout", "noted"),
    [("checkout", True), ("installed", False), ("opted-in", False), ("ci", False)],
)
def test_one_shot_wrapper_names_the_variable_only_in_a_skipped_checkout(
    layout: str, noted: bool, tmp_path: Path
) -> None:
    """one_shot.py rewords the resolver's refusal, so it is run whole, in each layout, with no gatekeeper anywhere."""
    import os
    import shutil
    import sys

    root = (
        checkout_with_skill(tmp_path, "absent") if layout != "installed" else tmp_path / "project"
    )
    scripts = root / "loop/skills/engineering-loop/scripts"
    scripts.mkdir(parents=True)
    for name in ("one_shot.py", "_installed.py"):
        shutil.copy(REPOSITORY / "loop/skills/engineering-loop/scripts" / name, scripts / name)
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"AGENT_SKILLS_CHECKOUT", "GITHUB_WORKSPACE", "AGENT_SKILLS_GATEKEEPER_DIR"}
    }
    env["HOME"] = str(tmp_path / "home")
    if layout == "opted-in":
        env["AGENT_SKILLS_CHECKOUT"] = "1"
    if layout == "ci":
        env["GITHUB_WORKSPACE"] = str(root)
    run = subprocess.run(
        [sys.executable, str(scripts / "one_shot.py"), "--help"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert run.returncode == 1
    assert "needs the `gatekeeper` skill" in run.stderr
    assert (NOTE in run.stderr) is noted
