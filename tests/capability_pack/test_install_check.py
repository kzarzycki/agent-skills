"""#2767: `release-check` installs the tagged package alone in a scratch project with the pinned apm, and fails when
it doesn't install. A stubbed apm covers pass and fail; one real apm install runs on an offline copy of the repo."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from engineering.tests.test_consumer_e2e import _isolated_env, _no_bytecode, _publish
from tools.capability_pack import cli
from tools.capability_pack.install_check import check_installs_alone, pinned_apm
from tools.capability_pack.qualify import ConfigurationError, QualificationError

ROOT = Path(__file__).resolve().parents[2]


class _StubApm:
    """Stands in for `subprocess.run` on apm: records each call, its directory and the scratch project's `apm.yml`
    while it exists, and answers `--version` with `version` and `install` with `exit_code`."""

    def __init__(self, *, version: str = "9.9.9", exit_code: int = 0) -> None:
        self.version, self.exit_code = version, exit_code
        self.installs: list[tuple[list[str], Path, dict]] = []

    def __call__(self, command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
        if command[1:] == ["--version"]:
            out = f"Agent Package Manager (APM) CLI version {self.version} (abc)\n"
            return subprocess.CompletedProcess(command, 0, out, "")
        cwd = Path(kwargs["cwd"])
        self.installs.append((command, cwd, yaml.safe_load((cwd / "apm.yml").read_text())))
        err = "No tags on kzarzycki/agent-skills satisfy ^1.2.3\n"
        return subprocess.CompletedProcess(command, self.exit_code, "", err)


def test_a_package_that_installs_alone_passes() -> None:
    apm = _StubApm()

    line = check_installs_alone("loop", "loop-v1.2.3-dev", pinned="9.9.9", run=apm)

    assert line == "loop at loop-v1.2.3-dev installs alone (apm 9.9.9, exit 0)"
    [(command, scratch, manifest)] = apm.installs
    assert command == ["apm", "install"]
    assert scratch.name.startswith("release-install-")
    assert manifest["dependencies"]["apm"] == [
        {"git": "kzarzycki/agent-skills/loop", "ref": "loop-v1.2.3-dev"}
    ]  # the one package, alone
    assert manifest["targets"] == ["claude", "codex"]
    assert not scratch.exists()  # the scratch project is gone


def test_a_package_that_does_not_install_alone_fails_with_apms_words() -> None:
    with pytest.raises(
        QualificationError, match="loop at loop-v1.2.3-dev does not install alone"
    ) as error:
        check_installs_alone("loop", "loop-v1.2.3-dev", pinned="9.9.9", run=_StubApm(exit_code=1))

    assert "exit 1" in str(error.value)
    assert "No tags on kzarzycki/agent-skills satisfy ^1.2.3" in str(error.value)


def test_an_apm_other_than_the_pinned_one_refuses_before_installing() -> None:
    apm = _StubApm(version="0.1.0")

    with pytest.raises(ConfigurationError, match="pinned apm 9.9.9, but .* is 0.1.0"):
        check_installs_alone("loop", "loop-v1.2.3-dev", pinned="9.9.9", run=apm)
    assert apm.installs == []


def test_the_pin_is_mise_tomls_apm() -> None:
    pin = pinned_apm(ROOT / "mise.toml")
    assert re.search(
        rf'^"github:microsoft/apm" = "{re.escape(pin)}"$',
        (ROOT / "mise.toml").read_text(),
        re.MULTILINE,
    )


def test_the_pin_reads_a_version_string_or_a_tables_version_and_refuses_none(
    tmp_path: Path,
) -> None:
    mise = tmp_path / "mise.toml"
    mise.write_text('[tools]\n"github:microsoft/apm" = { version = "1.2.3" }\n')
    assert pinned_apm(mise) == "1.2.3"
    mise.write_text('[tools]\nuv = "0.1.0"\n# "github:microsoft/apm" = "9.9.9"\n')
    with pytest.raises(ConfigurationError, match="no github:microsoft/apm pin"):
        pinned_apm(mise)


def test_release_check_runs_the_install_unless_told_not_to(monkeypatch, capsys) -> None:
    installs = []
    monkeypatch.setattr(cli, "validate_release_candidate", lambda *_a: None)
    # no git: the tests don't check it
    monkeypatch.setattr(cli, "_repository_root", lambda _package: ROOT)
    monkeypatch.setattr(
        cli,
        "check_installs_alone",
        lambda package, tag, *, pinned: installs.append((package, tag, pinned)) or "installs",
    )

    assert cli.main(["release-check", "loop", "loop-v1.2.3-dev"]) == 0
    assert installs == [("loop", "loop-v1.2.3-dev", pinned_apm(ROOT / "mise.toml"))]
    assert capsys.readouterr().out == "installs\n"

    assert cli.main(["release-check", "--no-install", "loop", "loop-v1.2.3-dev"]) == 0
    assert len(installs) == 1


def test_release_check_fails_when_the_package_does_not_install(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "validate_release_candidate", lambda *_a: None)
    # no git: the tests don't check it
    monkeypatch.setattr(cli, "_repository_root", lambda _package: ROOT)

    def refuse(package: str, tag: str, *, pinned: str) -> str:
        raise QualificationError(f"{package} at {tag} does not install alone")

    monkeypatch.setattr(cli, "check_installs_alone", refuse)
    assert cli.main(["release-check", "loop", "loop-v1.2.3-dev"]) == 4
    assert "loop at loop-v1.2.3-dev does not install alone" in capsys.readouterr().err


def _offline_release(tmp_path: Path, sibling_ref: str) -> dict[str, str]:
    """loop and the packages it pulls in, their sibling refs rewritten to `sibling_ref` (`{name}`, `{version}`),
    committed as this repo with only `-dev` tags, as a release leaves them before a stable promotion."""
    env = _isolated_env(tmp_path)
    source = tmp_path / "source"
    todo = ["loop"]
    while todo:  # loop and every sibling package its apm.yml names, transitively
        name = todo.pop()
        if (source / name).exists():
            continue
        shutil.copytree(ROOT / name, source / name, ignore=_no_bytecode)
        todo += re.findall(
            r"git: kzarzycki/agent-skills/(\S+)", (ROOT / name / "apm.yml").read_text()
        )
    for apm in source.glob("*/apm.yml"):
        version = yaml.safe_load(apm.read_text())["version"]
        apm.write_text(
            re.sub(
                r"(git: kzarzycki/agent-skills/(\S+)\n\s+ref: )\S+",
                lambda m, version=version: (
                    m.group(1) + sibling_ref.format(name=m.group(2), version=version)
                ),
                apm.read_text(),
            )
        )
    _publish(tmp_path, env, source, stable=False)
    return env


# slow: commits and serves a fixture repo with git and runs a real `apm install` against it
@pytest.mark.slow
@pytest.mark.timeout(600)
@pytest.mark.needs_tool("apm")
@pytest.mark.parametrize(
    ("sibling_ref", "installs"), [("{name}-v{version}-dev", True), ("^{version}", False)]
)
def test_a_real_apm_installs_a_lone_package_only_with_literal_sibling_tags(
    tmp_path: Path, sibling_ref: str, installs: bool
) -> None:
    env = _offline_release(tmp_path, sibling_ref)
    version = yaml.safe_load((ROOT / "loop" / "apm.yml").read_text())["version"]
    apm = shutil.which("apm", path=env["PATH"])
    assert apm
    pin = pinned_apm(ROOT / "mise.toml")  # the repo's pin, so an apm other than it fails the test
    tag = f"loop-v{version}-dev"
    if installs:
        assert check_installs_alone("loop", tag, pinned=pin, apm=apm, env=env).endswith("exit 0)")
    else:
        with pytest.raises(QualificationError, match=rf"satisfy '\^{re.escape(version)}'"):
            check_installs_alone("loop", tag, pinned=pin, apm=apm, env=env)
