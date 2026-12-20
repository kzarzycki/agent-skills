"""cloud_verifier.py env-sync --landed (#4755): `gatekeeper.py land` hands over the files a landing changed and reads no
.agents/loop.yml itself, so env-sync alone picks the active setup script from the base's loop config, says nothing for
a landing that left it alone or an opted-out one, and skips an incubating template with one line, each before any
environment call (#989, #4309)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import test_cloud_verifier_env_sync as env_sync
from test_cloud_verifier import cv

PATH = env_sync.PATH
synced = (
    env_sync.synced
)  # the fixture: a repo whose main holds the setup script, and a fake environment


def commit(files: dict[str, str]) -> None:
    for name, text in files.items():
        Path(name).parent.mkdir(parents=True, exist_ok=True)
        Path(name).write_text(text)
    for cmd in (
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "x"],
    ):
        subprocess.run(["git", *cmd], check=True)


def landed(capsys, *files: str, incomplete: bool = False) -> tuple[int, str]:
    capsys.readouterr()
    code = cv.main(
        [
            "env-sync",
            "--env",
            "env_1",
            *(["--landed-incomplete"] if incomplete else []),
            "--landed",
            *files,
        ]
    )
    return code, capsys.readouterr().out


def test_a_landing_that_touches_the_active_script_is_checked_under_a_header(synced, capsys) -> None:
    _, calls = synced
    code, out = landed(capsys, "README.md", PATH)
    assert code == 1 and calls
    assert out.startswith(f"{PATH} changed:\n") and "environment setup is stale" in out


def test_a_landing_that_leaves_it_alone_is_silent_and_calls_nothing(synced, capsys) -> None:
    _, calls = synced
    assert landed(capsys, "README.md", "src/app.py") == (0, "")
    assert calls == []


def test_a_file_list_cut_short_is_checked_whatever_it_holds(synced, capsys) -> None:
    _, calls = synced
    code, _ = landed(capsys, "a.py", incomplete=True)
    assert code == 1 and calls


def test_the_bases_loop_yml_names_the_active_script(synced, capsys) -> None:
    _, calls = synced
    commit({".agents/loop.yml": "cloud:\n  setup_script: ci/vm.sh\n", "ci/vm.sh": "#!/bin/bash\n"})
    assert landed(capsys, PATH) == (0, "")  # not the declared path
    assert calls == []
    code, out = landed(capsys, "ci/vm.sh")
    assert code == 1 and out.startswith("ci/vm.sh changed:\n")


def test_an_opted_out_script_is_silent(synced, capsys) -> None:
    _, calls = synced
    for setting in ("null", "none"):
        commit({".agents/loop.yml": f"cloud:\n  setup_script: {setting}\n"})
        assert landed(capsys, PATH) == (0, "")
    assert calls == []


def test_an_incubating_template_is_skipped_with_one_line_and_no_call(synced, capsys) -> None:
    _, calls = synced
    commit(
        {PATH: "#!/bin/bash\n# claude-cloud setup script (incubating: not proven yet).\nset -x\n"}
    )
    code, out = landed(capsys, PATH)
    assert code == 0 and calls == []
    assert "skipped env-sync" in out and "marked incubating" in out and "--apply" not in out


def test_a_base_without_the_script_is_silent(synced, capsys) -> None:
    _, calls = synced
    subprocess.run(["git", "rm", "-q", PATH], check=True)
    commit({})
    assert landed(capsys, PATH) == (0, "")
    assert calls == []
