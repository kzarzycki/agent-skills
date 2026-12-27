"""``claude_cloud.py check`` on Antigravity cloud VMs (``agy-cloud``) (#5505)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_claude_cloud import cc, git, make_repo


def _all_tools(name: str) -> str | None:
    return f"/usr/bin/{name}" if name in cc.AGY_REQUIRED_TOOLS else None


def test_is_agy_cloud_detects_env_vars_and_root_marker(tmp_path: Path) -> None:
    missing_root = tmp_path / "no-antigravity"
    present_root = tmp_path / "opt-antigravity"
    present_root.mkdir()

    assert cc.is_agy_cloud(env={}, agy_root=missing_root) is False
    assert cc.is_agy_cloud(env={"ANTIGRAVITY_APP_DATA_DIR": "/tmp/app"}, agy_root=missing_root)
    assert cc.is_agy_cloud(env={"ANTIGRAVITY_CLOUD": "1"}, agy_root=missing_root)
    assert cc.is_agy_cloud(env={}, agy_root=present_root) is True


@pytest.mark.parametrize("claude_var", ["CLAUDECODE", "CLAUDE_CODE_REMOTE"])
def test_is_agy_cloud_is_false_inside_claude_session(tmp_path: Path, claude_var: str) -> None:
    present_root = tmp_path / "opt-antigravity"
    present_root.mkdir()
    env = {claude_var: "1", "ANTIGRAVITY_APP_DATA_DIR": "/tmp/app"}
    assert cc.is_agy_cloud(env=env, agy_root=present_root) is False


def test_check_succeeds_on_agy_cloud_without_claude_pin_or_pushed_head(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path, definition=None)
    git("checkout", "-q", "-b", "feature-local", cwd=root)
    # Uncommitted tracked change and unpushed branch are valid inside an agy-cloud VM
    (root / ".agents/scripts/cloud-setup.sh").write_text("#!/bin/sh\necho local\n")
    missing_root = tmp_path / "no-antigravity"
    env = {"ANTIGRAVITY_APP_DATA_DIR": "/home/antigravity/.gemini"}

    code = cc.check(str(root), env=env, which=_all_tools, agy_root=missing_root)
    out = capfd.readouterr()

    assert code == 0
    assert "ok, agy-cloud VM, feature-local at " in out.out
    assert "preset VM env vars" not in out.out
    assert out.err == ""
    assert not (root / cc.SETTINGS).exists()


def test_check_on_agy_cloud_allows_detached_head(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path, definition=None)
    head = git("rev-parse", "HEAD", cwd=root)
    git("checkout", "-q", "--detach", head, cwd=root)
    present_root = tmp_path / "opt-antigravity"
    present_root.mkdir()

    code = cc.check(str(root), env={}, which=_all_tools, agy_root=present_root)
    out = capfd.readouterr()

    assert code == 0
    assert f"ok, agy-cloud VM, detached at {head[:12]}" in out.out


def test_check_on_agy_cloud_notes_preset_sdk_env_vars_without_failing(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path, definition=None)
    sdk_dir = tmp_path / "android-sdk"
    sdk_dir.mkdir()
    missing_jdk = tmp_path / "no-such-jdk"
    env = {
        "ANTIGRAVITY_CLOUD": "1",
        "ANDROID_HOME": str(sdk_dir),
        "JAVA_HOME": str(missing_jdk),
    }

    code = cc.check(str(root), env=env, which=_all_tools, agy_root=tmp_path / "absent")
    out = capfd.readouterr()

    assert code == 0
    assert f"ANDROID_HOME={sdk_dir}" in out.out
    assert f"JAVA_HOME={missing_jdk} (missing)" in out.out
    assert "explicitly export project-owned SDK paths" in out.out
    assert "ok, agy-cloud VM, main at " in out.out


def test_check_on_agy_cloud_fails_when_required_tool_is_missing(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path, definition=None)
    env = {"ANTIGRAVITY_CLOUD": "1"}

    def missing_gh(name: str) -> str | None:
        return None if name == "gh" else f"/usr/bin/{name}"

    code = cc.check(str(root), env=env, which=missing_gh, agy_root=tmp_path / "absent")
    out = capfd.readouterr()

    assert code == 1
    assert "missing required tools on agy-cloud VM: gh" in out.err
    assert "install required CLI tools explicitly" in out.err


def test_check_on_agy_cloud_fails_outside_git_checkout(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    plain_dir = tmp_path / "not-a-repo"
    plain_dir.mkdir()
    env = {"ANTIGRAVITY_CLOUD": "1"}

    code = cc.check(str(plain_dir), env=env, which=_all_tools, agy_root=tmp_path / "absent")
    out = capfd.readouterr()

    assert code == 1
    assert "is not inside a git checkout" in out.err
