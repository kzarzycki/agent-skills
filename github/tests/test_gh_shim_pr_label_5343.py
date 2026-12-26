"""gh-quota's shim: a PR created inside an Omnigent session is recorded on the session's `omni.pr` label through
omnigent-agents' `own-pr`, with gh's stdout and exit code untouched; anywhere else the shim only logs (#5343)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "gh-quota" / "scripts"
spec = importlib.util.spec_from_file_location("gh_quota_5343", SCRIPTS / "gh_quota.py")
assert spec and spec.loader
gq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gq)

LINK = "https://github.com/o/r/pull/12\n"
RAW = json.dumps(
    {
        "url": "https://api.github.com/repos/o/r/pulls/12",
        "html_url": "https://github.com/o/r/pull/12",
        "body": 'after "html_url": "https://github.com/o/r/pull/3"',
    },
    separators=(",", ":"),
)
BODY_FIRST = json.dumps(
    {
        "body": 'see "url":"https://github.com/o/r/pull/3" and\nhttps://github.com/o/r/pull/4',
        "html_url": "https://github.com/o/r/pull/12",
    }
)
POST = ["api", "-X", "POST", "repos/o/r/pulls"]


class Shim:
    def __init__(self, root: Path) -> None:
        self.root = root
        real = root / "real"
        real.mkdir()
        (real / "gh").write_text(
            '#!/bin/sh\ncat "$HOME/reply"\necho err >&2\nexit "$(cat "$HOME/code")"\n'
        )
        (real / "gh").chmod(0o755)
        self.driver = root / "driver.py"
        self.driver.write_text(
            "import os, pathlib, sys\n"
            "print('driver noise')\n"
            "with open(pathlib.Path(os.environ['HOME'], 'owned'), 'a') as f: print(*sys.argv[1:], file=f)\n"
            "sys.exit(os.environ.get('DRIVER_FAILS'))\n"
        )
        self.env = {
            "PATH": f"{root / 'shims'}:{real}:/usr/local/bin:/usr/bin:/bin",
            "HOME": str(root),
            "GH_QUOTA_LOG": str(root / "calls.log"),
            "GH_QUOTA_OMNIGENT": str(self.driver),
            "OMNIGENT_SESSION_ID": "s1",
        }
        assert gq.install(root / "shims", self.env["PATH"]) == 0

    def __call__(
        self, *args: str, reply: str = LINK, code: int = 0, **env: str | None
    ) -> subprocess.CompletedProcess[str]:
        (self.root / "reply").write_text(reply)
        (self.root / "code").write_text(str(code))
        (self.root / "owned").unlink(missing_ok=True)
        merged = {k: v for k, v in {**self.env, **env}.items() if v is not None}
        done = subprocess.run(
            [str(self.root / "shims" / "gh"), *args],
            env=merged,
            capture_output=True,
            text=True,
            check=False,
        )
        assert (done.stdout, done.returncode) == (reply, code)
        assert done.stderr.startswith("err\n")
        return done

    @property
    def owned(self) -> str:
        path = self.root / "owned"
        return path.read_text() if path.exists() else ""


@pytest.fixture
def shim(tmp_path: Path) -> Shim:
    return Shim(tmp_path)


@pytest.mark.parametrize(
    ("args", "reply"),
    [
        (["pr", "create", "--draft", "--title", "t", "--body", "b"], LINK),
        (["pr", "new", "--fill"], LINK),
        (["pr", "-R", "o/r", "create", "-f"], LINK),
        (["pr", "create", "-f"], "Warning: 1 uncommitted change\n" + LINK),
        (POST, RAW),
        (["api", "--method=post", "/repos/o/r/pulls", "--input", "-"], RAW),
        (["api", "-XPOST", "repos/{owner}/{repo}/pulls"], RAW),
        (["api", "repos/o/r/pulls", "-f", "title=t", "--jq", ".html_url"], LINK),
        (["api", "-H", "Accept: x", "repos/o/r/pulls", "-ftitle=t"], RAW),
        ([*POST, "--jq", "{body, html_url}"], BODY_FIRST),
    ],
)
@pytest.mark.parametrize(
    "named",
    [
        "OMNIGENT_SESSION_ID",
        "OMNIGENT_TERMINAL_LAUNCH_SESSION_ID",
        "OMNIGENT_RUNNER_PRIMARY_SESSION_ID",
    ],
)
def test_a_pr_created_in_a_session_is_recorded_on_it(
    shim: Shim, args: list[str], reply: str, named: str
) -> None:
    env = {"OMNIGENT_SESSION_ID": None, named: "s1"}
    assert shim(*args, reply=reply, **env).stderr == "err\n"
    assert shim.owned == "own-pr o/r#12\n"


@pytest.mark.parametrize(
    "args",
    [
        ["pr", "view", "12"],
        ["pr", "create", "--dry-run"],
        ["pr", "create", "--web"],
        ["pr", "create", "-f", "-w"],
        ["issue", "create"],
        ["api", "repos/o/r/pulls"],
        ["api", "-X", "GET", "repos/o/r/pulls", "-f", "state=open"],
        ["api", "-X", "POST", "repos/o/r/pulls/12/reviews"],
        ["api", "-X", "POST", "repos/o/r/issues"],
    ],
)
def test_no_other_call_records_anything(shim: Shim, args: list[str]) -> None:
    assert shim(*args).stderr == "err\n" and shim.owned == ""


def test_outside_a_session_a_created_pr_is_a_plain_call(shim: Shim) -> None:
    assert shim("pr", "create", OMNIGENT_SESSION_ID=None).stderr == "err\n"
    assert shim.owned == ""


def test_a_failed_create_records_nothing_and_keeps_its_exit_code(shim: Shim) -> None:
    assert shim("pr", "create", code=4).stderr == "err\n" and shim.owned == ""


def test_a_pr_that_cannot_be_recorded_says_so_and_keeps_ghs_result(shim: Shim) -> None:
    said = shim("pr", "create", DRIVER_FAILS="no server").stderr
    assert "o/r#12" in said and "no server" in said and "own-pr o/r#12" in said
    said = shim(*POST, "--jq", ".number", reply="12\n").stderr
    assert "names no PR" in said and shim.owned == ""


def installed(tmp_path: Path, skills: Path, driver: Path | None) -> str:
    """The `installed_driver=` line of a shim installed from a copy of the skill under `skills`."""
    scripts = skills / "gh-quota" / "scripts"
    scripts.mkdir(parents=True)
    for name in ("gh", "gh_quota.py"):
        shutil.copy(SCRIPTS / name, scripts / name)
    if driver:
        driver.mkdir(parents=True)
        (driver / "omnigent_agent.py").write_text("")
    subprocess.run(
        ["python3", str(scripts / "gh_quota.py"), "install", "--dir", str(tmp_path / "bin")],
        capture_output=True,
        check=False,
    )
    text = (tmp_path / "bin" / "gh").read_text()
    return next(line for line in text.splitlines() if line.startswith("installed_driver="))


@pytest.mark.parametrize(
    ("skills", "driver"),
    [
        ("tree/skills", "tree/skills/omnigent-agents/scripts"),
        ("pack/github/skills", "pack/omnigent/skills/omnigent-agents/scripts"),
        ("mkt/github/1.0/skills", "mkt/omnigent/1.0/skills/omnigent-agents/scripts"),
    ],
)
def test_install_names_the_driver_of_its_own_tree(tmp_path: Path, skills: str, driver: str) -> None:
    root = tmp_path / "a b" / "c"  # deep enough, and a space the shell must read back
    line = installed(tmp_path, root / skills, root / driver)
    assert line.startswith(f"installed_driver='{root / driver / 'omnigent_agent.py'}'")


def test_a_skill_fetched_alone_names_none_and_the_shim_looks_under_home(tmp_path: Path) -> None:
    assert installed(tmp_path, tmp_path / "x/y/z/skills", None).startswith("installed_driver= #")
    shim = Shim(tmp_path)
    home = tmp_path / ".agents/skills/omnigent-agents/scripts"
    home.mkdir(parents=True)
    shutil.copy(shim.driver, home / "omnigent_agent.py")
    gh = tmp_path / "shims" / "gh"
    lines = gh.read_text().splitlines()
    gh.write_text(
        "\n".join("installed_driver=" if x.startswith("installed_driver=") else x for x in lines)
        + "\n"
    )
    shim("pr", "create", GH_QUOTA_OMNIGENT=None)
    assert shim.owned == "own-pr o/r#12\n"
    (home / "omnigent_agent.py").unlink()
    said = shim("pr", "create", GH_QUOTA_OMNIGENT=None).stderr
    assert "no omnigent-agents skill found" in said and shim.owned == ""
