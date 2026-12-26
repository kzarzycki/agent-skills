"""#5281: installed packs are git-ignored, so a branch switch with no re-sync leaves the other branch's gatekeeper under
this branch's `apm.lock.yaml`. `check build`, `check merge`, `land` and `record` refuse there, judging and recording
nothing, and go on once the install matches the lock, where there is no lock and in the pack's own repo."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from approvals_harness import SCRIPTS, approvals, git_in
from test_approvals_policy_floor_5246 import (
    CLEAN,
    COMMANDS,
    acted,  # noqa: F401 - a fixture
    based,
    fresh,  # noqa: F401 - a fixture
    ran,
)

PACK = "kzarzycki/agent-skills"
ROOTS = (".agents/skills", ".claude/skills")
REFUSED = "the packs installed here are not the ones apm.lock.yaml pins"
VERSIONS = {
    "main": {"gatekeeper/SKILL.md": "v1\n", "gatekeeper/scripts/tool.py": "RULE = 1\n"},
    "pr": {"gatekeeper/SKILL.md": "v2\n", "gatekeeper/scripts/tool.py": "RULE = 2\n"},
}


def sha(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def deployed(files: dict[str, str]) -> dict[str, bytes]:
    return {f"{root}/{name}": text.encode() for root in ROOTS for name, text in files.items()}


def package(files: dict[str, bytes], repo: str = PACK, name: str = "gatekeeper") -> dict[str, Any]:
    """A dependency as APM locks it: each skill's folder listed beside its files, which alone have a hash."""
    folders = {"/".join(path.split("/")[:3]) for path in files if "/skills/" in path}
    return {
        "repo_url": repo,
        "virtual_path": name,
        "deployed_files": sorted({*files, *folders}),
        "deployed_file_hashes": {path: sha(data) for path, data in files.items()},
    }


def lock(*packages: dict[str, Any]) -> str:
    return yaml.safe_dump({"lockfile_version": "4", "dependencies": list(packages)})


def write(repo: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(data)


def install(repo: Path, branch: str) -> None:
    """What `apm install` leaves on `branch`: its pack's files, any other version's overwritten."""
    write(repo, deployed(VERSIONS[branch]))


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A consumer on `main`, whose lock pins another pack version than `pr`'s, with nothing installed yet."""
    based(tmp_path, monkeypatch, CLEAN)
    repo = tmp_path / "repo"
    git_in(repo, "switch", "-q", "main")
    for branch in ("main", "pr"):
        git_in(repo, "switch", "-qC", branch)
        (repo / ".gitignore").write_text(".agents/skills/\n.claude/skills/\n.claude/hooks/\n")
        (repo / "apm.lock.yaml").write_text(lock(package(deployed(VERSIONS[branch]))))
        git_in(repo, "add", "-A")
        git_in(repo, "commit", "-qm", f"pin of {branch}")
    git_in(repo, "push", "-q", "origin", "main")
    git_in(repo, "switch", "-q", "main")
    return repo


def refusal() -> str | None:
    try:
        approvals.match_lock()
    except approvals.Refused as exc:
        return str(exc)
    return None


@pytest.mark.parametrize("command", COMMANDS)
def test_a_branch_switch_without_a_resync_refuses_each_command_until_the_install_matches(
    command: str,
    repo: Path,
    acted: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    git_in(repo, "switch", "-q", "pr")
    install(repo, "pr")
    git_in(repo, "switch", "-q", "main")
    code, said = ran(command, tmp_path, capsys)
    assert (code, acted) == (1, []), said
    assert (
        f"{REFUSED}, as after a branch switch with no re-sync: .agents/skills/gatekeeper/" in said
    )
    assert "Nothing was judged or recorded: run `apm install`" in said and "agent:sync" in said
    install(repo, "main")
    _, said = ran(command, tmp_path, capsys)
    assert len(acted) == 1, said
    assert "apm.lock.yaml" not in said


@pytest.mark.parametrize("command", COMMANDS)
def test_a_repo_without_a_lock_goes_on(
    command: str,
    repo: Path,
    acted: list[str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    install(repo, "pr")
    git_in(repo, "rm", "-q", "apm.lock.yaml")
    git_in(repo, "commit", "-qm", "no lock")
    _, said = ran(command, tmp_path, capsys)
    assert len(acted) == 1, said


def test_the_packs_own_repo_goes_on_whatever_its_lock_pins(repo: Path) -> None:
    install(repo, "pr")
    assert refusal()
    write(repo, {"gatekeeper/skills/gatekeeper/scripts/gatekeeper.py": b""})
    assert refusal() is None


def test_the_other_verbs_that_judge_or_record_refuse_and_the_ones_that_only_read_do_not(
    repo: Path,
    acted: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    install(repo, "pr")
    for argv in (["auto-land", "7"], ["affected-tests", "--record"], ["approve", "spec", "12"]):
        assert approvals.main(argv) == 1 and acted == []
        assert REFUSED in capsys.readouterr().out, argv
    for argv in (["check", "policy"], ["timeouts"], ["affected-tests"]):
        approvals.main(argv)
        assert REFUSED not in capsys.readouterr().out, argv


def test_check_json_carries_the_refusal(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    install(repo, "pr")
    assert approvals.main(["check", "merge", "7", "--json"]) == 1
    document = json.loads(capsys.readouterr().out)
    assert (document["state"], document["exit"]) == ("refused", 1)
    assert REFUSED in document["errors"][0]


def test_a_missing_file_is_a_mismatch_and_a_skills_folder_with_none_is_not_installed(
    repo: Path,
) -> None:
    assert refusal() is None  # nothing installed: a fresh worktree or a CI checkout
    install(repo, "main")
    shutil.rmtree(repo / ".claude/skills")
    assert refusal() is None
    nested = {
        ".agents/skills/gatekeeper/skills/inner/a.md": b"x"
    }  # the skill's own folder, of its install
    (repo / "apm.lock.yaml").write_text(lock(package(deployed(VERSIONS["main"]) | nested)))
    said = refusal()
    assert said and "skills/inner/a.md (missing)" in said
    write(repo, nested)
    (repo / ".agents/skills/gatekeeper/scripts/tool.py").unlink()
    said = refusal()
    assert said and "re-sync: .agents/skills/gatekeeper/scripts/tool.py (missing). Nothing" in said


def test_a_long_list_is_cut_to_three_and_counted(repo: Path) -> None:
    install(repo, "pr")
    said = refusal()
    names = ("SKILL.md", "scripts/tool.py")
    first = [f"{root}/gatekeeper/{name}" for root in ROOTS for name in names][:3]
    assert said and f"re-sync: {', '.join(first)} and 1 more. Nothing" in said


def test_a_checkouts_line_endings_are_no_mismatch_but_binary_content_is_compared_as_it_is(
    repo: Path,
) -> None:
    root = ".agents/skills/gatekeeper"
    names = (f"{root}/SKILL.md", f"{root}/nul.bin", f"{root}/latin.bin")
    lf = dict(zip(names, (b"a\nb\n", b"a\0\nb", b"\xff\nb")))
    (repo / "apm.lock.yaml").write_text(lock(package(lf)))
    write(repo, {names[0]: b"a\r\nb\r\n", names[1]: lf[names[1]], names[2]: lf[names[2]]})
    assert refusal() is None
    write(repo, {names[1]: b"a\0\r\nb", names[2]: b"\xff\r\nb"})
    said = refusal()
    assert said and names[1] in said and names[2] in said and names[0] not in said
    write(repo, {**lf, names[0]: b"a\rb\n"})  # a bare CR is content
    assert refusal()


def test_only_the_packs_skills_count(repo: Path) -> None:
    """A hook decides no gate and is ignored in checkouts that track their skills; another author's skill is theirs."""
    install(repo, "main")
    hook = package({".claude/hooks/guards-hooks/hooks/g.py": b"x"}, name="guards-hooks")
    other = package({".agents/skills/other/SKILL.md": b"x"}, repo="someone/else", name="other")
    pack = package(deployed(VERSIONS["main"]))
    (repo / "apm.lock.yaml").write_text(lock(pack, hook, other))
    write(
        repo, {".claude/hooks/guards-hooks/hooks/g.py": b"y", ".agents/skills/other/SKILL.md": b"y"}
    )
    assert refusal() is None
    sibling = package({".agents/skills/github-tracker/SKILL.md": b"x"}, name="github")
    (repo / "apm.lock.yaml").write_text(lock(pack, sibling))
    said = refusal()
    assert said and ".agents/skills/github-tracker/SKILL.md (missing)" in said


def test_the_packs_skills_count_with_no_gatekeeper_among_them(repo: Path) -> None:
    loop = package({".agents/skills/engineering-loop/SKILL.md": b"x"}, name="loop")
    (repo / "apm.lock.yaml").write_text(lock(loop))
    write(repo, {".agents/skills/engineering-loop/SKILL.md": b"y"})
    said = refusal()
    assert said and ".agents/skills/engineering-loop/SKILL.md" in said


def test_a_mirror_of_the_pack_is_matched_too(repo: Path) -> None:
    mirror = [
        package(deployed(VERSIONS["main"]), repo="org/mirror"),
        package({".agents/skills/github-tracker/SKILL.md": b"x"}, repo="org/mirror", name="github"),
    ]
    (repo / "apm.lock.yaml").write_text(lock(*mirror))
    install(repo, "main")
    said = refusal()
    assert said and "github-tracker/SKILL.md (missing)" in said and "tool.py" not in said


def test_a_lock_with_no_hashes_can_not_show_a_match(repo: Path) -> None:
    install(repo, "main")
    pack = package(deployed(VERSIONS["main"]))
    del pack["deployed_file_hashes"]
    (repo / "apm.lock.yaml").write_text(lock(pack))
    said = refusal()
    assert said and "SKILL.md (the lock records no hash of it)" in said
    assert "gatekeeper (" not in said  # the skill's folder is no file


@pytest.mark.parametrize(
    "text", ["<<<<<<< HEAD\na: [\n", "- a\n", "dependencies: [x]\n", "dependencies: 3\n"]
)
def test_a_lock_that_can_not_be_read_is_refused(repo: Path, text: str) -> None:
    (repo / "apm.lock.yaml").write_text(text)
    said = refusal()
    assert said and said.startswith("apm.lock.yaml can't be read (") and "`apm install`" in said


@pytest.mark.parametrize("text", ["lockfile_version: '4'\ndependencies: []\n", "# none\n", ""])
def test_a_lock_that_pins_nothing_has_nothing_to_match(repo: Path, text: str) -> None:
    (repo / "apm.lock.yaml").write_text(text)
    assert refusal() is None


RUNS = {
    "check build": ["check", "build", "--issue", "12"],
    "check merge": ["check", "merge", "7"],
    "land": ["land", "7"],
    "record approval": ["record", "approval", "spec", "12"],
    "record verdict": ["record", "verdict", "7", "report.md"],
    "record checks": ["record", "checks", "--record"],
}


def installed_gatekeeper(repo: Path, tmp_path: Path) -> Any:
    """Installs the real gatekeeper in `repo`, locks it, and returns a runner of that copy whose `gh` logs its calls."""
    skill = repo / ".claude/skills/gatekeeper"
    shutil.copytree(SCRIPTS, skill / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    (skill / "SKILL.md").write_text("installed\n")
    files = {
        path.relative_to(repo).as_posix(): path.read_bytes()
        for path in skill.rglob("*")
        if path.is_file()
    }
    (repo / "apm.lock.yaml").write_text(lock(package(files)))
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "install the real one")
    (tmp_path / "bin").mkdir()
    gh = tmp_path / "bin/gh"
    gh.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/gh.log"\nexit 1\n')
    gh.chmod(0o755)

    def run(argv: list[str]) -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if k != approvals.WORKING_TREE_POLICY}
        return subprocess.run(
            [sys.executable, "-B", str(skill / "scripts/gatekeeper.py"), *argv],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
            env=env | {"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"},
        )

    return run


def test_the_installed_script_itself_refuses_on_the_other_branch_and_touches_nothing(
    repo: Path, tmp_path: Path
) -> None:
    """The real command from its git-ignored install, on a branch whose lock pins another version and on one whose lock
    has no gatekeeper at all: exit 1, no call to the forge and no ref written."""
    git_in(repo, "switch", "-qC", "newer")
    run = installed_gatekeeper(repo, tmp_path)
    assert REFUSED not in run(RUNS["check merge"]).stdout
    assert (tmp_path / "gh.log").exists()  # with a match it goes on to the forge
    (tmp_path / "gh.log").unlink()
    git_in(repo, "switch", "-q", "main")
    git_in(repo, "switch", "-qC", "bare")
    (repo / "apm.lock.yaml").write_text("dependencies: []\n")
    git_in(repo, "commit", "-qam", "no pack")
    refs = git_in(repo, "for-each-ref")
    for branch in ("main", "bare"):
        git_in(repo, "switch", "-q", branch)
        for name, argv in RUNS.items():
            done = run(argv)
            assert done.returncode == 1 and REFUSED in done.stdout, (branch, name, done)
            assert branch == "main" or "gatekeeper.py (not in the lock)" in done.stdout
    assert not (tmp_path / "gh.log").exists() and git_in(repo, "for-each-ref") == refs


def test_a_tracked_or_outside_copy_the_lock_does_not_name_is_no_other_branchs_install(
    repo: Path, tmp_path: Path
) -> None:
    (repo / "apm.lock.yaml").write_text("dependencies: []\n")
    run = installed_gatekeeper(repo, tmp_path)
    (repo / "apm.lock.yaml").write_text("dependencies: []\n")
    assert "gatekeeper.py (not in the lock)" in run(RUNS["check merge"]).stdout
    (repo / ".gitignore").write_text("")
    assert REFUSED not in run(RUNS["check merge"]).stdout
    (repo / ".gitignore").write_text(".work/\n.claude/\n")
    clone = repo / ".work/pack/gatekeeper/skills/gatekeeper/scripts"
    shutil.copytree(repo / ".claude/skills/gatekeeper/scripts", clone)
    done = subprocess.run(
        [sys.executable, "-B", str(clone / "gatekeeper.py"), *RUNS["check merge"]],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert REFUSED not in done.stdout and "can't be read" not in done.stdout
