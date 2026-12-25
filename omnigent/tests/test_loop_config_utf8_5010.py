"""#5010: a config file that isn't UTF-8 is a ConfigError, wherever `loop_config.py` reads one."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "agents/skills/orchestrating-agents/scripts/loop_config.py"
)
spec = importlib.util.spec_from_file_location("loop_config_utf8", SCRIPT)
assert spec and spec.loader
LC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(LC)

BAD = b"harnesses: [claude]  # caf\xe9\n"


@pytest.mark.parametrize("rel", [".agents/loop.yml", ".agents/loop.local.yml"])
@pytest.mark.parametrize("where", ["repo", "home"])
def test_a_config_file_that_is_not_utf8_is_a_config_error_naming_it(
    tmp_path: Path, where: str, rel: str
) -> None:
    path = tmp_path / where / rel
    path.parent.mkdir(parents=True)
    path.write_bytes(BAD)
    with pytest.raises(LC.ConfigError, match=str(path)):
        LC.load_config(tmp_path / "repo", home=tmp_path / "home")


def test_a_reader_of_another_hosts_checkout_that_meets_bytes_is_a_config_error(
    tmp_path: Path,
) -> None:
    def read(_rel: Path) -> str:
        return BAD.decode("utf-8")

    with pytest.raises(LC.ConfigError, match="not readable"):
        LC.load_config(tmp_path / "repo", home=tmp_path / "home", read=read)


def test_a_committed_policy_that_is_not_utf8_is_a_config_error(tmp_path: Path, monkeypatch) -> None:
    def git(_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
        if args[0] == "show":  # as `text=True` does on the file's bytes
            BAD.decode("utf-8")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(LC, "_git", git)
    with pytest.raises(LC.ConfigError, match="not readable"):
        LC.load_gatekeeper(tmp_path)
