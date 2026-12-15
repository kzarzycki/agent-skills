"""cos-ops finds a GitHub token beyond its own environment, and refuses a write with none (#4351)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cos-ops" / "src"))
from cos_ops.operations import CosOpsContext, CosOpsError, _gh_hosts_path

TOKEN_ENVS = ("GITHUB_COS_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")


@pytest.fixture
def no_env_token(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in TOKEN_ENVS:
        monkeypatch.delenv(name, raising=False)


def context(tmp_path: Path, hosts: str | None = None) -> tuple[CosOpsContext, list[dict[str, str]]]:
    sent: list[dict[str, str]] = []

    def fake_http(
        method: str, url: str, *, headers: dict[str, str], body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        sent.append(headers)
        return {"ok": True}

    home = tmp_path / "home"
    home.mkdir()
    hosts_path = tmp_path / "gh" / "hosts.yml"
    if hosts is not None:
        hosts_path.parent.mkdir()
        hosts_path.write_text(hosts, encoding="utf-8")
    ctx = CosOpsContext(
        home=home, enable_tracker=True, http_json=fake_http, gh_hosts_path=hosts_path
    )
    return ctx, sent


def create(ctx: CosOpsContext) -> None:
    ctx.cos_tracker_issue(action="create", repo="example/repo", title="x")


@pytest.mark.parametrize("winner", TOKEN_ENVS)
def test_the_environment_wins_in_order_over_the_hosts_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, no_env_token: None, winner: str
) -> None:
    for name in TOKEN_ENVS[TOKEN_ENVS.index(winner) :]:
        monkeypatch.setenv(name, f"from-{name}")
    ctx, sent = context(tmp_path, "github.com:\n  oauth_token: from-gh\n")
    create(ctx)
    assert sent[0]["Authorization"] == f"Bearer from-{winner}"


@pytest.mark.parametrize(
    "hosts",
    [
        "github.com:\n  oauth_token: from-gh\n  user: me\n",
        "github.com:\n  user: me\n  users:\n    me:\n      oauth_token: from-gh\n    other: {}\n",
    ],
)
def test_with_no_environment_token_gh_s_hosts_file_supplies_it(
    tmp_path: Path, no_env_token: None, hosts: str
) -> None:
    ctx, sent = context(tmp_path, hosts)
    create(ctx)
    assert sent[0]["Authorization"] == "Bearer from-gh"


@pytest.mark.parametrize(
    "hosts",
    [
        None,
        "github.com:\n  user: me\n  git_protocol: https\n",
        "enterprise.example:\n  oauth_token: x\n",
        ": : bad",
    ],
)
def test_a_write_with_no_token_anywhere_refuses_before_any_request(
    tmp_path: Path, no_env_token: None, hosts: str | None
) -> None:
    ctx, sent = context(tmp_path, hosts)
    with pytest.raises(
        CosOpsError, match="No GitHub token: set GITHUB_COS_TOKEN, GH_TOKEN or GITHUB_TOKEN"
    ):
        create(ctx)
    assert sent == []


def test_a_read_with_no_token_still_goes_unauthenticated(
    tmp_path: Path, no_env_token: None
) -> None:
    ctx, sent = context(tmp_path)
    ctx.cos_tracker_read(repo="example/repo", kind="issue", number=1)
    assert "Authorization" not in sent[0]


def test_the_hosts_file_is_found_where_gh_keeps_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_CONFIG_DIR", "/cfg/gh")
    assert _gh_hosts_path() == Path("/cfg/gh/hosts.yml")
    monkeypatch.delenv("GH_CONFIG_DIR")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/xdg")
    assert _gh_hosts_path() == Path("/xdg/gh/hosts.yml")
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert _gh_hosts_path() == Path.home() / ".config" / "gh" / "hosts.yml"


def test_a_hosts_file_that_is_no_utf_8_counts_as_none(tmp_path: Path, no_env_token: None) -> None:
    ctx, sent = context(tmp_path, "")
    assert ctx.gh_hosts_path is not None
    ctx.gh_hosts_path.write_bytes(b"github.com:\n  oauth_token: \xff\xfe\n")
    with pytest.raises(CosOpsError, match="No GitHub token"):
        create(ctx)
    assert sent == []


def test_cos_ops_parses_on_the_oldest_python_its_package_takes() -> None:
    """The wheel declares requires-python >=3.11: no syntax newer than that (a PEP 758 except) may ship."""
    import ast

    src = Path(__file__).resolve().parents[1] / "cos-ops" / "src" / "cos_ops"
    for module in src.rglob("*.py"):
        ast.parse(module.read_text(encoding="utf-8"), str(module), feature_version=(3, 11))
