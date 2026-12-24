"""#5010: a config file that isn't UTF-8 is a ConfigError, wherever `loop_config.py` reads one."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/omnigent-agents/scripts/loop_config.py"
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


def test_a_committed_policy_that_is_not_utf8_is_a_config_error(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        cmd = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args]
        subprocess.run(cmd, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / ".gatekeeper.yml").write_bytes(b"# caf\xe9\n")
    git("add", ".gatekeeper.yml")
    git("commit", "-q", "-m", "one")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    with pytest.raises(LC.ConfigError, match="not readable"):
        LC.load_gatekeeper(tmp_path)
