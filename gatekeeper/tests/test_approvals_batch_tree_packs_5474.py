"""#5474: ensure `batch_tree` has pinned packs installed before running `land.pre_land` in repos using
`skills: installed` whose `post-checkout` hook skips under `CI=true`."""

from __future__ import annotations

import hashlib
import os
import shlex
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from approvals_harness import (  # noqa: F401
    GITHUB_RULE,
    add,
    approvals,
    lands,
    put_policy,
)
from approvals_repos import git_in

TOOL_REL = ".agents/skills/gatekeeper/scripts/tool.py"
TOOL_DIR = ".agents/skills/gatekeeper"
TOOL_SCRIPT = """import os, sys
from pathlib import Path
log = Path(sys.argv[1])
with log.open("a") as fh:
    fh.write(f"{os.environ['LAND_HEAD']} {os.environ['LAND_BASE']} {Path('apm_modules/pkg/marker.txt').is_file()}\\n")
"""


def _sha(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _lock_yaml(files: dict[str, bytes], *, include_hashes: bool = True) -> str:
    dep: dict[str, Any] = {
        "repo_url": "kzarzycki/agent-skills",
        "virtual_path": "gatekeeper",
        "deployed_files": sorted({TOOL_DIR, *files}),
    }
    if include_hashes:
        dep["deployed_file_hashes"] = {path: _sha(data) for path, data in files.items()}
    return yaml.safe_dump({"lockfile_version": "4", "dependencies": [dep]})


def _make_fake_apm(
    tmp_path: Path,
    *,
    tool_bytes: bytes,
    log_path: Path,
    exit_code: int = 0,
    write_file: bool = True,
) -> Path:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir(exist_ok=True)
    fake_apm = fake_bin / "apm"
    write_snippet = (
        f"dst = Path({TOOL_REL!r})\n"
        "dst.parent.mkdir(parents=True, exist_ok=True)\n"
        f"dst.write_bytes({tool_bytes!r})\n"
        if write_file
        else ""
    )
    fake_apm.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"Path({str(log_path)!r}).write_text(' '.join(sys.argv[1:]) + '\\n')\n"
        f"{write_snippet}"
        f"sys.exit({exit_code})\n"
    )
    fake_apm.chmod(fake_apm.stat().st_mode | stat.S_IXUSR)
    return fake_bin


def _install_ci_skipping_post_checkout(work: Path) -> None:
    """Install a git post-checkout hook that skips under CI=true (matching `skills: installed` repos)."""
    git_dir = Path(git_in(work, "rev-parse", "--git-common-dir").strip())
    hooks = git_dir / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / "post-checkout"
    hook.write_text('#!/bin/sh\n[ "${CI:-}" = true ] && exit 0\nexit 0\n')
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)


def _setup_installed_skills_repo(
    lands: dict[str, Any],
    *,
    tool_body: bytes | None = None,
    extra_base_files: dict[str, str] | None = None,
) -> Path:
    """Configure `lands` as a `skills: installed` repo: `.agents/skills/` and `apm_modules/` are git-ignored,
    `apm.lock.yaml` is committed on `main`, and `land.pre_land` runs the installed pack script."""
    work = lands["work"]
    runs = work.parent / "pre_land_5474.log"
    body = tool_body if tool_body is not None else TOOL_SCRIPT.encode()
    git_in(work, "switch", "-q", "--detach", "origin/main")
    (work / ".gitignore").write_text(".agents/skills/\napm_modules/\n")
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: body}))
    for rel, content in (extra_base_files or {}).items():
        path = work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    git_in(work, "add", "-A")
    git_in(work, "commit", "-qm", "configure installed skills lock")
    git_in(work, "push", "-q", "origin", "HEAD:main")
    git_in(work, "fetch", "-q", "origin")
    _install_ci_skipping_post_checkout(work)
    put_policy(
        work,
        add(
            GITHUB_RULE,
            "loop",
            f"pre_land: {shlex.join([sys.executable, TOOL_REL, str(runs)])}\n",
        ),
    )
    return runs


def test_matching_lock_copies_deployed_files_under_ci_true(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under CI=true, `check merge` and `land` copy matching pinned pack files (and `apm_modules`) from the caller
    checkout into `batch_tree` without invoking any installer, so `pre_land` sees the installed pack and succeeds."""
    runs = _setup_installed_skills_repo(lands)
    work = lands["work"]
    tool = work / TOOL_REL
    tool.parent.mkdir(parents=True, exist_ok=True)
    tool.write_bytes(TOOL_SCRIPT.encode())
    marker = work / "apm_modules/pkg/marker.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok\n")

    monkeypatch.setenv("CI", "true")
    monkeypatch.setattr(
        approvals,
        "_install_batch_packs",
        lambda *_a: pytest.fail("installer should not run when caller lock matches"),
    )

    base = lands["main"]()
    head = lands["open"](7, {"7.txt": "7\n"})
    # Restore caller's checkout to main so its apm.lock.yaml matches origin/main
    git_in(work, "switch", "-q", "--detach", "origin/main")

    assert approvals.main(["check", "merge", "7"]) == 0
    code, lines = lands["land"]()
    assert code == 0, lines
    assert lands["merged"]() == ["7"]
    assert runs.read_text().splitlines() == [
        f"{head} {base} True",
        f"{head} {base} True",
    ]


def test_mismatched_lock_falls_back_to_repo_install_script(
    lands: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the caller's `apm.lock.yaml` differs from `origin/main`'s — even when the caller checkout has a regular
    file matching the base's digest — `ensure_batch_packs` refuses to copy and falls back to `.agents/scripts/_install_packs.sh`."""
    install_log = lands["work"].parent / "install_script.log"
    install_script = (
        f"#!{sys.executable}\n"
        "from pathlib import Path\n"
        f"Path({str(install_log)!r}).write_text('ran\\n')\n"
        f"dst = Path({TOOL_REL!r})\n"
        "dst.parent.mkdir(parents=True, exist_ok=True)\n"
        f"dst.write_text({TOOL_SCRIPT!r})\n"
    )
    runs = _setup_installed_skills_repo(
        lands,
        extra_base_files={".agents/scripts/_install_packs.sh": install_script},
    )
    work = lands["work"]
    script_path = work / ".agents/scripts/_install_packs.sh"
    script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR)
    git_in(work, "add", ".agents/scripts/_install_packs.sh")
    git_in(work, "commit", "-qm", "mark install script executable")
    git_in(work, "push", "-q", "origin", "HEAD:main")
    git_in(work, "fetch", "-q", "origin")

    monkeypatch.setenv("CI", "true")
    head = lands["open"](7, {"7.txt": "7\n"})
    # Populate caller with the exact base-digest file while changing ONLY apm.lock.yaml bytes
    # (keeping caller's lock consistent with caller's installed file so match_lock() passes),
    # so removing the lock byte-equality check fails this test.
    caller_tool = work / TOOL_REL
    caller_tool.parent.mkdir(parents=True, exist_ok=True)
    caller_tool.write_bytes(TOOL_SCRIPT.encode())
    (work / "apm.lock.yaml").write_text(
        "# caller lock differs from base\n" + _lock_yaml({TOOL_REL: TOOL_SCRIPT.encode()})
    )

    base = lands["main"]()
    assert approvals.main(["check", "merge", "7"]) == 0
    assert install_log.read_text() == "ran\n"
    assert runs.read_text().splitlines() == [f"{head} {base} False"]


def test_equal_lock_with_missing_leaf_file_falls_back_to_apm_install_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When `caller` and `work` have identical locks and `caller` has the parent directory but is missing a leaf
    deployed file, `ensure_batch_packs` falls back to `apm install --frozen`."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    expected = b"print('pinned')\n"
    lock_text = _lock_yaml({TOOL_REL: expected})
    (work / "apm.lock.yaml").write_text(lock_text)
    (caller / "apm.lock.yaml").write_text(lock_text)
    # Parent directory exists in caller, but leaf file TOOL_REL is missing
    (caller / TOOL_DIR).mkdir(parents=True, exist_ok=True)

    apm_log = tmp_path / "apm.log"
    fake_bin = _make_fake_apm(tmp_path, tool_bytes=expected, log_path=apm_log)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")

    approvals.ensure_batch_packs(work, caller=caller)
    assert apm_log.read_text().strip() == "install --frozen"
    assert (work / TOOL_REL).read_bytes() == expected


def test_hash_mismatch_in_caller_falls_back_to_apm_install_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When caller has a file whose digest does not match `deployed_file_hashes`, `ensure_batch_packs` falls back to
    `apm install --frozen`."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    expected = b"print('pinned')\n"
    lock_text = _lock_yaml({TOOL_REL: expected})
    (work / "apm.lock.yaml").write_text(lock_text)
    (caller / "apm.lock.yaml").write_text(lock_text)
    stale = caller / TOOL_REL
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"print('stale')\n")

    apm_log = tmp_path / "apm.log"
    fake_bin = _make_fake_apm(tmp_path, tool_bytes=expected, log_path=apm_log)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")

    approvals.ensure_batch_packs(work, caller=caller)
    assert apm_log.read_text().strip() == "install --frozen"
    assert (work / TOOL_REL).read_bytes() == expected


def test_fallback_uses_mise_exec_when_apm_is_not_on_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When neither an install script nor `apm` is on PATH, `ensure_batch_packs` runs `mise exec -- apm install --frozen`."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    expected = b"print('via-mise')\n"
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: expected}))

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    mise_log = tmp_path / "mise.log"
    fake_mise = fake_bin / "mise"
    fake_mise.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"Path({str(mise_log)!r}).write_text(' '.join(sys.argv[1:]) + '\\n')\n"
        f"dst = Path({TOOL_REL!r})\n"
        "dst.parent.mkdir(parents=True, exist_ok=True)\n"
        f"dst.write_bytes({expected!r})\n"
    )
    fake_mise.chmod(fake_mise.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(fake_bin))

    approvals.ensure_batch_packs(work, caller=caller)
    assert mise_log.read_text().strip() == "exec -- apm install --frozen"
    assert (work / TOOL_REL).read_bytes() == expected


def test_ci_skipping_project_script_falls_back_to_apm_install_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When a repo's install script exits 0 without installing (e.g. skipping under CI=true), `ensure_batch_packs`
    falls back to `apm install --frozen`, or refuses cleanly if neither `apm` nor `mise` is available."""
    expected = b"print('from-frozen-apm')\n"
    ci_skip_script = '#!/bin/sh\n[ "${CI:-}" = true ] && exit 0\nexit 0\n'

    # 1. With `apm` available on PATH, falls back cleanly to `apm install --frozen`
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: expected}))
    script = work / ".agents/scripts/_install_packs.sh"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(ci_skip_script)
    script.chmod(script.stat().st_mode | stat.S_IXUSR)

    apm_log = tmp_path / "apm.log"
    fake_bin = _make_fake_apm(tmp_path, tool_bytes=expected, log_path=apm_log)
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")

    approvals.ensure_batch_packs(work, caller=caller)
    assert apm_log.read_text().strip() == "install --frozen"
    assert (work / TOOL_REL).read_bytes() == expected

    # 2. Without `apm` or `mise` on PATH, refuses clearly naming missing entries
    work2 = tmp_path / "work2"
    work2.mkdir()
    (work2 / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: expected}))
    script2 = work2 / ".agents/scripts/_install_packs.sh"
    script2.parent.mkdir(parents=True, exist_ok=True)
    script2.write_text(ci_skip_script)
    script2.chmod(script2.stat().st_mode | stat.S_IXUSR)
    empty_bin = tmp_path / "empty_bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))

    with pytest.raises(approvals.Refused, match="left required apm.lock.yaml entries missing"):
        approvals.ensure_batch_packs(work2, caller=caller)


def test_wrong_version_installer_is_refused_before_pre_land(
    lands: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When an installer exits 0 after writing a file whose digest does not match the base lock, `ensure_batch_packs`
    refuses clearly BEFORE `land.pre_land` runs."""
    wrong_script = (
        f"#!{sys.executable}\n"
        "from pathlib import Path\n"
        f"dst = Path({TOOL_REL!r})\n"
        "dst.parent.mkdir(parents=True, exist_ok=True)\n"
        "dst.write_text('raise SystemExit(0)  # wrong version\\n')\n"
    )
    runs = _setup_installed_skills_repo(
        lands,
        extra_base_files={".agents/scripts/_install_packs.sh": wrong_script},
    )
    work = lands["work"]
    script_path = work / ".agents/scripts/_install_packs.sh"
    script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR)
    git_in(work, "add", ".agents/scripts/_install_packs.sh")
    git_in(work, "commit", "-qm", "mark wrong installer executable")
    git_in(work, "push", "-q", "origin", "HEAD:main")
    git_in(work, "fetch", "-q", "origin")

    monkeypatch.setenv("CI", "true")
    lands["open"](7, {"7.txt": "7\n"})
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: b"# force installer\n"}))

    assert approvals.main(["check", "merge", "7"]) == 1
    assert "digest mismatch" in capsys.readouterr().out
    assert not runs.exists()


def test_dir_for_hashed_file_in_caller_falls_back_to_clean_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory at a hashed file path in caller must NOT satisfy `deployed_file_hashes` and must fall back to
    clean installation."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    expected = b"print('regular-file')\n"
    lock_text = _lock_yaml({TOOL_REL: expected})
    (work / "apm.lock.yaml").write_text(lock_text)
    (caller / "apm.lock.yaml").write_text(lock_text)
    # Create a directory where a hashed regular file is expected
    (caller / TOOL_REL).mkdir(parents=True, exist_ok=True)
    (caller / TOOL_REL / "decoy.txt").write_text("not a file\n")

    apm_log = tmp_path / "apm.log"
    fake_bin = _make_fake_apm(tmp_path, tool_bytes=expected, log_path=apm_log)
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")

    approvals.ensure_batch_packs(work, caller=caller)
    assert apm_log.read_text().strip() == "install --frozen"
    assert (work / TOOL_REL).is_file()
    assert (work / TOOL_REL).read_bytes() == expected


def test_apm_modules_copy_failure_falls_back_without_partial_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When `caller/apm_modules` contains a symlink, `_copy_batch_packs` returns False BEFORE writing deployed files
    into `work`, so `ensure_batch_packs` falls back to clean installation instead of leaving `pre_land` without `apm_modules`."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    expected = b"print('pinned')\n"
    lock_text = _lock_yaml({TOOL_REL: expected})
    (work / "apm.lock.yaml").write_text(lock_text)
    (caller / "apm.lock.yaml").write_text(lock_text)
    caller_tool = caller / TOOL_REL
    caller_tool.parent.mkdir(parents=True, exist_ok=True)
    caller_tool.write_bytes(expected)

    secret = tmp_path / "secret.txt"
    secret.write_text("secret\n")
    (caller / "apm_modules/pkg").mkdir(parents=True, exist_ok=True)
    (caller / "apm_modules/pkg/link.txt").symlink_to(secret)

    installed: list[tuple[Path, bool]] = []

    def fake_install(w: Path, _paths: list[Path], _hashes: dict[Path, str]) -> None:
        # Confirm no partial deployment was written before falling back
        installed.append((w, (w / TOOL_REL).exists()))

    monkeypatch.setattr(approvals, "_install_batch_packs", fake_install)
    approvals.ensure_batch_packs(work, caller=caller)
    assert installed == [(work, False)]


def test_repo_without_lock_or_with_committed_skills_is_unaffected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Repos without `apm.lock.yaml`, or where package `dependencies` deployed files are already committed in `work`
    (even if unrelated `local_deployed_files` are missing), perform no copy or install."""
    monkeypatch.setattr(
        approvals,
        "_copy_batch_packs",
        lambda *_a, **_k: pytest.fail("should not copy when unaffected"),
    )
    monkeypatch.setattr(
        approvals,
        "_install_batch_packs",
        lambda *_a, **_k: pytest.fail("should not install when unaffected"),
    )

    # 1. Repo without apm.lock.yaml
    no_lock = tmp_path / "no_lock"
    no_lock.mkdir()
    approvals.ensure_batch_packs(no_lock, caller=tmp_path)

    # 2. Repo with committed package skills + missing unrelated local_deployed_files
    committed = tmp_path / "committed"
    committed.mkdir()
    body = b"print('committed')\n"
    lock_data = {
        "lockfile_version": "4",
        "dependencies": [
            {
                "repo_url": "kzarzycki/agent-skills",
                "virtual_path": "gatekeeper",
                "deployed_files": [TOOL_DIR, TOOL_REL],
                "deployed_file_hashes": {TOOL_REL: _sha(body)},
            }
        ],
        "local_deployed_files": [".agents/local/missing.md"],
        "local_deployed_file_hashes": {".agents/local/missing.md": _sha(b"local\n")},
    }
    (committed / "apm.lock.yaml").write_text(yaml.safe_dump(lock_data))
    dst = committed / TOOL_REL
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(body)
    approvals.ensure_batch_packs(committed, caller=tmp_path)


@pytest.mark.parametrize(
    ("lock_data", "expected_match"),
    [
        ({"dependencies": None}, "non-list `dependencies`"),
        ({"dependencies": "not-a-list"}, "non-list `dependencies`"),
        ({"dependencies": ["not-a-mapping"]}, "non-mapping entry in `dependencies`"),
        ({"dependencies": [{"deployed_files": None}]}, "non-list `deployed_files`"),
        ({"dependencies": [{"deployed_files": "not-a-list"}]}, "non-list `deployed_files`"),
        ({"dependencies": [{"deployed_files": [123]}]}, "non-string deployed path"),
        ({"dependencies": [{"deployed_file_hashes": None}]}, "non-mapping `deployed_file_hashes`"),
        (
            {"dependencies": [{"deployed_file_hashes": ["not-a-mapping"]}]},
            "non-mapping `deployed_file_hashes`",
        ),
        (
            {"dependencies": [{"deployed_file_hashes": {TOOL_REL: 123}}]},
            "non-string value in `deployed_file_hashes`",
        ),
    ],
)
def test_malformed_lock_collection_types_raise_refused(
    tmp_path: Path, lock_data: dict[str, Any], expected_match: str
) -> None:
    """Malformed collection types in `apm.lock.yaml` raise `Refused` naming the invalid field."""
    work = tmp_path / "work"
    work.mkdir()
    (work / "apm.lock.yaml").write_text(yaml.safe_dump(lock_data))
    with pytest.raises(approvals.Refused, match=expected_match):
        approvals.ensure_batch_packs(work, caller=tmp_path)


@pytest.mark.parametrize(
    "bad_path",
    [
        "../outside.py",
        "/etc/passwd",
        ".agents/../../escape.py",
        ".agents\\skills\\evil.py",
        ".agents/skills/nul\x00.py",
    ],
)
def test_path_traversal_in_lock_is_refused(tmp_path: Path, bad_path: str) -> None:
    """Unsafe paths in `apm.lock.yaml`'s `deployed_files` are refused before touching the filesystem."""
    work = tmp_path / "work"
    caller = tmp_path / "caller"
    work.mkdir()
    caller.mkdir()
    lock = yaml.safe_dump(
        {"lockfile_version": "4", "dependencies": [{"deployed_files": [bad_path]}]}
    )
    (work / "apm.lock.yaml").write_text(lock)
    (caller / "apm.lock.yaml").write_text(lock)
    with pytest.raises(approvals.Refused, match="unsafe deployed path"):
        approvals.ensure_batch_packs(work, caller=caller)


def test_second_install_script_location_and_non_executable_script(tmp_path: Path) -> None:
    """A non-executable `scripts/_install_packs.sh` (second location) is invoked via `bash` and installs pinned packs."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    expected = b"print('from-scripts-dir')\n"
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: expected}))
    script = work / "scripts/_install_packs.sh"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(
        "#!/bin/sh\n"
        f"mkdir -p {shlex.quote(str(Path(TOOL_REL).parent))}\n"
        f"printf '%s\\n' \"print('from-scripts-dir')\" > {shlex.quote(TOOL_REL)}\n"
    )
    # Explicitly ensure the script is NOT executable
    script.chmod(0o644)

    approvals.ensure_batch_packs(work, caller=caller)
    assert (work / TOOL_REL).read_bytes() == expected


def test_failing_installer_raises_refused_with_exit_code(tmp_path: Path) -> None:
    """A project installer that exits non-zero raises `Refused` including the exit code and output tail."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: b"print('x')\n"}))
    script = work / ".agents/scripts/_install_packs.sh"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("#!/bin/sh\necho 'boom: registry unreachable'\nexit 23\n")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)

    with pytest.raises(approvals.Refused, match="exited 23") as exc_info:
        approvals.ensure_batch_packs(work, caller=caller)
    assert "boom: registry unreachable" in str(exc_info.value)


def test_directory_only_deployment_and_trailing_slash_normalization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory-only entry in `deployed_files` (with trailing slash and no child entries) is normalized and copied
    recursively from caller into `work`."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    lock = yaml.safe_dump(
        {
            "lockfile_version": "4",
            "dependencies": [{"deployed_files": [".agents/skills/extra-pack/"]}],
        }
    )
    (work / "apm.lock.yaml").write_text(lock)
    (caller / "apm.lock.yaml").write_text(lock)
    nested = caller / ".agents/skills/extra-pack/sub/helper.py"
    nested.parent.mkdir(parents=True, exist_ok=True)
    nested.write_text("VALUE = 42\n")

    monkeypatch.setattr(
        approvals,
        "_install_batch_packs",
        lambda *_a: pytest.fail("installer should not run for valid directory-only copy"),
    )
    approvals.ensure_batch_packs(work, caller=caller)
    assert (work / ".agents/skills/extra-pack/sub/helper.py").read_text() == "VALUE = 42\n"


def test_symlinks_in_caller_are_not_copied_and_symlinks_in_work_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A symlink in caller is refused for copying (falling back to clean install), and a symlink in `work`
    (including at `apm_modules`) is refused outright."""
    secret = tmp_path / "secret.txt"
    secret.write_text("top-secret\n")

    # 1. Symlink in caller must NOT be copied into work
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    lock = _lock_yaml({TOOL_REL: b"top-secret\n"}, include_hashes=False)
    (work / "apm.lock.yaml").write_text(lock)
    (caller / "apm.lock.yaml").write_text(lock)
    link = caller / TOOL_REL
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(secret)

    installed: list[Path] = []
    monkeypatch.setattr(approvals, "_install_batch_packs", lambda w, *_a: installed.append(w))
    approvals.ensure_batch_packs(work, caller=caller)
    assert installed == [work]
    assert not (work / TOOL_REL).exists()

    # 2. Symlink in work along deployed path must be refused outright
    work2 = tmp_path / "work2"
    work2.mkdir()
    (work2 / "apm.lock.yaml").write_text(lock)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (work2 / ".agents").mkdir()
    (work2 / ".agents/skills").symlink_to(outside_dir)
    with pytest.raises(approvals.Refused, match="traverses a symlink"):
        approvals.ensure_batch_packs(work2, caller=caller)

    # 3. Symlink in work at `apm_modules` must be refused outright before copying anything
    caller3 = tmp_path / "caller3"
    work3 = tmp_path / "work3"
    caller3.mkdir()
    work3.mkdir()
    body = b"print('ok')\n"
    lock3 = _lock_yaml({TOOL_REL: body})
    (work3 / "apm.lock.yaml").write_text(lock3)
    (caller3 / "apm.lock.yaml").write_text(lock3)
    (caller3 / TOOL_REL).parent.mkdir(parents=True, exist_ok=True)
    (caller3 / TOOL_REL).write_bytes(body)
    (caller3 / "apm_modules/pkg").mkdir(parents=True, exist_ok=True)
    (caller3 / "apm_modules/pkg/a.txt").write_text("a\n")
    (work3 / "apm_modules").symlink_to(outside_dir)
    with pytest.raises(approvals.Refused, match="traverses a symlink"):
        approvals.ensure_batch_packs(work3, caller=caller3)
    assert not (work3 / TOOL_REL).exists()


def test_symlinked_work_apm_modules_refused_without_caller_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F10: A symlinked `work/apm_modules` is refused once missing deployments are detected, even when `caller` has no
    `apm.lock.yaml` (so copy would fall back to the installer)."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    outside = tmp_path / "outside"
    caller.mkdir()
    work.mkdir()
    outside.mkdir()
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: b"print('ok')\n"}))
    (work / "apm_modules").symlink_to(outside)

    monkeypatch.setattr(
        approvals,
        "_install_batch_packs",
        lambda *_a: pytest.fail("installer must not run when work/apm_modules is a symlink"),
    )
    with pytest.raises(approvals.Refused, match="traverses a symlink"):
        approvals.ensure_batch_packs(work, caller=caller)


@pytest.mark.skipif(os.geteuid() == 0, reason="root bypasses chmod 0o000 permissions")
def test_unreadable_file_and_dir_in_caller_apm_modules_fall_back_without_partial_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F5: Both an unreadable file and an unreadable directory inside `caller/apm_modules` cleanly fall back to the
    installer with no partial deployed files or `apm_modules` written into `work`."""
    expected = b"print('pinned')\n"
    lock_text = _lock_yaml({TOOL_REL: expected})

    # 1. Unreadable file in caller/apm_modules
    caller1 = tmp_path / "caller1"
    work1 = tmp_path / "work1"
    caller1.mkdir()
    work1.mkdir()
    (work1 / "apm.lock.yaml").write_text(lock_text)
    (caller1 / "apm.lock.yaml").write_text(lock_text)
    (caller1 / TOOL_REL).parent.mkdir(parents=True, exist_ok=True)
    (caller1 / TOOL_REL).write_bytes(expected)
    unreadable_file = caller1 / "apm_modules/pkg/unreadable.txt"
    unreadable_file.parent.mkdir(parents=True, exist_ok=True)
    unreadable_file.write_text("secret\n")
    unreadable_file.chmod(0o000)

    installed1: list[tuple[Path, bool, bool]] = []

    def fake_install1(w: Path, _paths: list[Path], _hashes: dict[Path, str]) -> None:
        installed1.append((w, (w / TOOL_REL).exists(), (w / "apm_modules").exists()))

    try:
        monkeypatch.setattr(approvals, "_install_batch_packs", fake_install1)
        approvals.ensure_batch_packs(work1, caller=caller1)
    finally:
        unreadable_file.chmod(0o644)
    assert installed1 == [(work1, False, False)]

    # 2. Unreadable subdirectory in caller/apm_modules
    caller2 = tmp_path / "caller2"
    work2 = tmp_path / "work2"
    caller2.mkdir()
    work2.mkdir()
    (work2 / "apm.lock.yaml").write_text(lock_text)
    (caller2 / "apm.lock.yaml").write_text(lock_text)
    (caller2 / TOOL_REL).parent.mkdir(parents=True, exist_ok=True)
    (caller2 / TOOL_REL).write_bytes(expected)
    unreadable_dir = caller2 / "apm_modules/pkg/locked_dir"
    unreadable_dir.mkdir(parents=True, exist_ok=True)
    (unreadable_dir / "nested.txt").write_text("inside\n")
    unreadable_dir.chmod(0o000)

    installed2: list[tuple[Path, bool, bool]] = []

    def fake_install2(w: Path, _paths: list[Path], _hashes: dict[Path, str]) -> None:
        installed2.append((w, (w / TOOL_REL).exists(), (w / "apm_modules").exists()))

    try:
        monkeypatch.setattr(approvals, "_install_batch_packs", fake_install2)
        approvals.ensure_batch_packs(work2, caller=caller2)
    finally:
        unreadable_dir.chmod(0o755)
    assert installed2 == [(work2, False, False)]


def test_copy_oserror_mid_apm_modules_rolls_back_partial_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F5: An `OSError` raised during the `apm_modules` copy phase rolls back already-written deployed files and
    directories before falling back to `_install_batch_packs`."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    expected = b"print('pinned')\n"
    lock_text = _lock_yaml({TOOL_REL: expected})
    (work / "apm.lock.yaml").write_text(lock_text)
    (caller / "apm.lock.yaml").write_text(lock_text)
    (caller / TOOL_REL).parent.mkdir(parents=True, exist_ok=True)
    (caller / TOOL_REL).write_bytes(expected)
    marker = caller / "apm_modules/pkg/marker.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("ok\n")

    real_copy2 = shutil.copy2

    def failing_copy2(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
        if "apm_modules" in Path(src).parts:
            raise PermissionError("simulated unreadable file during copy")
        return real_copy2(src, dst, *args, **kwargs)

    installed: list[tuple[Path, bool, bool]] = []

    def fake_install(w: Path, _paths: list[Path], _hashes: dict[Path, str]) -> None:
        installed.append((w, (w / TOOL_REL).exists(), (w / "apm_modules").exists()))

    monkeypatch.setattr(approvals.shutil, "copy2", failing_copy2)
    monkeypatch.setattr(approvals, "_install_batch_packs", fake_install)
    approvals.ensure_batch_packs(work, caller=caller)
    assert installed == [(work, False, False)]


@pytest.mark.parametrize(
    ("write_file", "tool_bytes", "expected_match"),
    [
        (False, b"", "missing:"),
        (True, b"raise SystemExit(0)  # stale frozen output\n", "digest mismatch"),
    ],
)
def test_frozen_apm_missing_or_stale_output_is_refused_before_pre_land(
    lands: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    write_file: bool,
    tool_bytes: bytes,
    expected_match: str,
) -> None:
    """F9: When `apm install --frozen` exits 0 but leaves required files missing or with a wrong digest,
    `ensure_batch_packs` refuses clearly before `land.pre_land` runs."""
    runs = _setup_installed_skills_repo(lands)
    work = lands["work"]
    apm_log = tmp_path / "apm.log"
    fake_bin = _make_fake_apm(
        tmp_path, tool_bytes=tool_bytes, log_path=apm_log, exit_code=0, write_file=write_file
    )
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")

    lands["open"](7, {"7.txt": "7\n"})
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: b"# force frozen installer\n"}))

    assert approvals.main(["check", "merge", "7"]) == 1
    assert expected_match in capsys.readouterr().out
    assert apm_log.read_text().strip() == "install --frozen"
    assert not runs.exists()


@pytest.mark.parametrize(
    ("mode", "expected_match"),
    [
        ("dir", "not a regular file"),
        ("symlink_parent", "traverses a symlink"),
    ],
)
def test_project_installer_dir_or_symlink_parent_at_hashed_path_refused_before_pre_land(
    lands: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mode: str,
    expected_match: str,
) -> None:
    """F9: When a project install script exits 0 after creating a directory or a symlinked parent at a hashed file
    path, `ensure_batch_packs` refuses clearly before `land.pre_land` runs."""
    if mode == "dir":
        installer_body = (
            f"#!{sys.executable}\n"
            "from pathlib import Path\n"
            f"Path({TOOL_REL!r}).mkdir(parents=True, exist_ok=True)\n"
        )
    else:
        outside = tmp_path / "outside_skills"
        outside.mkdir()
        installer_body = (
            f"#!{sys.executable}\n"
            "from pathlib import Path\n"
            "Path('.agents').mkdir(parents=True, exist_ok=True)\n"
            f"Path('.agents/skills').symlink_to({str(outside)!r})\n"
            f"dst = Path({TOOL_REL!r})\n"
            "dst.parent.mkdir(parents=True, exist_ok=True)\n"
            f"dst.write_text({TOOL_SCRIPT!r})\n"
        )
    runs = _setup_installed_skills_repo(
        lands,
        extra_base_files={".agents/scripts/_install_packs.sh": installer_body},
    )
    work = lands["work"]
    script_path = work / ".agents/scripts/_install_packs.sh"
    script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR)
    git_in(work, "add", ".agents/scripts/_install_packs.sh")
    git_in(work, "commit", "-qm", "mark bad installer executable")
    git_in(work, "push", "-q", "origin", "HEAD:main")
    git_in(work, "fetch", "-q", "origin")

    monkeypatch.setenv("CI", "true")
    lands["open"](7, {"7.txt": "7\n"})
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: b"# force installer\n"}))

    assert approvals.main(["check", "merge", "7"]) == 1
    assert expected_match in capsys.readouterr().out
    assert not runs.exists()
