"""check build installs the git hooks a checkout lacks, or says how (#2422)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from approvals_harness import approvals, git_in
from approvals_repos import committed

INSTALL = "pre-commit install -t pre-commit -t commit-msg -t pre-push"
INSTALL_DEFAULT = "pre-commit install"


@pytest.fixture(autouse=True)
def hooks_in_the_template_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A host whose global git config has an `init.templatedir` holding a pre-commit hook must not leak it into the
    repos below: every test runs with such a config, and the fixture's own `GIT_TEMPLATE_DIR` overrides it."""
    template = tmp_path / "template" / "hooks"
    template.mkdir(parents=True)
    (template / "pre-commit").write_text("#!/bin/sh\n")
    config = tmp_path / "global.gitconfig"
    config.write_text(f"[init]\n\ttemplatedir = {template.parent}\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    empty = tmp_path / "empty-template"
    empty.mkdir()
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(empty))


@pytest.fixture
def where(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """A real repo and a linked worktree of it, each with a config and no hook; `check build`'s GitHub half stubbed."""
    repo = tmp_path / "repo"
    committed(repo)
    # a template repo built before this test's environment may hold host-templated hooks (e.g. post-checkout):
    # clear every file in hooks/ before creating the linked worktree so none leaks into the test
    hooks_dir = (repo / git_in(repo, "rev-parse", "--git-path", "hooks").strip()).resolve()
    if hooks_dir.is_dir():
        for hook_file in hooks_dir.iterdir():
            if hook_file.is_file() or hook_file.is_symlink():
                hook_file.unlink()
    assert not (repo / ".git" / "hooks" / "pre-commit").exists()
    (repo / ".pre-commit-config.yaml").write_text("repos: []\n")
    git_in(repo, "add", "-A")
    git_in(repo, "commit", "-qm", "config")
    linked = tmp_path / "linked"
    git_in(repo, "worktree", "add", "-q", "-b", "side", str(linked))
    monkeypatch.setattr(approvals, "unbuilt", lambda *_a: 0)
    monkeypatch.setattr(approvals, "toplevel", lambda: Path.cwd().resolve())
    return {"repo": repo, "linked": linked, "bin": tmp_path / "bin"}


def fake_pre_commit(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    present: bool,
    *,
    exit_code: int = 0,
) -> Path:
    """A `pre-commit` that writes the hook git resolves for the cwd (or fails with exit_code), or none on PATH."""
    log = where["bin"].parent / "pre-commit.log"
    bin_dir = where["bin"]
    bin_dir.mkdir(exist_ok=True)
    if present:
        tool = bin_dir / "pre-commit"
        if exit_code == 0:
            body = (
                "#!/bin/sh\n"
                'echo "$@" >> "' + str(log) + '"\n'
                "hook=$(git rev-parse --git-path hooks/pre-commit)\n"
                'mkdir -p "$(dirname "$hook")" && : > "$hook"\n'
            )
        else:
            body = f'#!/bin/sh\necho "$@" >> "{log}"\nexit {exit_code}\n'
        tool.write_text(body)
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
    git = Path(os.popen("command -v git").read().strip()).parent
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{git}{os.pathsep}/usr/bin:/bin")
    return log


def hook_of(cwd: Path, hook_type: str = "pre-commit") -> Path:
    """The hook path git resolves for this checkout: a linked worktree's is the main repo's (shared hooks)."""
    return (cwd / git_in(cwd, "rev-parse", "--git-path", f"hooks/{hook_type}").strip()).resolve()


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_a_missing_hook_is_installed_when_pre_commit_is_on_the_path(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    log = fake_pre_commit(where, monkeypatch, present=True)
    monkeypatch.chdir(where[kind])
    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    err = capsys.readouterr().err
    assert log.read_text().strip() == "install -t pre-commit -t commit-msg -t pre-push"
    assert [line for line in err.splitlines() if "git hooks" in line] == [
        f"installed the git hooks: `{INSTALL}`"
    ]


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_without_pre_commit_one_warning_names_the_install_command_and_the_check_passes(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    fake_pre_commit(where, monkeypatch, present=False)
    monkeypatch.chdir(where[kind])
    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    warnings = [line for line in capsys.readouterr().err.splitlines() if INSTALL in line]
    assert len(warnings) == 1 and warnings[0].startswith("warning:")


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_an_installed_hook_or_no_config_does_nothing(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    log = fake_pre_commit(where, monkeypatch, present=True)
    cwd = where[kind]
    monkeypatch.chdir(cwd)
    hook = hook_of(cwd)
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\n")
    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    hook.unlink()
    (cwd / ".pre-commit-config.yaml").unlink()
    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    err = capsys.readouterr().err
    assert not log.exists() and "git hooks" not in err and INSTALL not in err


def _write_hook(cwd: Path, hook_type: str) -> Path:
    hook = hook_of(cwd, hook_type)
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\n")
    return hook


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_default_install_hook_types_installs_when_any_configured_hook_is_missing(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    log = fake_pre_commit(where, monkeypatch, present=True)
    cwd = where[kind]
    monkeypatch.chdir(cwd)
    (cwd / ".pre-commit-config.yaml").write_text(
        "default_install_hook_types: [pre-commit, commit-msg, pre-push, post-checkout]\nrepos: []\n"
    )
    _write_hook(cwd, "pre-commit")
    _write_hook(cwd, "commit-msg")
    _write_hook(cwd, "pre-push")
    assert not hook_of(cwd, "post-checkout").exists()

    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    err = capsys.readouterr().err
    assert log.read_text().strip() == "install"
    assert [line for line in err.splitlines() if "git hooks" in line] == [
        f"installed the git hooks: `{INSTALL_DEFAULT}`"
    ]


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_default_install_hook_types_installs_when_middle_hook_is_missing(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    log = fake_pre_commit(where, monkeypatch, present=True)
    cwd = where[kind]
    monkeypatch.chdir(cwd)
    (cwd / ".pre-commit-config.yaml").write_text(
        "default_install_hook_types: [pre-commit, commit-msg, pre-push, post-checkout]\nrepos: []\n"
    )
    _write_hook(cwd, "pre-commit")
    _write_hook(cwd, "pre-push")
    _write_hook(cwd, "post-checkout")
    assert not hook_of(cwd, "commit-msg").exists()

    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    err = capsys.readouterr().err
    assert log.read_text().strip() == "install"
    assert [line for line in err.splitlines() if "git hooks" in line] == [
        f"installed the git hooks: `{INSTALL_DEFAULT}`"
    ]


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_default_install_hook_types_skips_when_all_configured_hooks_exist(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    log = fake_pre_commit(where, monkeypatch, present=True)
    cwd = where[kind]
    monkeypatch.chdir(cwd)
    (cwd / ".pre-commit-config.yaml").write_text(
        "default_install_hook_types: [pre-commit, commit-msg, pre-push, post-checkout]\nrepos: []\n"
    )
    for hook_type in ("pre-commit", "commit-msg", "pre-push", "post-checkout"):
        _write_hook(cwd, hook_type)

    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    err = capsys.readouterr().err
    assert not log.exists() and "git hooks" not in err and INSTALL_DEFAULT not in err


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_default_install_hook_types_post_checkout_only(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    log = fake_pre_commit(where, monkeypatch, present=True)
    cwd = where[kind]
    monkeypatch.chdir(cwd)
    (cwd / ".pre-commit-config.yaml").write_text(
        "default_install_hook_types: [post-checkout]\nrepos: []\n"
    )
    # pre-commit hook present, but post-checkout missing -> runs plain `pre-commit install`
    _write_hook(cwd, "pre-commit")
    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    err = capsys.readouterr().err
    assert log.read_text().strip() == "install"
    assert [line for line in err.splitlines() if "git hooks" in line] == [
        f"installed the git hooks: `{INSTALL_DEFAULT}`"
    ]

    # post-checkout present, pre-commit absent -> does NOT run pre-commit
    log.unlink()
    hook_of(cwd, "pre-commit").unlink(missing_ok=True)
    _write_hook(cwd, "post-checkout")
    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    err = capsys.readouterr().err
    assert not log.exists() and "git hooks" not in err


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_default_install_hook_types_warns_with_plain_install_when_pre_commit_missing(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    fake_pre_commit(where, monkeypatch, present=False)
    cwd = where[kind]
    monkeypatch.chdir(cwd)
    (cwd / ".pre-commit-config.yaml").write_text(
        "default_install_hook_types: [pre-commit, post-checkout]\nrepos: []\n"
    )
    _write_hook(cwd, "pre-commit")

    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    warnings = [
        line for line in capsys.readouterr().err.splitlines() if f"`{INSTALL_DEFAULT}`" in line
    ]
    assert len(warnings) == 1 and warnings[0].startswith("warning:")
    assert "post-checkout" in warnings[0]
    assert "no git pre-commit hook is installed" not in warnings[0]
    assert INSTALL not in warnings[0]


@pytest.mark.parametrize("kind", ["repo", "linked"])
def test_default_install_hook_types_warns_on_nonzero_exit_and_stays_nonfatal(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
) -> None:
    log = fake_pre_commit(where, monkeypatch, present=True, exit_code=2)
    cwd = where[kind]
    monkeypatch.chdir(cwd)
    (cwd / ".pre-commit-config.yaml").write_text(
        "default_install_hook_types: [pre-commit, post-checkout]\nrepos: []\n"
    )
    _write_hook(cwd, "pre-commit")

    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    assert log.read_text().strip() == "install"
    warnings = [
        line for line in capsys.readouterr().err.splitlines() if f"`{INSTALL_DEFAULT}`" in line
    ]
    assert len(warnings) == 1 and warnings[0].startswith("warning:")
    assert "exit 2" in warnings[0]
    assert INSTALL not in warnings[0]


@pytest.mark.parametrize(
    "config_bytes",
    [
        b"default_install_hook_types: []\nrepos: []\n",
        b"default_install_hook_types: pre-commit\nrepos: []\n",
        b"default_install_hook_types: ['../evil']\nrepos: []\n",
        b"default_install_hook_types: [pre-commit, 123]\nrepos: []\n",
        b"default_install_hook_types: [post-checkot]\nrepos: []\n",
        b"default_install_hook_types: [post-checkout, manual]\nrepos: []\n",
        f"default_install_hook_types: [{'x' * 500}]\nrepos: []\n".encode(),
        b"default_install_hook_types: [\n",
        b"- pre-commit\n",
        b"[2025-02-30]\n",
        b"\xff\xfe\x00",
    ],
)
def test_invalid_or_empty_default_install_hook_types_falls_back_to_precommit_install(
    where: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    config_bytes: bytes,
) -> None:
    log = fake_pre_commit(where, monkeypatch, present=True)
    cwd = where["repo"]
    monkeypatch.chdir(cwd)
    (cwd / ".pre-commit-config.yaml").write_bytes(config_bytes)

    assert approvals.main(["check", "build", "--issue", "1"]) == 0
    err = capsys.readouterr().err
    assert log.read_text().strip() == "install -t pre-commit -t commit-msg -t pre-push"
    assert [line for line in err.splitlines() if "git hooks" in line] == [
        f"installed the git hooks: `{INSTALL}`"
    ]
