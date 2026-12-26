"""A cloud session's brief says where the pack's scripts come from: a clone of the tag the brief pins with a `Pack:`
line, else of the release the driver was installed from (#5283), else of the newest, resolved in the VM at run time;
never the checkout's vendored copy (#1987)."""

import json
import re
import subprocess
from pathlib import Path

import pytest
from test_omnigent_agent import omnigent_agent as oa


def cloud_brief(brief: str, one_command: bool = False) -> str:
    return oa.first_message(True, False, 9, "/tmp/r.md", None, brief, one_command=one_command)


def clone_command(text: str) -> str:
    found = re.search(r"`(git clone -q --depth 1 --branch .*? \"\$HOME/pack\")`", text)
    assert found, text
    return found[1]


@pytest.fixture
def unknown_release(monkeypatch: pytest.MonkeyPatch) -> None:
    """A driver that can't tell which release it was installed from."""
    monkeypatch.setattr(oa, "pack_installed", lambda: None)


def test_a_cloud_brief_clones_the_latest_release_when_the_driver_names_none(
    unknown_release: None,
) -> None:
    text = cloud_brief("Fix the bug.")
    line = clone_command(text)
    assert "git ls-remote --tags --refs" in line and "sort -V" in line and oa.PACK_URL in line
    assert not re.search(
        r"--branch engineering-v\d", line
    )  # no tag written in: resolved when it runs
    assert "never from the checkout's vendored `.agents/skills`" in text
    # a role file inlined into the brief cites engineering-loop's other files, which the checkout may not hold
    assert "(`SKILL.md`, another role file, `references/<name>.md`)" in text
    assert "under `$HOME/pack/loop/skills/engineering-loop/`" in text
    assert (
        "{{" not in text and "}}" not in text
    )  # the preamble's format() left no escaped braces behind


def test_a_brief_that_pins_a_release_gets_that_release() -> None:
    text = cloud_brief("Fix the bug.\nPack: engineering-v0.33.1\n")
    assert clone_command(text).startswith("git clone -q --depth 1 --branch engineering-v0.33.1 ")
    assert "ls-remote" not in text and "the release this brief pins, engineering-v0.33.1" in text


def test_a_host_brief_names_no_pack_source() -> None:
    assert "$HOME/pack" not in oa.first_message(False, False, 9, "/tmp/r.md", None, "Fix the bug.")


def test_the_latest_tag_resolves_by_version_not_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unknown_release: None
) -> None:
    """The shell the line carries, run against a repo whose tags sort wrong as text (0.9 after 0.35), clones the
    highest release, and ignores tags that are no release."""
    repo = tmp_path / "pack"
    run = lambda *a: subprocess.run(a, cwd=repo, check=True, capture_output=True, text=True)
    repo.mkdir()
    run("git", "init", "-q")
    commit = ("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty")
    for tag in ("engineering-v0.9.2", "engineering-v0.35.2", "engineering-v0.10.0", "other-v9.0.0"):
        run(*commit, "-m", tag)  # one commit each, so the clone's commit names one tag
        run("git", "tag", tag)
    monkeypatch.setattr(oa, "PACK_URL", str(repo))
    command = clone_command(cloud_brief("Fix the bug.")).replace(
        '"$HOME/pack"', str(tmp_path / "out")
    )
    subprocess.run(["sh", "-c", command], check=True, capture_output=True)
    described = subprocess.run(
        ["git", "-C", str(tmp_path / "out"), "describe", "--tags", "--exact-match"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert described.stdout.strip() == "engineering-v0.35.2"


@pytest.mark.parametrize(
    "brief",
    [
        "Fix the bug.",
        "Run one command on commit de7ef97 to reproduce the failure. Then fix it.",
        "Fix this brief:\n```\n" + oa.cloud_run_brief("make test", "main", "a" * 40) + "```\n",
    ],
)
def test_pack_line_of_an_unpinned_worker_brief_asks_for_the_policy_check(brief: str) -> None:
    """#4364: a newest release that can't read the repo's policy stops the session before a build, not at land."""
    text = cloud_brief(brief)
    assert oa.POLICY_CHECK in text
    assert 'gatekeeper.py" check policy`' in text and "end `USER NEEDED`" in text
    assert "`Pack: engineering-vX.Y.Z`" in text


def test_a_cloud_run_brief_has_no_policy_check() -> None:
    """#5085: one command never lands, so a release that can't read the repo's policy doesn't stop it."""
    text = cloud_brief(oa.cloud_run_brief("make test", "main", "a" * 40), one_command=True)
    assert oa.PACK_URL in text and oa.POLICY_CHECK not in text


def test_a_pinned_brief_runs_its_release_without_the_check() -> None:
    assert oa.POLICY_CHECK not in cloud_brief("Fix the bug.\nPack: engineering-v0.33.1\n")


@pytest.mark.parametrize("release", ["engineering-v0.33.1", "engineering-v0.33.1-dev"])
def test_a_pin_overrides_the_drivers_release(release: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(oa, "pack_installed", lambda: "engineering-v0.40.0-dev")
    line = oa.pack_line(f"Fix the bug.\nPack: {release}\n")
    assert f"--branch {release} " in line and "0.40.0" not in line


def test_an_unpinned_brief_clones_the_drivers_release(monkeypatch: pytest.MonkeyPatch) -> None:
    """#5283: a newer tag's scripts may no longer take what the brief's role text says to run."""
    monkeypatch.setattr(oa, "pack_installed", lambda: "engineering-v0.33.1-dev")
    text = cloud_brief("Fix the bug.")
    assert clone_command(text).startswith(
        "git clone -q --depth 1 --branch engineering-v0.33.1-dev "
    )
    assert "ls-remote" not in text and oa.POLICY_CHECK in text


def driver(root: Path, skills: str) -> Path:
    return root / skills / "omnigent-agents" / "scripts" / "omnigent_agent.py"


def test_this_checkouts_driver_names_its_manifests_release() -> None:
    manifest = Path(__file__).parents[1] / ".claude-plugin" / "plugin.json"
    version = json.loads(manifest.read_text())["version"]
    assert oa.pack_installed() == f"engineering-v{version}-dev"


def test_a_plugin_cache_entry_names_its_release(tmp_path: Path) -> None:
    entry = tmp_path / "cache" / "market" / "omnigent" / "0.33.1"
    (entry / ".claude-plugin").mkdir(parents=True)
    manifest = {"name": "omnigent", "version": "0.33.1"}
    (entry / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifest))
    assert oa.pack_installed(driver(entry, "skills")) == "engineering-v0.33.1-dev"


def lock_entry(ref: str, package: str = "omnigent", repo: str = "kzarzycki/agent-skills") -> str:
    return (
        f"- repo_url: {repo}\n  name: {package}\n  resolved_ref: {ref}\n"
        f"  version: 0.33.1\n  virtual_path: {package}\n"
    )


@pytest.mark.parametrize(
    "ref,release",
    [
        ("omnigent-v0.33.1-dev", "engineering-v0.33.1-dev"),
        ("omnigent-v0.33.1", "engineering-v0.33.1"),
        ("a" * 40, "engineering-v0.33.1-dev"),
    ],
)
@pytest.mark.parametrize(
    "skills,lock", [(".agents/skills", "apm.lock.yaml"), (".claude/skills", ".apm/apm.lock.yaml")]
)
def test_an_apm_install_names_its_locked_release(
    tmp_path: Path, ref: str, release: str, skills: str, lock: str
) -> None:
    path = tmp_path / lock
    path.parent.mkdir(exist_ok=True)
    others = lock_entry("loop-v0.9.0-dev", "loop") + lock_entry("x", repo="someone/else")
    path.write_text("dependencies:\n" + others + lock_entry(ref))
    assert oa.pack_installed(driver(tmp_path, skills)) == release


def test_a_driver_with_no_manifest_and_no_lock_names_no_release(tmp_path: Path) -> None:
    assert oa.pack_installed(driver(tmp_path, ".agents/skills")) is None
    (tmp_path / "apm.lock.yaml").write_text("dependencies:\n" + lock_entry("x", "loop"))
    assert oa.pack_installed(driver(tmp_path, ".agents/skills")) is None
