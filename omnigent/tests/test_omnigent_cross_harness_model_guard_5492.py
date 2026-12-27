"""omnigent_agent.py: harness-aware role default models and cross-harness model guard (#5492)."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    FakeOmnigent,
    no_sleep,
    omnigent_agent,
)


@pytest.fixture(scope="module")
def _git_repo_seed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    seed = tmp_path_factory.mktemp("git-repo-seed")
    subprocess.run(["git", "init", "-q", str(seed)], check=True)
    return seed


@pytest.fixture
def make_repo(tmp_path: Path, _git_repo_seed: Path) -> Callable[[str], Path]:
    counter = 0

    def _make(loop_yml: str) -> Path:
        nonlocal counter
        counter += 1
        root = tmp_path / f"repo-{counter}"
        shutil.copytree(_git_repo_seed, root)
        agents_dir = root / ".agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        lines = loop_yml.splitlines(keepends=True)
        local_lines = [line for line in lines if line.startswith("harnesses:")]
        repo_lines = [line for line in lines if not line.startswith("harnesses:")]
        (agents_dir / "loop.yml").write_text("".join(repo_lines))
        if local_lines:
            (agents_dir / "loop.local.yml").write_text("".join(local_lines))
        return root

    return _make


def _http_501(*_args: object, **_kwargs: object) -> list[str]:
    err = omnigent_agent.Fail(
        "GET model-options: HTTP 501 Not Implemented: no configured model for harness 'acp'"
    )
    err.status = 501
    raise err


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("opus", "claude"),
        ("sonnet", "claude"),
        ("haiku", "claude"),
        ("fable", "claude"),
        ("fable-5-2", "claude"),
        ("opus[1m]", "claude"),
        ("claude-opus-5-5", "claude"),
        ("claude-sonnet-4-6", "claude"),
        ("claude-haiku-4-5", "claude"),
        ("claude-fable-5-2", "claude"),
        ("gemini-4-neon-medium", "gemini"),
        ("gemini-helium-medium", "gemini"),
        ("gemini-2.5-pro", "gemini"),
        ("helium", "gemini"),
        ("helium-medium", "gemini"),
        ("neon", "gemini"),
        ("neon-high", "gemini"),
        ("carbon", "gemini"),
        ("hydrogen", "gemini"),
        ("argon", "gemini"),
        ("gpt-6.3-astra", "codex"),
        ("gpt-6.1-sol", "codex"),
        ("codex-mini", "codex"),
        ("o1", "codex"),
        ("o1-pro", "codex"),
        ("o3", "codex"),
        ("o3-mini", "codex"),
        ("o4-mini", "codex"),
        ("custom-vendor-model", ""),
        ("", ""),
        (None, ""),
    ],
)
def test_model_family_classification(model: str | None, expected: str) -> None:
    assert omnigent_agent.model_family(model) == expected


@pytest.mark.parametrize(
    ("agent", "harness", "target_name"),
    [
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "agy-cloud"),
        ("antigravity-native-ui", omnigent_agent.AGY_HARNESS, "agy"),
        ("codex", "codex-native", "codex"),
    ],
)
@pytest.mark.parametrize("as_lead", [True, False])
def test_role_default_opus_fails_fast_for_non_claude_harnesses_without_fallback(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    agent: str,
    harness: str,
    target_name: str,
    as_lead: bool,
) -> None:
    """When loop.yml sets lead.model/worker.model: opus and no compatible default exists for the
    target harness, start() refuses pre-launch and names --model without booting any session/VM."""
    repo = make_repo(
        "harnesses: [claude, agy, codex]\n"
        "agents:\n"
        "  lead:\n"
        "    model: opus\n"
        "  worker:\n"
        "    model: opus\n"
    )
    og = FakeOmnigent()
    og.harnesses = {agent: harness}
    monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            agent,
            "t",
            "do X",
            tmp_path / "r.md",
            None if as_lead else role_file("worker.md"),
            0,
            top_level=as_lead,
            workspace=str(repo),
            permission_mode=omnigent_agent.BYPASS
            if harness == omnigent_agent.AGY_HARNESS and not as_lead
            else None,
        )
    msg = str(exc_info.value)
    assert "opus" in msg
    assert target_name in msg
    assert "--model" in msg
    assert not og.sessions


@pytest.mark.parametrize(
    ("agent", "harness", "target_name"),
    [
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "agy-cloud"),
        ("antigravity-native-ui", omnigent_agent.AGY_HARNESS, "agy"),
        ("codex", "codex-native", "codex"),
    ],
)
def test_role_default_fable_fails_fast_for_non_claude_harnesses(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
    agent: str,
    harness: str,
    target_name: str,
) -> None:
    """Role default `fable` is classified as Claude family and refused on non-Claude harnesses."""
    repo = make_repo("harnesses: [claude, agy, codex]\nagents:\n  lead:\n    model: fable\n")
    og = FakeOmnigent()
    og.harnesses = {agent: harness}
    monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            agent,
            "t",
            "do X",
            tmp_path / "r.md",
            None,
            0,
            top_level=True,
            workspace=str(repo),
        )
    msg = str(exc_info.value)
    assert "fable" in msg
    assert target_name in msg
    assert "--model" in msg
    assert not og.sessions


@pytest.mark.parametrize(
    ("agent", "harness", "target_name"),
    [
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "agy-cloud"),
        ("antigravity-native-ui", omnigent_agent.AGY_HARNESS, "agy"),
        ("codex", "codex-native", "codex"),
    ],
)
def test_worker_without_role_model_when_only_lead_model_opus_fails_fast(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    agent: str,
    harness: str,
    target_name: str,
) -> None:
    """Starting a worker with no worker.model when loop.yml only sets lead.model: opus fails
    fast naming --model rather than launching with model=None."""
    repo = make_repo("harnesses: [claude, agy, codex]\nagents:\n  lead:\n    model: opus\n")
    og = FakeOmnigent()
    og.harnesses = {agent: harness}
    monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            agent,
            "w",
            "do X",
            tmp_path / "r.md",
            role_file("worker.md"),
            0,
            workspace=str(repo),
            permission_mode=omnigent_agent.BYPASS
            if harness == omnigent_agent.AGY_HARNESS
            else None,
        )
    msg = str(exc_info.value)
    assert target_name in msg
    assert "--model" in msg
    assert not og.sessions


@pytest.mark.parametrize("with_role_model", [True, False])
def test_empty_fallback_entry_alone_fails_fast_naming_model(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
    with_role_model: bool,
) -> None:
    """A fallback entry like `{harness: agy-cloud}` with no model is skipped and fails fast
    naming --model when no pool or later fallback provides a usable model ID."""
    model_line = "    model: opus\n" if with_role_model else ""
    repo = make_repo(
        "harnesses: [claude, agy]\n"
        "agents:\n"
        "  lead:\n"
        f"{model_line}"
        "    fallback:\n"
        "      - {harness: agy-cloud}\n"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            "agy-cloud",
            "lead-title",
            "do X",
            tmp_path / "r.md",
            None,
            0,
            top_level=True,
            workspace=str(repo),
        )
    msg = str(exc_info.value)
    assert "agy-cloud" in msg
    assert "--model" in msg
    assert not og.sessions


@pytest.mark.parametrize("with_role_model", [True, False])
def test_empty_fallback_entry_before_pool_falls_through_to_pool(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
    with_role_model: bool,
) -> None:
    """A fallback entry without a model does not short-circuit pool lookup: start() skips it
    and selects the configured cloud pool's compatible model."""
    model_line = "    model: opus\n" if with_role_model else ""
    repo = make_repo(
        "harnesses: [claude, agy]\n"
        "agents:\n"
        "  lead:\n"
        f"{model_line}"
        "    fallback:\n"
        "      - {harness: agy-cloud}\n"
        "cloud:\n"
        "  pools:\n"
        "    agy-cloud:\n"
        "      soft_cap: 5\n"
        "      model: gemini-4-neon-medium\n"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    monkeypatch.setattr(og, "models", _http_501)

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "lead-title",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        top_level=True,
        workspace=str(repo),
    )
    assert og.overrides[sid] == "gemini-4-neon-medium"


@pytest.mark.parametrize(
    ("agent", "harness", "expected_model"),
    [
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "gemini-4-neon-medium"),
        ("antigravity-native-ui", omnigent_agent.AGY_HARNESS, "gemini-helium-medium"),
        ("codex", "codex-native", "gpt-6.3-astra"),
    ],
)
def test_role_default_opus_falls_back_to_harness_fallback_entry(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
    agent: str,
    harness: str,
    expected_model: str,
) -> None:
    """When loop.yml sets lead.model: opus with harness-specific fallback entries, starting
    agy-cloud, agy, or codex without --model uses that harness's own fallback model, never opus."""
    repo = make_repo(
        "harnesses: [claude, agy, codex]\n"
        "agents:\n"
        "  lead:\n"
        "    model: opus\n"
        "    effort: high\n"
        "    fallback:\n"
        "      - {harness: agy-cloud, model: gemini-4-neon-medium}\n"
        "      - {harness: agy, model: gemini-helium-medium}\n"
        "      - {harness: codex, model: gpt-6.3-astra, effort: high}\n"
    )
    og = FakeOmnigent()
    og.harnesses = {agent: harness}
    og.listed = [expected_model]
    monkeypatch.setattr(
        og,
        "models",
        _http_501 if agent == "agy-cloud" else (lambda *_a, **_k: [expected_model]),
    )

    sid, _ = omnigent_agent.start(
        og,
        agent,
        "lead-title",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        top_level=True,
        workspace=str(repo),
    )
    assert og.overrides[sid] == expected_model
    assert og.overrides[sid] != "opus"
    if agent in ("agy-cloud", "antigravity-native-ui"):
        assert og.efforts[sid] is None
    else:
        assert og.efforts[sid] == "high"


def test_role_default_opus_falls_back_to_cloud_pool_default(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When loop.yml sets lead.model: opus and cloud.pools.agy-cloud configures a Gemini model,
    starting agy-cloud without --model falls back to the pool's compatible default model."""
    repo = make_repo(
        "harnesses: [claude, agy]\n"
        "agents:\n"
        "  lead:\n"
        "    model: opus\n"
        "cloud:\n"
        "  pools:\n"
        "    agy-cloud:\n"
        "      soft_cap: 5\n"
        "      model: gemini-4-neon-medium\n"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    monkeypatch.setattr(og, "models", _http_501)

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "lead-title",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        top_level=True,
        workspace=str(repo),
    )
    assert og.overrides[sid] == "gemini-4-neon-medium"


def test_unset_role_with_configured_pool_reaches_creation(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When no role is set and loop.yml configures only cloud.pools.agy-cloud, the pool's
    model reaches session creation."""
    repo = make_repo(
        "harnesses: [agy]\n"
        "cloud:\n"
        "  pools:\n"
        "    agy-cloud:\n"
        "      soft_cap: 5\n"
        "      model: gemini-4-neon-medium\n"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    monkeypatch.setattr(og, "models", _http_501)

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "unset-role",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        top_level=False,
        workspace=str(repo),
    )
    assert og.overrides[sid] == "gemini-4-neon-medium"


@pytest.mark.parametrize("role_mode", ["unset", "worker", "lead"])
@pytest.mark.parametrize("catalog_mode", ["direct", "host_501"])
def test_matching_pool_with_unlisted_same_family_model_fails_fast_naming_model(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    role_mode: str,
    catalog_mode: str,
) -> None:
    """When no --model and no role model are set and cloud.pools.<harness> configures an unlisted
    same-family model ID (via direct catalog or host catalog after 501), start() refuses pre-launch
    naming --model without creating a session."""
    repo = make_repo(
        "harnesses: [agy]\n"
        "cloud:\n"
        "  pools:\n"
        "    agy-cloud:\n"
        "      soft_cap: 5\n"
        "      model: gemini-other\n"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    if catalog_mode == "direct":
        monkeypatch.setattr(og, "models", lambda *_a, **_k: ["gemini-good"])
    else:
        og.host_rows = [
            {
                "host_id": og.host_id,
                "name": "host",
                "status": "online",
                "harness_models": {omnigent_agent.AGY_CLOUD_HARNESS: ["gemini-good"]},
            }
        ]
        monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            "agy-cloud",
            f"pool-unlisted-{role_mode}-{catalog_mode}",
            "do X",
            tmp_path / "r.md",
            role_file("worker.md") if role_mode == "worker" else None,
            0,
            top_level=role_mode == "lead",
            workspace=str(repo),
        )
    msg = str(exc_info.value)
    assert "--model" in msg
    assert "cloud.pools" in msg
    assert not og.sessions


@pytest.mark.parametrize("role_mode", ["unset", "worker", "lead"])
@pytest.mark.parametrize(
    ("case_kind", "pool_model_value"),
    [
        ("yaml", None),
        ("pool_obj", ""),
        ("pool_obj", "   "),
        ("yaml", "opus"),
    ],
    ids=["missing", "empty", "whitespace", "wrong-family"],
)
def test_matching_pool_with_missing_empty_or_wrong_family_model_fails_fast_naming_model(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    role_mode: str,
    case_kind: str,
    pool_model_value: str | None,
) -> None:
    """When no --model and no role model are set and cloud.pools.<harness> has a missing, empty,
    or wrong-family model ID, start() refuses pre-launch naming --model without creating a session."""
    model_line = (
        f"      model: {pool_model_value}\n" if case_kind == "yaml" and pool_model_value else ""
    )
    repo = make_repo(
        f"harnesses: [agy]\ncloud:\n  pools:\n    agy-cloud:\n      soft_cap: 5\n{model_line}"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    monkeypatch.setattr(og, "models", _http_501)
    if case_kind == "pool_obj":
        monkeypatch.setattr(
            omnigent_agent,
            "configured_cloud_pools",
            lambda _cfg: [
                omnigent_agent.CloudPool(
                    name="agy-cloud",
                    agent="agy-cloud",
                    harness_id=omnigent_agent.AGY_CLOUD_HARNESS,
                    soft_cap=5,
                    model=pool_model_value,
                    effort=None,
                    source="loop.yml cloud.pools.agy-cloud",
                )
            ],
        )

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            "agy-cloud",
            f"pool-bad-{role_mode}",
            "do X",
            tmp_path / "r.md",
            role_file("worker.md") if role_mode == "worker" else None,
            0,
            top_level=role_mode == "lead",
            workspace=str(repo),
        )
    msg = str(exc_info.value)
    assert "--model" in msg
    assert "cloud.pools" in msg
    assert not og.sessions


def test_same_family_role_default_unavailable_on_host_uses_valid_fallback(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When a lead's same-family role default (gemini-other) is not in the target host catalog,
    start() falls back to an available agy-cloud fallback (gemini-good) instead of aborting."""
    repo = make_repo(
        "harnesses: [agy]\n"
        "agents:\n"
        "  lead:\n"
        "    model: gemini-other\n"
        "    fallback:\n"
        "      - {harness: agy-cloud, model: gemini-good}\n"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    og.host_rows = [
        {
            "host_id": og.host_id,
            "name": "host",
            "status": "online",
            "harness_models": {omnigent_agent.AGY_CLOUD_HARNESS: ["gemini-good"]},
        }
    ]
    monkeypatch.setattr(og, "models", _http_501)

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "lead-title",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        top_level=True,
        workspace=str(repo),
    )
    assert og.overrides[sid] == "gemini-good"


@pytest.mark.parametrize(
    "fallback_block",
    [
        "",
        "    fallback:\n      - {harness: agy-cloud, model: gemini-also-missing}\n",
    ],
)
def test_same_family_role_default_unavailable_without_working_fallback_fails_fast(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
    fallback_block: str,
) -> None:
    """When a same-family role default and any fallbacks are absent from the target host
    catalog, start() fails fast pre-launch naming --model."""
    repo = make_repo(
        f"harnesses: [agy]\nagents:\n  lead:\n    model: gemini-other\n{fallback_block}"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    og.host_rows = [
        {
            "host_id": og.host_id,
            "name": "host",
            "status": "online",
            "harness_models": {omnigent_agent.AGY_CLOUD_HARNESS: ["gemini-good"]},
        }
    ]
    monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            "agy-cloud",
            "lead-title",
            "do X",
            tmp_path / "r.md",
            None,
            0,
            top_level=True,
            workspace=str(repo),
        )
    msg = str(exc_info.value)
    assert "lists no such model" in msg
    assert "--model" in msg
    assert not og.sessions


def test_unavailable_role_default_and_unlisted_same_family_pool_fails_fast_naming_model(
    tmp_path: Path,
    make_repo: Callable[[str], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When both a same-family role default and a matching cloud.pools.<harness> model are absent
    from the target host catalog, start() fails fast pre-launch and explicitly names --model."""
    repo = make_repo(
        "harnesses: [agy]\n"
        "agents:\n"
        "  lead:\n"
        "    model: gemini-other\n"
        "cloud:\n"
        "  pools:\n"
        "    agy-cloud:\n"
        "      soft_cap: 5\n"
        "      model: gemini-pool-missing\n"
    )
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    og.host_rows = [
        {
            "host_id": og.host_id,
            "name": "host",
            "status": "online",
            "harness_models": {omnigent_agent.AGY_CLOUD_HARNESS: ["gemini-good"]},
        }
    ]
    monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            "agy-cloud",
            "lead-title",
            "do X",
            tmp_path / "r.md",
            None,
            0,
            top_level=True,
            workspace=str(repo),
        )
    msg = str(exc_info.value)
    assert "lists no such model" in msg
    assert "--model" in msg
    assert not og.sessions


@pytest.mark.parametrize(
    ("agent", "harness", "bad_model", "target_name"),
    [
        # Claude models refused on agy-cloud / agy / codex
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "opus", "agy-cloud"),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "sonnet", "agy-cloud"),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "haiku", "agy-cloud"),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "fable", "agy-cloud"),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "claude-opus-5-5", "agy-cloud"),
        ("antigravity-native-ui", omnigent_agent.AGY_HARNESS, "opus", "agy"),
        ("antigravity-native-ui", omnigent_agent.AGY_HARNESS, "fable", "agy"),
        ("codex", "codex-native", "opus", "codex"),
        ("codex", "codex-native", "fable", "codex"),
        ("codex", "codex-native", "claude-sonnet-4-6", "codex"),
        # Gemini / Antigravity models refused on claude / claude-cloud / codex
        ("claude", "claude-native", "gemini-4-neon-medium", "claude"),
        ("claude-cloud", omnigent_agent.CLOUD_HARNESS, "gemini-helium-medium", "claude-cloud"),
        ("claude", "claude-native", "helium-medium", "claude"),
        ("claude", "claude-native", "neon-high", "claude"),
        ("claude", "claude-native", "carbon", "claude"),
        ("claude", "claude-native", "hydrogen", "claude"),
        ("claude", "claude-native", "argon", "claude"),
        ("codex", "codex-native", "gemini-4-neon-medium", "codex"),
        # OpenAI / Codex models refused on claude / claude-cloud / agy / agy-cloud
        ("claude", "claude-native", "gpt-6.3-astra", "claude"),
        ("claude-cloud", omnigent_agent.CLOUD_HARNESS, "o3-mini", "claude-cloud"),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "gpt-6.3-astra", "agy-cloud"),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "codex-mini", "agy-cloud"),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "o1-pro", "agy-cloud"),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "o4-mini", "agy-cloud"),
        ("antigravity-native-ui", omnigent_agent.AGY_HARNESS, "gpt-6.3-astra", "agy"),
    ],
)
def test_explicit_incompatible_model_fails_fast_even_without_host_model_list(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    agent: str,
    harness: str,
    bad_model: str,
    target_name: str,
) -> None:
    """Explicit --model from another vendor family is refused pre-launch even when the host has
    no model list (HTTP 501), naming both the model and target harness."""
    og = FakeOmnigent()
    og.harnesses = {agent: harness}
    models_called = False

    def fail_if_called(*_a: object, **_k: object) -> list[str]:
        nonlocal models_called
        models_called = True
        return _http_501()

    monkeypatch.setattr(og, "models", fail_if_called)

    with pytest.raises(omnigent_agent.Fail) as exc_info:
        omnigent_agent.start(
            og,
            agent,
            "t",
            "do X",
            tmp_path / "r.md",
            None,
            0,
            model=bad_model,
        )
    msg = str(exc_info.value)
    assert bad_model in msg
    assert target_name in msg
    assert not og.sessions
    assert not models_called


@pytest.mark.parametrize(
    ("agent", "harness", "good_model", "no_model_list"),
    [
        ("claude", "claude-native", "opus", False),
        ("claude-cloud", omnigent_agent.CLOUD_HARNESS, "opus", True),
        ("antigravity-native-ui", omnigent_agent.AGY_HARNESS, "gemini-4-neon-medium", False),
        ("agy-cloud", omnigent_agent.AGY_CLOUD_HARNESS, "gemini-4-neon-medium", True),
        ("codex", "codex-native", "gpt-6.3-astra", False),
    ],
)
def test_valid_same_family_models_succeed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    agent: str,
    harness: str,
    good_model: str,
    no_model_list: bool,
) -> None:
    """Valid same-family models continue to launch normally on native and cloud harnesses."""
    og = FakeOmnigent()
    og.harnesses = {agent: harness}
    og.listed = [good_model]
    if no_model_list:
        monkeypatch.setattr(og, "models", _http_501)

    sid, _ = omnigent_agent.start(
        og,
        agent,
        "t",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        model=good_model,
    )
    assert og.overrides[sid] == good_model


def test_agy_cloud_validates_against_host_info_available_models_on_501(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When /model-options returns 501 for agy-cloud but host info exposes available models for
    acp:agy-cloud, start() validates against that list and refuses unlisted models pre-launch."""
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    og.host_rows = [
        {
            "host_id": og.host_id,
            "name": "host",
            "status": "online",
            "harness_models": {
                omnigent_agent.AGY_CLOUD_HARNESS: [
                    "gemini-4-neon-medium",
                    "gemini-helium-medium",
                ]
            },
        }
    ]
    monkeypatch.setattr(og, "models", _http_501)

    # Listed Gemini model succeeds
    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "t",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        model="gemini-4-neon-medium",
    )
    assert og.overrides[sid] == "gemini-4-neon-medium"

    # Unlisted Gemini model is refused pre-launch against the host info list
    with pytest.raises(omnigent_agent.Fail, match="lists no such model"):
        omnigent_agent.start(
            og,
            "agy-cloud",
            "t2",
            "do X",
            tmp_path / "r2.md",
            None,
            0,
            model="gemini-nonexistent",
        )
    assert len(og.sessions) == 1


def test_host_catalog_takes_precedence_over_agent_record_on_501(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On HTTP 501, the selected host's harness catalog takes precedence over the generic agent
    record: gemini-other (agent-only) is refused when the selected host lists only gemini-good."""
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    og.host_rows = [
        {
            "host_id": og.host_id,
            "name": "host",
            "status": "online",
            "harness_models": {omnigent_agent.AGY_CLOUD_HARNESS: ["gemini-good"]},
        }
    ]
    monkeypatch.setattr(
        og, "record", lambda _name: {"available_models": ["gemini-other"]}, raising=False
    )
    monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail, match="lists no such model"):
        omnigent_agent.start(
            og,
            "agy-cloud",
            "t-bad",
            "do X",
            tmp_path / "r1.md",
            None,
            0,
            model="gemini-other",
        )
    assert not og.sessions

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "t-good",
        "do X",
        tmp_path / "r2.md",
        None,
        0,
        model="gemini-good",
    )
    assert og.overrides[sid] == "gemini-good"


def test_agy_cloud_validates_against_host_available_models_key_on_501(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When /model-options returns 501 and host info supplies models only under
    `available_models`, listed IDs succeed and unlisted IDs are refused."""
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    og.host_rows = [
        {
            "host_id": og.host_id,
            "name": "host",
            "status": "online",
            "available_models": {omnigent_agent.AGY_CLOUD_HARNESS: ["gemini-4-neon-medium"]},
        }
    ]
    monkeypatch.setattr(og, "models", _http_501)

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "t",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        model="gemini-4-neon-medium",
    )
    assert og.overrides[sid] == "gemini-4-neon-medium"

    with pytest.raises(omnigent_agent.Fail, match="lists no such model"):
        omnigent_agent.start(
            og,
            "agy-cloud",
            "t2",
            "do X",
            tmp_path / "r2.md",
            None,
            0,
            model="gemini-nonexistent",
        )
    assert len(og.sessions) == 1


def test_real_omnigent_models_uses_available_models_when_models_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise real Omnigent.models() when /model-options returns an empty `models` list and a
    valid model ID appears only under `available_models`, asserting that ID reaches create()."""
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    orig_call = og.call
    model_options_calls: list[str] = []

    def _fake_call(method: str, path: str, body: object = None) -> dict:
        if method == "GET" and path.endswith("/model-options"):
            model_options_calls.append(path)
            return {"models": [], "available_models": ["gemini-4-neon-medium"]}
        return orig_call(method, path, body)

    monkeypatch.setattr(og, "call", _fake_call)
    monkeypatch.setattr(
        og,
        "model_options",
        omnigent_agent.Omnigent.model_options.__get__(og, FakeOmnigent),
        raising=False,
    )
    monkeypatch.setattr(og, "models", omnigent_agent.Omnigent.models.__get__(og, FakeOmnigent))

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "t",
        "do X",
        tmp_path / "r.md",
        None,
        0,
        model="gemini-4-neon-medium",
    )
    assert model_options_calls
    assert og.overrides[sid] == "gemini-4-neon-medium"

    with pytest.raises(omnigent_agent.Fail, match="lists no such model"):
        omnigent_agent.start(
            og,
            "agy-cloud",
            "t2",
            "do X",
            tmp_path / "r2.md",
            None,
            0,
            model="gemini-nonexistent",
        )
    assert len(og.sessions) == 1


def test_501_with_agent_only_catalog_refuses_excluded_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When /model-options returns 501 and the selected host exposes no catalog, start() falls
    back to the server agent record and refuses models excluded from it."""
    og = FakeOmnigent()
    og.harnesses = {"agy-cloud": omnigent_agent.AGY_CLOUD_HARNESS}
    og.host_rows = [{"host_id": og.host_id, "name": "host", "status": "online"}]
    monkeypatch.setattr(
        og,
        "record",
        lambda _name: {"available_models": ["gemini-4-neon-medium"]},
        raising=False,
    )
    monkeypatch.setattr(og, "models", _http_501)

    with pytest.raises(omnigent_agent.Fail, match="lists no such model"):
        omnigent_agent.start(
            og,
            "agy-cloud",
            "t-bad",
            "do X",
            tmp_path / "r1.md",
            None,
            0,
            model="gemini-excluded",
        )
    assert not og.sessions

    sid, _ = omnigent_agent.start(
        og,
        "agy-cloud",
        "t-ok",
        "do X",
        tmp_path / "r2.md",
        None,
        0,
        model="gemini-4-neon-medium",
    )
    assert og.overrides[sid] == "gemini-4-neon-medium"
