"""``claude_cloud.py check`` on Antigravity cloud VMs (``agy-cloud``) (#5505)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_claude_cloud import World, cc, git, make_repo, world  # noqa: F401

EXPECTED_REQUIRED_TOOLS = ("git", "python3", "gh")
PRESET_SDK_VARS = (
    "ANDROID_HOME",
    "JAVA_HOME",
    "GOPATH",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "FLUTTER_HOME",
    "DOTNET_ROOT",
)


def _all_tools(name: str) -> str | None:
    return f"/usr/bin/{name}" if name in EXPECTED_REQUIRED_TOOLS else None


def _clear_cloud_and_sdk_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "CLAUDECODE",
        "CLAUDE_CODE_REMOTE",
        "ANTIGRAVITY_CLOUD",
        "ANTIGRAVITY_APP_DATA_DIR",
        "JULES_SESSION_ID",
        *PRESET_SDK_VARS,
    ):
        monkeypatch.delenv(var, raising=False)


@pytest.mark.parametrize(
    "env",
    [
        {"ANTIGRAVITY_CLOUD": "1"},
        {"ANTIGRAVITY_CLOUD": "true"},
        {"ANTIGRAVITY_CLOUD": "YES"},
        {"ANTIGRAVITY_CLOUD": "on"},
        {"JULES_SESSION_ID": "session-123"},
    ],
)
def test_is_agy_cloud_detects_positive_cloud_markers(env: dict[str, str]) -> None:
    assert cc.is_agy_cloud(env=env) is True


@pytest.mark.parametrize("value", ["", "   ", "0", "false", "FALSE", "no", "NO", "off", "OFF"])
def test_is_agy_cloud_rejects_falsy_antigravity_cloud_values(value: str) -> None:
    assert cc.is_agy_cloud(env={"ANTIGRAVITY_CLOUD": value}) is False


def test_is_agy_cloud_rejects_empty_and_whitespace_jules_session_id() -> None:
    assert cc.is_agy_cloud(env={}) is False
    assert cc.is_agy_cloud(env={"JULES_SESSION_ID": ""}) is False
    assert cc.is_agy_cloud(env={"JULES_SESSION_ID": "   "}) is False


def test_desktop_antigravity_install_stays_in_claude_mode(
    tmp_path: Path,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Local desktop markers (/opt/antigravity, ANTIGRAVITY_APP_DATA_DIR) do not trigger agy-cloud."""
    _clear_cloud_and_sdk_env(monkeypatch)
    monkeypatch.setenv("ANTIGRAVITY_APP_DATA_DIR", str(tmp_path / "antigravity-app-data"))

    assert cc.is_agy_cloud() is False

    root = make_repo(tmp_path, definition=None)
    code = cc.check(str(root))
    out = capfd.readouterr()

    assert code == 1
    assert "agy-cloud VM" not in out.out
    assert "harness claude is not allowed" in out.err


@pytest.mark.parametrize("claude_var", ["CLAUDECODE", "CLAUDE_CODE_REMOTE"])
@pytest.mark.parametrize(
    "cloud_marker",
    [
        {"ANTIGRAVITY_CLOUD": "1"},
        {"JULES_SESSION_ID": "session-123"},
    ],
)
def test_is_agy_cloud_is_false_inside_claude_session(
    claude_var: str, cloud_marker: dict[str, str]
) -> None:
    env = {claude_var: "1", **cloud_marker}
    assert cc.is_agy_cloud(env=env) is False


def test_check_succeeds_on_agy_cloud_without_claude_pin_or_pushed_head(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path, definition=None)
    git("checkout", "-q", "-b", "feature-local", cwd=root)
    # Uncommitted tracked change and unpushed branch are valid inside an agy-cloud VM
    (root / ".agents/scripts/cloud-setup.sh").write_text("#!/bin/sh\necho local\n")
    env = {"JULES_SESSION_ID": "session-123"}

    code = cc.check(str(root), env=env, which=_all_tools)
    out = capfd.readouterr()

    assert code == 0
    assert "ok, agy-cloud VM, feature-local at " in out.out
    assert "preset VM env vars" not in out.out
    assert out.err == ""
    assert not (root / cc.SETTINGS).exists()


def test_check_cli_uses_process_env_when_env_is_default_none(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    _clear_cloud_and_sdk_env(monkeypatch)
    monkeypatch.setenv("JULES_SESSION_ID", "session-from-process-env")
    monkeypatch.setattr(cc.shutil, "which", _all_tools)

    root = make_repo(tmp_path, definition=None)
    code = cc.main(["check", "--checkout", str(root)])
    out = capfd.readouterr()

    assert code == 0
    assert "ok, agy-cloud VM, main at " in out.out
    assert "preset VM env vars" not in out.out
    assert out.err == ""


def test_check_cli_explicit_agy_cloud_flag_works_without_cloud_marker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    _clear_cloud_and_sdk_env(monkeypatch)
    monkeypatch.setattr(cc.shutil, "which", _all_tools)

    root = make_repo(tmp_path, definition=None)
    code = cc.main(["check", "--checkout", str(root), "--agy-cloud"])
    out = capfd.readouterr()

    assert code == 0
    assert "ok, agy-cloud VM, main at " in out.out
    assert out.err == ""


def test_check_on_agy_cloud_allows_detached_head(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path, definition=None)
    head = git("rev-parse", "HEAD", cwd=root)
    git("checkout", "-q", "--detach", head, cwd=root)

    code = cc.check(str(root), env={"ANTIGRAVITY_CLOUD": "1"}, which=_all_tools)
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

    code = cc.check(str(root), env=env, which=_all_tools)
    out = capfd.readouterr()

    assert code == 0
    assert (
        f"preset VM env vars (ANDROID_HOME={sdk_dir}, JAVA_HOME={missing_jdk} (missing))" in out.out
    )
    assert "explicitly export project-owned SDK paths" in out.out
    assert "ok, agy-cloud VM, main at " in out.out


def test_check_on_agy_cloud_handles_oserror_on_invalid_sdk_path(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    root = make_repo(tmp_path, definition=None)
    overlong_path = str(tmp_path / ("a" * 300))
    env = {
        "ANTIGRAVITY_CLOUD": "1",
        "JAVA_HOME": overlong_path,
    }

    code = cc.check(str(root), env=env, which=_all_tools)
    out = capfd.readouterr()

    assert code == 0
    assert f"preset VM env vars (JAVA_HOME={overlong_path} (unavailable))" in out.out
    assert "ok, agy-cloud VM, main at " in out.out
    assert out.err == ""


@pytest.mark.parametrize("missing_tool", EXPECTED_REQUIRED_TOOLS)
def test_check_on_agy_cloud_fails_when_required_tool_is_missing(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], missing_tool: str
) -> None:
    root = make_repo(tmp_path, definition=None)
    env = {"ANTIGRAVITY_CLOUD": "1"}

    def missing_one(name: str) -> str | None:
        return None if name == missing_tool else _all_tools(name)

    code = cc.check(str(root), env=env, which=missing_one)
    out = capfd.readouterr()

    assert code == 1
    assert f"missing required tools on agy-cloud VM: {missing_tool}" in out.err
    assert "install required CLI tools explicitly" in out.err


def test_check_on_agy_cloud_fails_outside_git_checkout(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    plain_dir = tmp_path / "not-a-repo"
    plain_dir.mkdir()
    env = {"ANTIGRAVITY_CLOUD": "1"}

    code = cc.check(str(plain_dir), env=env, which=_all_tools)
    out = capfd.readouterr()

    assert code == 1
    assert "is not inside a git checkout" in out.err
