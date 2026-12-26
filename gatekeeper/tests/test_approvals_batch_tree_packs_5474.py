"""#5474: ensure `batch_tree` has pinned packs installed before running `land.pre_land` in repos using
`skills: installed` whose `post-checkout` hook skips under `CI=true`."""

from __future__ import annotations

import hashlib
import os
import shlex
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
        lambda _w: pytest.fail("installer should not run when caller lock matches"),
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
    """When the caller's `apm.lock.yaml` differs from `origin/main`'s, `ensure_batch_packs` falls back to the repo's
    pack-install script (`.agents/scripts/_install_packs.sh`) in `batch_tree`."""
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
    # Caller has a different lock than origin/main
    (work / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: b"# other version\n"}))

    base = lands["main"]()
    assert approvals.main(["check", "merge", "7"]) == 0
    assert install_log.read_text() == "ran\n"
    assert runs.read_text().splitlines() == [f"{head} {base} False"]


def test_missing_caller_files_or_hash_mismatch_falls_back_to_apm_install_frozen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When caller lacks the deployed files (or has a hash mismatch), `ensure_batch_packs` falls back to
    `apm install --frozen`."""
    caller = tmp_path / "caller"
    work = tmp_path / "work"
    caller.mkdir()
    work.mkdir()
    expected = b"print('pinned')\n"
    lock_text = _lock_yaml({TOOL_REL: expected})
    (work / "apm.lock.yaml").write_text(lock_text)
    (caller / "apm.lock.yaml").write_text(lock_text)
    # Caller has a stale/tampered file that does not match deployed_file_hashes
    stale = caller / TOOL_REL
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b"print('stale')\n")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    apm_log = tmp_path / "apm.log"
    fake_apm = fake_bin / "apm"
    fake_apm.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"Path({str(apm_log)!r}).write_text(' '.join(sys.argv[1:]) + '\\n')\n"
        f"dst = Path({TOOL_REL!r})\n"
        "dst.parent.mkdir(parents=True, exist_ok=True)\n"
        f"dst.write_bytes({expected!r})\n"
    )
    fake_apm.chmod(fake_apm.stat().st_mode | stat.S_IXUSR)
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


def test_repo_without_lock_or_with_committed_skills_is_unaffected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Repos without `apm.lock.yaml` or where deployed files are already committed in `work` perform no copy or install."""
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

    # 2. Repo with committed skills (all deployed files already exist in work)
    committed = tmp_path / "committed"
    committed.mkdir()
    body = b"print('committed')\n"
    (committed / "apm.lock.yaml").write_text(_lock_yaml({TOOL_REL: body}))
    dst = committed / TOOL_REL
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(body)
    approvals.ensure_batch_packs(committed, caller=tmp_path)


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


def test_symlinks_in_caller_are_not_copied_and_symlinks_in_work_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A symlink in caller is refused for copying (falling back to clean install), and a symlink in `work` is refused."""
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
    monkeypatch.setattr(approvals, "_install_batch_packs", lambda w: installed.append(w))
    approvals.ensure_batch_packs(work, caller=caller)
    assert installed == [work]
    assert not (work / TOOL_REL).exists()

    # 2. Symlink in work must be refused outright
    work2 = tmp_path / "work2"
    work2.mkdir()
    (work2 / "apm.lock.yaml").write_text(lock)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (work2 / ".agents").mkdir()
    (work2 / ".agents/skills").symlink_to(outside_dir)
    with pytest.raises(approvals.Refused, match="traverses a symlink"):
        approvals.ensure_batch_packs(work2, caller=caller)
