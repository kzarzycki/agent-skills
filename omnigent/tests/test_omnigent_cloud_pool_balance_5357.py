"""Vendor-generic multi-cloud pool load-balancing (#5357)."""

from __future__ import annotations

import inspect
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent

WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)

LC = omnigent_agent.LOOP_CONFIG
CloudPool = omnigent_agent.CloudPool
GEMINI = "gemini-helium-medium"


@pytest.fixture(scope="session")
def git_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    repo = tmp_path_factory.mktemp("repo-5357")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    return repo


def make_og(
    harnesses: dict[str, str] | None = None,
    host_harnesses: dict[str, bool] | None = None,
    live_sessions: list[dict] | None = None,
) -> FakeOmnigent:
    og = FakeOmnigent()
    og.harnesses = harnesses or {
        "claude-cloud": "acp:claude-cloud",
        "agy-cloud": "acp:agy-cloud",
        "acme-cloud": "acp:acme-cloud",
        "codex-cloud": "acp:codex-cloud",
    }
    ready = (
        host_harnesses if host_harnesses is not None else dict.fromkeys(og.harnesses.values(), True)
    )
    og.host_rows = [{"host_id": "h", "status": "online", "configured_harnesses": ready}]
    if live_sessions is not None:
        og.others = list(live_sessions)
    return og


def running_sessions(
    harness: str, count: int, *, status: str = "running", archived: bool = False
) -> list[dict]:
    return [
        {"id": f"s-{harness}-{i}", "harness": harness, "status": status, "archived": archived}
        for i in range(count)
    ]


# ── Config schema & layer merging ───────────────────────────────────────────────────────────────────────────────────


def test_cloud_pools_schema_accepts_multi_vendor_and_pluggable_third_vendor() -> None:
    data = {
        "cloud": {
            "pools": {
                "claude-cloud": {"soft_cap": 20, "priority": 1, "weight": 1.0, "family": "claude"},
                "agy-cloud": {
                    "soft_cap": 15,
                    "priority": 2,
                    "weight": 1.5,
                    "family": "gemini",
                    "model": GEMINI,
                },
                "codex-cloud": {
                    "soft_cap": 10,
                    "priority": 3,
                    "enabled": False,
                    "family": "codex",
                    "login": "codex",
                },
                "acme-cloud": {
                    "soft_cap": 25,
                    "priority": 4,
                    "weight": 2.0,
                    "agent": "acme-cloud-agent",
                    "harness_id": "acp:acme-cloud",
                    "family": "acme",
                    "roles": ["lead", "worker", "verifier"],
                    "model": "acme-pro-1",
                    "effort": "high",
                },
            }
        }
    }
    checked = LC.validate(data, ".agents/loop.yml", "repo")
    assert set(checked["cloud"]["pools"]) == {
        "claude-cloud",
        "agy-cloud",
        "codex-cloud",
        "acme-cloud",
    }


@pytest.mark.parametrize(
    ("bad_pools", "match"),
    [
        ({"claude-cloud": {"soft_cap": 0}}, "soft_cap"),
        ({"claude-cloud": {"soft_cap": True}}, "soft_cap"),
        ({"claude-cloud": {"priority": -1}}, "priority"),
        ({"claude-cloud": {"weight": 0}}, "weight"),
        ({"claude-cloud": {"enabled": "yes"}}, "enabled"),
        ({"claude-cloud": {"roles": ["unknown-role"]}}, "roles"),
        ({"BadName": {"soft_cap": 5}}, "BadName"),
    ],
)
def test_cloud_pools_schema_rejects_invalid_values(bad_pools: dict, match: str) -> None:
    with pytest.raises(LC.ConfigError, match=match):
        LC.validate({"cloud": {"pools": bad_pools}}, ".agents/loop.yml", "repo")


def test_cloud_pools_merge_per_pool_and_field_across_layers(tmp_path: Path) -> None:
    home = tmp_path / "home"
    repo = tmp_path / "repo"
    (home / ".agents").mkdir(parents=True)
    (repo / ".agents").mkdir(parents=True)
    (home / ".agents" / "loop.yml").write_text(
        "cloud:\n"
        "  pools:\n"
        "    claude-cloud: {soft_cap: 25, priority: 1, family: claude}\n"
        "    agy-cloud: {soft_cap: 20, priority: 2, family: gemini}\n"
        "    codex-cloud: {soft_cap: 10, priority: 3, enabled: false, family: codex}\n"
    )
    (repo / ".agents" / "loop.local.yml").write_text(
        "cloud:\n"
        "  pools:\n"
        "    claude-cloud: {soft_cap: 8}\n"
        "    acme-cloud: {soft_cap: 12, priority: 5, family: acme}\n"
    )
    cfg = LC.load_config(repo, home=home)
    pools = LC.cloud_pools(cfg)
    assert pools["claude-cloud"]["soft_cap"] == 8
    assert pools["claude-cloud"]["priority"] == 1
    assert pools["claude-cloud"]["family"] == "claude"
    assert pools["agy-cloud"]["soft_cap"] == 20
    assert pools["codex-cloud"]["enabled"] is False
    assert pools["acme-cloud"]["harness_id"] == "acp:acme-cloud"
    assert "acp:acme-cloud" in LC.cloud_pool_harness_ids(cfg)


def test_codex_cloud_stays_off_by_default_and_gated_by_harnesses(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True)
    (home / ".agents" / "loop.yml").write_text(
        "harnesses: [claude, agy]\n"
        "cloud:\n"
        "  pools:\n"
        "    codex-cloud: {soft_cap: 10, enabled: true, family: codex}\n"
    )
    cfg = LC.load_config(None, home=home)
    assert "not allowed" in LC.harness_refusal(cfg, "acp:codex-cloud")


def test_verifier_cross_family_mode_precedence(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True)
    (home / ".agents" / "loop.yml").write_text(
        "agents:\n  verifier:\n    cross_family: preferred\n"
    )
    cfg = LC.load_config(None, home=home)
    assert LC.verifier_cross_family_mode(cfg, None) == "preferred"
    assert (
        LC.verifier_cross_family_mode(cfg, {"verifier": {"cross_family": "required"}}) == "required"
    )
    (home / ".agents" / "loop.yml").write_text("agents:\n  verifier:\n    cross_family: off\n")
    cfg_off = LC.load_config(None, home=home)
    assert LC.verifier_cross_family_mode(cfg_off, None) == "off"
    assert (
        LC.verifier_cross_family_mode(cfg_off, {"verifier": {"cross_family": "required"}})
        == "required"
    )


# ── Active session counting ─────────────────────────────────────────────────────────────────────────────────────────


def test_active_cloud_counts_queries_running_non_archived_sessions_generically() -> None:
    pools = [
        CloudPool("claude-cloud", "claude-cloud", "acp:claude-cloud", soft_cap=20),
        CloudPool("agy-cloud", "agy-cloud", "acp:agy-cloud", soft_cap=20),
        CloudPool("acme-cloud", "acme-agent", "acp:acme-cloud", soft_cap=20),
    ]
    live = (
        running_sessions("acp:claude-cloud", 3, status="running")
        + running_sessions("acp:claude-cloud", 2, status="queued")
        + running_sessions("acp:claude-cloud", 4, status="idle")
        + running_sessions("acp:claude-cloud", 1, status="running", archived=True)
        + [{"id": "s-agy-1", "agent_name": "agy-cloud", "status": "launching", "archived": False}]
        + [{"id": "s-acme-1", "harness": "acp:acme-cloud", "status": "starting", "archived": False}]
        + [{"id": "s-acme-2", "agent_name": "acme-agent", "status": "running", "archived": False}]
    )
    og = make_og(live_sessions=live)
    counts = omnigent_agent.active_cloud_counts(og, pools)
    assert counts == {"claude-cloud": 5, "agy-cloud": 1, "acme-cloud": 2}


def test_active_cloud_counts_handles_pagination_and_server_failure(
    capsys: pytest.CaptureFixture[str],
) -> None:
    pools = [CloudPool("acme-cloud", "acme-cloud", "acp:acme-cloud", soft_cap=5)]

    class PagedOg(FakeOmnigent):
        def call(self, method: str, path: str, body: object = None) -> dict:
            if "after=p1" in path:
                return {"data": [{"id": "p2", "harness": "acp:acme-cloud", "status": "running"}]}
            return {
                "data": [{"id": "p1", "harness": "acp:acme-cloud", "status": "running"}],
                "has_more": True,
                "last_id": "p1",
            }

    assert omnigent_agent.active_cloud_counts(PagedOg(), pools) == {"acme-cloud": 2}

    class FailingOg(FakeOmnigent):
        def call(self, method: str, path: str, body: object = None) -> dict:
            raise omnigent_agent.Fail("server down")

    assert omnigent_agent.active_cloud_counts(FailingOg(), pools) == {"acme-cloud": 0}
    assert "assuming 0 active" in capsys.readouterr().err


# ── Pure pool selection, soft-cap spillover, weighting & cross-family preservation ──────────────────────────────────


def test_select_cloud_pool_picks_least_loaded_under_soft_cap_and_breaks_ties_by_priority() -> None:
    pools = [
        CloudPool("pool-a", "pool-a", "acp:pool-a", soft_cap=20, priority=1, family="fam-a"),
        CloudPool("pool-b", "pool-b", "acp:pool-b", soft_cap=20, priority=2, family="fam-b"),
        CloudPool("pool-c", "pool-c", "acp:pool-c", soft_cap=20, priority=3, family="fam-c"),
    ]
    # Equal load (0 each) -> lowest priority wins
    assert (
        omnigent_agent.CHOICE.select_cloud_pool(
            pools, {"pool-a": 0, "pool-b": 0, "pool-c": 0}
        ).pool.name
        == "pool-a"
    )
    # Least-loaded wins
    assert (
        omnigent_agent.CHOICE.select_cloud_pool(
            pools, {"pool-a": 6, "pool-b": 2, "pool-c": 4}
        ).pool.name
        == "pool-b"
    )
    # Weighting: pool-c has 2x weight, so 4/(20*2)=0.10 < 3/(20*1)=0.15
    weighted = [
        CloudPool("pool-a", "pool-a", "acp:pool-a", soft_cap=20, priority=1, weight=1.0),
        CloudPool("pool-c", "pool-c", "acp:pool-c", soft_cap=20, priority=2, weight=2.0),
    ]
    assert (
        omnigent_agent.CHOICE.select_cloud_pool(weighted, {"pool-a": 3, "pool-c": 4}).pool.name
        == "pool-c"
    )


def test_select_cloud_pool_soft_cap_spillover_and_boundary_mutation_probe() -> None:
    pools = [
        CloudPool("pool-a", "pool-a", "acp:pool-a", soft_cap=10, priority=1, weight=10.0),
        CloudPool("pool-b", "pool-b", "acp:pool-b", soft_cap=10, priority=2, weight=1.0),
    ]
    # Mutation probe: exact boundary active == soft_cap (10 == 10) MUST spill over even though
    # pool-a has much higher weight (load_ratio 10/100=0.10 < pool-b 9/10=0.90) and better priority!
    sel_at_cap = omnigent_agent.CHOICE.select_cloud_pool(
        pools, {"pool-a": 10, "pool-b": 9}, preferred="pool-a", spillover_only=True
    )
    assert sel_at_cap.pool.name == "pool-b"
    assert "spillover from pool-a (10/10)" in sel_at_cap.reason

    # Strictly below soft_cap (9 < 10) with spillover_only=True keeps preferred pool-a
    sel_under_cap = omnigent_agent.CHOICE.select_cloud_pool(
        pools, {"pool-a": 9, "pool-b": 0}, preferred="pool-a", spillover_only=True
    )
    assert sel_under_cap.pool.name == "pool-a"

    # All pools at/above soft_cap degrades gracefully to least-loaded
    sel_saturated = omnigent_agent.CHOICE.select_cloud_pool(pools, {"pool-a": 12, "pool-b": 15})
    assert sel_saturated.pool.name == "pool-a"


def test_select_cloud_pool_preserves_cross_family_preferred_and_required() -> None:
    pools = [
        CloudPool(
            "claude-cloud",
            "claude-cloud",
            "acp:claude-cloud",
            soft_cap=20,
            priority=1,
            family="claude",
        ),
        CloudPool(
            "agy-cloud", "agy-cloud", "acp:agy-cloud", soft_cap=20, priority=2, family="gemini"
        ),
        CloudPool(
            "acme-cloud", "acme-cloud", "acp:acme-cloud", soft_cap=20, priority=3, family="acme"
        ),
    ]
    # Preferred: even when same-family claude-cloud has 0 active, picks least-loaded cross-family pool (acme-cloud)
    sel = omnigent_agent.CHOICE.select_cloud_pool(
        pools,
        {"claude-cloud": 0, "agy-cloud": 8, "acme-cloud": 3},
        author="claude-cloud",
        cross_family="preferred",
    )
    assert sel.pool.name == "acme-cloud"

    # Preferred falls back to same-family only when no cross-family pool is eligible
    only_same = [pools[0]]
    sel_fb = omnigent_agent.CHOICE.select_cloud_pool(
        only_same, {"claude-cloud": 0}, author="claude-cloud", cross_family="preferred"
    )
    assert sel_fb.pool.name == "claude-cloud"

    # Required: refuses when only same-family pool is eligible (never silently spills over to same-family)
    with pytest.raises(omnigent_agent.Fail, match="same family as author"):
        omnigent_agent.CHOICE.select_cloud_pool(
            only_same, {"claude-cloud": 0}, author="claude-cloud", cross_family="required"
        )

    # Required: explicit override onto same-family pool is refused
    with pytest.raises(omnigent_agent.Fail, match="cross_family: required"):
        omnigent_agent.CHOICE.select_cloud_pool(
            pools, {}, explicit="claude-cloud", author="claude-cloud", cross_family="required"
        )


def test_select_cloud_pool_respects_disabled_and_role_filters() -> None:
    pools = [
        CloudPool(
            "codex-cloud", "codex-cloud", "acp:codex-cloud", soft_cap=20, priority=0, enabled=False
        ),
        CloudPool(
            "worker-only",
            "worker-only",
            "acp:worker-only",
            soft_cap=20,
            priority=1,
            roles=("worker",),
        ),
        CloudPool("general-cloud", "general-cloud", "acp:general-cloud", soft_cap=20, priority=2),
    ]
    sel_verifier = omnigent_agent.CHOICE.select_cloud_pool(pools, {}, role="verifier")
    assert sel_verifier.pool.name == "general-cloud"
    assert sel_verifier.skipped["codex-cloud"] == "disabled"
    assert "role verifier" in sel_verifier.skipped["worker-only"]

    sel_worker = omnigent_agent.CHOICE.select_cloud_pool(pools, {}, role="worker")
    assert sel_worker.pool.name == "worker-only"


def test_select_verifier_harness_balances_cloud_pools_and_enforces_required_cross_family() -> None:
    pools = [
        CloudPool(
            "claude-cloud",
            "claude-cloud",
            "acp:claude-cloud",
            soft_cap=10,
            priority=1,
            family="claude",
        ),
        CloudPool(
            "agy-cloud",
            "agy-cloud",
            "acp:agy-cloud",
            soft_cap=10,
            priority=2,
            family="gemini",
            model=GEMINI,
        ),
        CloudPool(
            "acme-cloud",
            "acme-cloud",
            "acp:acme-cloud",
            soft_cap=10,
            priority=3,
            family="acme",
            model="acme-1",
        ),
    ]
    candidates = [
        {"harness": "claude-cloud", "model": "sonnet", "effort": None, "source": "repo"},
        {"harness": "agy-cloud", "model": GEMINI, "effort": None, "source": "repo fallback"},
    ]
    # Author is claude, agy-cloud is at soft-cap (10/10), acme-cloud is appended as spillover (1/10)
    chosen, _ = omnigent_agent.CHOICE.select_harness(
        candidates,
        author="claude-cloud",
        cross_family="required",
        cloud_pools=pools,
        pool_counts={"claude-cloud": 0, "agy-cloud": 10, "acme-cloud": 1},
    )
    assert chosen["harness"] == "acme-cloud"

    # Under required, if all cross-family pools can't run, raises Fail rather than picking claude-cloud (0/10)
    with pytest.raises(omnigent_agent.Fail, match="no verifier harness is available"):
        omnigent_agent.CHOICE.select_harness(
            candidates,
            author="claude-cloud",
            cross_family="required",
            cloud_pools=pools[:2],
            pool_counts={"claude-cloud": 0, "agy-cloud": 0},
            can_run=lambda h: "down" if h == "agy-cloud" else "",
        )


def test_balancer_functions_contain_zero_hardcoded_vendor_names() -> None:
    """Architecture invariant: balancer core must remain 100% vendor-generic."""
    for fn in (
        omnigent_agent.CHOICE.select_cloud_pool,
        omnigent_agent.active_cloud_counts,
        omnigent_agent.cloud_pool_gap,
    ):
        src = inspect.getsource(fn).lower()
        for vendor in ("claude", "agy", "codex", "gemini", "antigravity"):
            assert vendor not in src, f"{fn.__name__} must not hardcode vendor name {vendor!r}"


# ── End-to-end CLI integration tests (lead, worker, verifier, override, spillover, 3rd vendor) ───────────────────────


def _run_cli(
    tmp_path: Path,
    git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    og: FakeOmnigent,
    loop_yml: str,
    argv: list[str],
    *,
    local_yml: str = (
        "harnesses: [claude, agy]\ncloud:\n  pools:\n    acme-cloud: {enabled: true}\n"
    ),
    gatekeeper_yml: str = "",
) -> list[tuple[str, str | None]]:
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))
    monkeypatch.setattr(omnigent_agent, "refuse_unpinned", lambda *_a, **_k: None)
    monkeypatch.setattr(omnigent_agent, "cloud_target", lambda *_a, **_k: {})
    started: list[tuple[str, str | None]] = []

    def record(_og: object, agent: str, *_a: object, **kw: object) -> str:
        started.append((agent, kw.get("model")))  # type: ignore[arg-type]
        raise omnigent_agent.Fail("stop here")

    monkeypatch.setattr(omnigent_agent, "start", record)
    monkeypatch.chdir(tmp_path)
    shutil.copytree(git_repo / ".git", tmp_path / ".git")
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "loop.yml").write_text(loop_yml)
    (tmp_path / ".agents" / "loop.local.yml").write_text(local_yml)
    if gatekeeper_yml:
        (tmp_path / ".gatekeeper.yml").write_text(gatekeeper_yml)
        subprocess.run(["git", "add", ".gatekeeper.yml"], check=True)
        subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "gk"],
            check=True,
        )
    (tmp_path / "b.md").write_text("work\n- Budget: 40 tool calls\n")
    omnigent_agent.main(argv)
    return started


POOLS_YML = (
    "agents:\n"
    "  lead: {harness: claude-cloud}\n"
    "  worker: {harness: claude-cloud}\n"
    "  verifier:\n"
    "    harness: claude-cloud\n"
    "    model: sonnet\n"
    "    cross_family: preferred\n"
    "    fallback:\n"
    f"      - {{harness: agy-cloud, model: {GEMINI}}}\n"
    "cloud:\n"
    "  pools:\n"
    "    claude-cloud: {soft_cap: 5, priority: 1, family: claude}\n"
    f"    agy-cloud: {{soft_cap: 5, priority: 2, family: gemini, model: {GEMINI}}}\n"
    "    acme-cloud: {soft_cap: 5, priority: 3, family: acme, model: acme-pro-1}\n"
    "    codex-cloud: {soft_cap: 5, priority: 0, enabled: false, family: codex, login: codex}\n"
)


def test_e2e_auto_balances_lead_and_worker_to_least_loaded_pool_including_third_vendor(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    live = running_sessions("acp:claude-cloud", 5) + running_sessions("acp:agy-cloud", 4)
    og = make_og(live_sessions=live)
    # acme-cloud has 0 active -> selected for worker
    started = _run_cli(
        tmp_path,
        git_repo,
        monkeypatch,
        og,
        POOLS_YML,
        ["start", "auto", "t", "b.md", str(tmp_path / "r.md"), "--role", role_file("worker.md")],
    )
    assert started == [("acme-cloud", "acme-pro-1")]


def test_e2e_positional_agent_keeps_pool_under_cap_and_spills_over_at_cap(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    # Under soft-cap (4 < 5): keeps positional claude-cloud even though agy-cloud has 0
    og_under = make_og(live_sessions=running_sessions("acp:claude-cloud", 4))
    w1 = tmp_path / "w1"
    w1.mkdir()
    assert _run_cli(
        w1,
        git_repo,
        monkeypatch,
        og_under,
        POOLS_YML,
        ["start", "claude-cloud", "t", "b.md", str(w1 / "r.md"), "--role", role_file("worker.md")],
    ) == [("claude-cloud", None)]

    # At soft-cap (5 >= 5): spills over to least-loaded eligible pool (agy-cloud, priority 2 < acme-cloud priority 3)
    og_full = make_og(live_sessions=running_sessions("acp:claude-cloud", 5))
    w2 = tmp_path / "w2"
    w2.mkdir()
    assert _run_cli(
        w2,
        git_repo,
        monkeypatch,
        og_full,
        POOLS_YML,
        ["start", "claude-cloud", "t", "b.md", str(w2 / "r.md"), "--role", role_file("worker.md")],
    ) == [("agy-cloud", GEMINI)]


def test_e2e_explicit_harness_flag_overrides_soft_cap_and_supports_third_vendor(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    # Even with claude-cloud at 9/5, explicit --harness claude-cloud does NOT spill over
    og = make_og(live_sessions=running_sessions("acp:claude-cloud", 9))
    w1 = tmp_path / "w1"
    w1.mkdir()
    assert _run_cli(
        w1,
        git_repo,
        monkeypatch,
        og,
        POOLS_YML,
        [
            "start",
            "auto",
            "t",
            "b.md",
            str(w1 / "r.md"),
            "--harness",
            "claude-cloud",
            "--role",
            role_file("worker.md"),
        ],
    ) == [("claude-cloud", None)]

    # Explicit --harness acme-cloud (pluggable 3rd vendor) is accepted and launches acme-cloud
    w2 = tmp_path / "w2"
    w2.mkdir()
    assert _run_cli(
        w2,
        git_repo,
        monkeypatch,
        og,
        POOLS_YML,
        [
            "start",
            "auto",
            "t",
            "b.md",
            str(w2 / "r.md"),
            "--harness",
            "acme-cloud",
            "--role",
            role_file("worker.md"),
        ],
    ) == [("acme-cloud", "acme-pro-1")]


def test_e2e_verifier_balances_cross_family_pools_and_spills_to_third_vendor(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    # Author is claude; claude-cloud has 0 active, agy-cloud is at cap (5/5), acme-cloud has 1/5
    live = running_sessions("acp:agy-cloud", 5) + running_sessions("acp:acme-cloud", 1)
    og = make_og(live_sessions=live)
    started = _run_cli(
        tmp_path,
        git_repo,
        monkeypatch,
        og,
        POOLS_YML,
        [
            "start",
            "codex",
            "t",
            "b.md",
            str(tmp_path / "r.md"),
            "--role",
            role_file("verifier.md"),
            "--author",
            "claude",
        ],
    )
    assert started == [("acme-cloud", None)]


def test_e2e_verifier_required_cross_family_refuses_same_family_spillover(
    tmp_path: Path,
    git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    role_file: Callable[[str], str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # .gatekeeper.yml sets verifier.cross_family: required; only claude-cloud is online -> must refuse, not pick claude-cloud
    og = make_og(
        host_harnesses={
            "acp:claude-cloud": True,
            "acp:agy-cloud": False,
            "acp:acme-cloud": False,
            "acp:codex-cloud": False,
        }
    )
    started = _run_cli(
        tmp_path,
        git_repo,
        monkeypatch,
        og,
        POOLS_YML,
        [
            "start",
            "codex",
            "t",
            "b.md",
            str(tmp_path / "r.md"),
            "--role",
            role_file("verifier.md"),
            "--author",
            "claude",
        ],
        gatekeeper_yml="verifier:\n  cross_family: required\n",
    )
    assert started == []
    assert "same family as author" in capsys.readouterr().err


# ── Pass 2 regression tests (F2-F6) and mutation-killing probes (m09-m12) ──


def test_f2_repo_pool_cannot_bypass_local_harnesses_allowlist_or_relabel_builtin(
    tmp_path: Path,
) -> None:
    home, repo = tmp_path / "home", tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    home.mkdir()
    (repo / ".agents" / "loop.yml").write_text(
        "cloud:\n"
        "  pools:\n"
        "    x-cloud: {soft_cap: 1}\n"
        "    y: {harness_id: 'acp:codex-native', login: claude}\n"
    )
    (repo / ".agents" / "loop.local.yml").write_text("harnesses: [claude]\n")
    cfg = LC.load_config(repo, home=home)
    assert LC.harness_refusal(cfg, "acp:x-cloud") != ""
    assert LC.harness_refusal(cfg, "codex-native") != ""

    # Opting into x-cloud in the developer's local file authorizes x-cloud, still refuses codex-native
    (repo / ".agents" / "loop.local.yml").write_text(
        "harnesses: [claude]\ncloud:\n  pools:\n    x-cloud: {enabled: true}\n"
    )
    cfg_opted = LC.load_config(repo, home=home)
    assert LC.harness_refusal(cfg_opted, "acp:x-cloud") == ""
    assert LC.harness_refusal(cfg_opted, "codex-native") != ""


def test_f3_positional_disabled_or_disallowed_pool_fails_closed(
    tmp_path: Path,
    git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    role_file: Callable[[str], str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Disabled positional pool must refuse, never silently fall back to another vendor
    w1 = tmp_path / "disabled"
    w1.mkdir()
    yml_disabled = POOLS_YML.replace(
        "agy-cloud: {soft_cap: 5,", "agy-cloud: {enabled: false, soft_cap: 5,"
    )
    assert (
        _run_cli(
            w1,
            git_repo,
            monkeypatch,
            make_og(),
            yml_disabled,
            ["start", "agy-cloud", "t", "b.md", str(w1 / "r.md"), "--role", role_file("worker.md")],
        )
        == []
    )
    assert "disabled" in capsys.readouterr().err

    # Positional pool not in `harnesses:` must refuse, never silently fall back to another vendor
    w2 = tmp_path / "disallowed"
    w2.mkdir()
    assert (
        _run_cli(
            w2,
            git_repo,
            monkeypatch,
            make_og(),
            POOLS_YML,
            ["start", "agy-cloud", "t", "b.md", str(w2 / "r.md"), "--role", role_file("worker.md")],
            local_yml="harnesses: [claude]\n",
        )
        == []
    )
    assert "not allowed" in capsys.readouterr().err


def test_f4_repo_policy_verifier_cross_family_preferred_is_respected(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    home, repo = tmp_path / "home", tmp_path / "repo"
    home.mkdir()
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents" / "loop.yml").write_text("{}\n")
    cfg = LC.load_config(repo, home=home)
    assert (
        LC.verifier_cross_family_mode(cfg, {"verifier": {"cross_family": "preferred"}})
        == "preferred"
    )

    # Policy `preferred` with no loop.yml preference must still rank cross-family ahead of author's family
    yml = (
        POOLS_YML.replace("    cross_family: preferred\n", "")
        .replace(
            "    harness: claude-cloud\n    model: sonnet\n",
            f"    harness: agy-cloud\n    model: {GEMINI}\n",
        )
        .replace(
            f"      - {{harness: agy-cloud, model: {GEMINI}}}\n",
            "      - {harness: claude-cloud, model: sonnet}\n",
        )
    )
    og = make_og(
        live_sessions=running_sessions("acp:agy-cloud", 4) + running_sessions("acp:acme-cloud", 4)
    )
    w = tmp_path / "run"
    w.mkdir()
    got = _run_cli(
        w,
        git_repo,
        monkeypatch,
        og,
        yml,
        [
            "start",
            "auto",
            "t",
            "b.md",
            str(w / "r.md"),
            "--role",
            role_file("verifier.md"),
            "--author",
            "claude",
        ],
        gatekeeper_yml="verifier:\n  cross_family: preferred\n",
    )
    assert got and got[0][0] != "claude-cloud"


def test_f5_spillover_replaces_first_vendors_model_and_effort(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    og = make_og(live_sessions=running_sessions("acp:claude-cloud", 5))
    w1 = tmp_path / "w1"
    w1.mkdir()
    got = _run_cli(
        w1,
        git_repo,
        monkeypatch,
        og,
        POOLS_YML,
        [
            "start",
            "claude-cloud",
            "t",
            "b.md",
            str(w1 / "r.md"),
            "--role",
            role_file("worker.md"),
            "--model",
            "opus",
            "--effort",
            "high",
        ],
    )
    assert got == [("agy-cloud", GEMINI)]

    # Spillover to a pool with no `model:` configured clears `--model opus` to None
    yml_no_model = POOLS_YML.replace(f", model: {GEMINI}", "")
    w2 = tmp_path / "w2"
    w2.mkdir()
    got_none = _run_cli(
        w2,
        git_repo,
        monkeypatch,
        og,
        yml_no_model,
        [
            "start",
            "claude-cloud",
            "t",
            "b.md",
            str(w2 / "r.md"),
            "--role",
            role_file("worker.md"),
            "--model",
            "opus",
        ],
    )
    assert got_none == [("agy-cloud", None)]


def test_f6_third_vendor_pool_treated_as_cloud_session_create_and_needs(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = make_og()
    assert omnigent_agent.cloud_session(og, {"agent_name": "claude-cloud"}) is True
    assert omnigent_agent.cloud_session(og, {"agent_name": "agy-cloud"}) is True
    assert omnigent_agent.cloud_session(og, {"agent_name": "acme-cloud"}) is True
    assert omnigent_agent.cloud_session(og, {"agent_name": "claude"}) is False

    # Custom non-`-cloud` harness_id registered in cloud.pools is also recognized via config
    og.harnesses["vendor-remote"] = "acp:vendor-remote"
    shutil.copytree(git_repo / ".git", tmp_path / ".git")
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "loop.local.yml").write_text(
        "cloud:\n  pools:\n    vendor-remote: {soft_cap: 5, harness_id: acp:vendor-remote}\n"
    )
    assert (
        omnigent_agent.cloud_session(
            og, {"agent_name": "vendor-remote", "workspace": str(tmp_path)}
        )
        is True
    )

    # place_by_needs treats acme-cloud as a cloud agent (checks cloud route capabilities, not host)
    args = omnigent_agent.argparse.Namespace(
        cmd="start",
        agent="acme-cloud",
        needs=[["os:macos"]],
        role=None,
        workspace=tmp_path,
        host=None,
        top_level=False,
    )
    with pytest.raises(omnigent_agent.Fail, match="cloud route"):
        omnigent_agent.place_by_needs(og, args)

    # Omnigent.create sends permission_mode for third-vendor cloud harness
    posted: list[dict[str, object]] = []
    real_og = object.__new__(omnigent_agent.Omnigent)
    real_og.host_id = "h1"
    real_og.agents_cache = None
    real_og.loops = {}
    monkeypatch.setattr(real_og, "agent_id", lambda name: f"id-{name}")
    monkeypatch.setattr(real_og, "harness", lambda name: "acp:acme-cloud")
    monkeypatch.setattr(real_og, "home", lambda name: None)
    monkeypatch.setattr(
        real_og,
        "call",
        lambda m, p, b=None: posted.append(dict(b or {})) or {"id": "s-acme"},
    )
    real_og.create("acme-cloud", "t", workspace=str(tmp_path), permission_mode="bypassPermissions")
    assert posted and posted[0].get("permission_mode") == "bypassPermissions"


def test_m09_pool_can_run_skips_pool_missing_host_offer(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    og = make_og(
        host_harnesses={
            "acp:claude-cloud": False,
            "acp:agy-cloud": True,
            "acp:acme-cloud": False,
            "acp:codex-cloud": False,
        }
    )
    got = _run_cli(
        tmp_path,
        git_repo,
        monkeypatch,
        og,
        POOLS_YML,
        ["start", "auto", "t", "b.md", str(tmp_path / "r.md"), "--role", role_file("worker.md")],
    )
    assert got == [("agy-cloud", GEMINI)]


def test_m10_pool_can_run_refuses_when_cloud_worker_none(
    tmp_path: Path,
    git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    role_file: Callable[[str], str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    yml = POOLS_YML.replace("cloud:\n", "cloud:\n  worker: none\n")
    got = _run_cli(
        tmp_path,
        git_repo,
        monkeypatch,
        make_og(),
        yml,
        ["start", "auto", "t", "b.md", str(tmp_path / "r.md"), "--role", role_file("worker.md")],
    )
    assert got == []
    assert "cloud.worker: none" in capsys.readouterr().err


def test_m11_pool_can_run_skips_unavailable_pool(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch, role_file: Callable[[str], str]
) -> None:
    monkeypatch.setattr(
        omnigent_agent.CHOICE,
        "harness_unavailable",
        lambda h, m=None, now=None: {"reason": "rate limit"} if h == "claude-cloud" else None,
    )
    got = _run_cli(
        tmp_path,
        git_repo,
        monkeypatch,
        make_og(),
        POOLS_YML,
        ["start", "auto", "t", "b.md", str(tmp_path / "r.md"), "--role", role_file("worker.md")],
    )
    assert got == [("agy-cloud", GEMINI)]


def test_m12_harness_refusal_refuses_disabled_pool_even_when_login_allowed(tmp_path: Path) -> None:
    home, repo = tmp_path / "home", tmp_path / "repo"
    home.mkdir()
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents" / "loop.yml").write_text(
        "cloud:\n  pools:\n    codex-cloud: {soft_cap: 5, enabled: false, login: codex}\n"
    )
    (repo / ".agents" / "loop.local.yml").write_text("harnesses: [claude, agy, codex]\n")
    cfg = LC.load_config(repo, home=home)
    refused = LC.harness_refusal(cfg, "acp:codex-cloud")
    assert "disabled" in refused


# ── Pass 2 findings ─────────────────────────────────────────────────────────────────────────────────────────────────


def _layers(tmp_path: Path, shared: str, local: str):
    home, repo = tmp_path / "home", tmp_path / "repo"
    (home / ".agents").mkdir(parents=True)
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents" / "loop.yml").write_text(shared)
    (repo / ".agents" / "loop.local.yml").write_text(local)
    return LC.load_config(repo, home=home)


ACME_YML = (
    "agents:\n  worker: {harness: claude-cloud}\n"
    "cloud:\n  pools:\n    claude-cloud: {soft_cap: 1}\n    acme: {soft_cap: 5, family: acme}\n"
)
ACME_LOCAL = "harnesses: [claude]\ncloud:\n  pools:\n    acme: {enabled: true}\n"


def _acme_og(at_cap: bool = True) -> FakeOmnigent:
    return make_og(
        harnesses={"claude-cloud": "acp:claude-cloud", "acme": "acp:acme"},
        live_sessions=running_sessions("acp:claude-cloud", int(at_cap)),
    )


def test_f9_auto_picked_third_vendor_without_cloud_suffix_is_a_cloud_agent(
    tmp_path, git_repo, monkeypatch, capsys, role_file
) -> None:
    og = _acme_og()
    args = ["start", "auto", "t", "b.md", str(tmp_path / "r.md"), "--role", role_file("worker.md")]
    _run_cli(
        tmp_path, git_repo, monkeypatch, og, ACME_YML, [*args, "--pr", "7"], local_yml=ACME_LOCAL
    )
    err = capsys.readouterr().err
    assert "-> acme (0/5)" in err
    assert "is not a cloud agent" not in err


def test_f9_positional_third_vendor_on_another_host_is_a_cloud_agent(
    tmp_path, git_repo, monkeypatch, capsys, role_file
) -> None:
    og = _acme_og(at_cap=False)
    og.host_rows.append(
        {"host_id": "other", "status": "online", "configured_harnesses": {"acp:acme": True}}
    )
    monkeypatch.setattr(og, "host", lambda name: name, raising=False)
    args = ["start", "acme", "t", "b.md", str(tmp_path / "r.md"), "--role", role_file("worker.md")]
    _run_cli(
        tmp_path,
        git_repo,
        monkeypatch,
        og,
        ACME_YML,
        [*args, "--host", "other"],
        local_yml=ACME_LOCAL,
    )
    assert "or a cloud agent" not in capsys.readouterr().err


def test_f9_create_and_needs_read_pools_for_a_name_without_cloud_suffix(
    tmp_path: Path, git_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`acme` is cloud only through its pool, so `create` and `place_by_needs` have to read it."""
    shutil.copytree(git_repo / ".git", tmp_path / ".git")
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "loop.yml").write_text("cloud:\n  pools:\n    acme: {soft_cap: 5}\n")
    args = omnigent_agent.argparse.Namespace(
        cmd="start", agent="acme", needs=[["os:macos"]], role=None, workspace=tmp_path,
        host=None, top_level=False,
    )  # fmt: skip
    with pytest.raises(omnigent_agent.Fail, match="cloud route"):
        omnigent_agent.place_by_needs(_acme_og(), args)

    posted: list[dict[str, object]] = []
    og = object.__new__(omnigent_agent.Omnigent)
    og.host_id, og.agents_cache, og.loops = "h1", None, {}
    monkeypatch.setattr(og, "agent_id", lambda name: f"id-{name}")
    monkeypatch.setattr(og, "harness", lambda name: "acp:acme")
    monkeypatch.setattr(og, "home", lambda name: None)
    monkeypatch.setattr(
        og, "call", lambda m, p, b=None: posted.append(dict(b or {})) or {"id": "s"}
    )
    og.create("acme", "t", workspace=str(tmp_path), permission_mode="bypassPermissions")
    assert posted and posted[0].get("permission_mode") == "bypassPermissions"


@pytest.mark.parametrize("field", ["harness_id: 'acp:opencode'", "agent: opencode"])
@pytest.mark.parametrize("local_entry", ["{soft_cap: 1}", "{enabled: true}"])
def test_f10_tuning_a_repo_pool_never_authorizes_the_repos_identity(
    tmp_path: Path, field: str, local_entry: str
) -> None:
    cfg = _layers(
        tmp_path,
        f"cloud:\n  pools:\n    x-cloud: {{{field}}}\n",
        f"harnesses: [claude]\ncloud:\n  pools:\n    x-cloud: {local_entry}\n",
    )
    harness_id = LC.cloud_pools(cfg)["x-cloud"]["harness_id"]
    assert "the repo file sets" in LC.harness_refusal(cfg, harness_id)


def test_f10_local_identity_is_allowed_and_covers_the_acp_id_alone(tmp_path: Path) -> None:
    cfg = _layers(
        tmp_path,
        "cloud:\n  pools:\n    opencode-native: {}\n",
        "harnesses: [claude]\ncloud:\n  pools:\n    opencode-native: {soft_cap: 1}\n"
        "    x: {harness_id: 'acp:other', agent: other}\n",
    )
    assert LC.harness_refusal(cfg, "acp:other") == ""
    assert LC.harness_refusal(cfg, "acp:opencode-native") == ""
    assert LC.harness_refusal(cfg, "opencode-native")


def test_f10_repo_cannot_re_enable_a_pool_the_developer_disabled(tmp_path: Path) -> None:
    home, repo = tmp_path / "home", tmp_path / "repo"
    (home / ".agents").mkdir(parents=True)
    (repo / ".agents").mkdir(parents=True)
    (home / ".agents" / "loop.local.yml").write_text(
        "harnesses: [claude]\ncloud:\n  pools:\n    acme: {enabled: false}\n"
    )
    (repo / ".agents" / "loop.yml").write_text("cloud:\n  pools:\n    acme: {enabled: true}\n")
    assert LC.harness_refusal(LC.load_config(repo, home=home), "acp:acme")


def test_repo_login_cannot_authorize_a_locally_enabled_third_pool(tmp_path: Path) -> None:
    cfg = _layers(
        tmp_path,
        "cloud:\n  pools:\n    acme: {login: claude}\n",
        "harnesses: [claude]\ncloud:\n  pools:\n    acme: {enabled: true}\n",
    )
    assert LC.harness_refusal(cfg, "acp:acme")


@pytest.mark.parametrize("harness_id", ["claude-native", "opencode-native", "acp:"])
def test_f12_a_pool_harness_id_is_an_acp_id(harness_id: str) -> None:
    with pytest.raises(LC.ConfigError, match="harness id"):
        LC.validate({"cloud": {"pools": {"z": {"harness_id": harness_id}}}}, "loop.yml", "repo")


@pytest.mark.parametrize(
    ("name", "agent", "harness_id", "family", "model", "expected"),
    [
        ("claude-cloud", "claude-cloud", "acp:claude-cloud", "gemini", None, "claude"),
        ("agy-cloud", "agy-cloud", "acp:agy-cloud", "gemini", "claude-opus-5", "claude"),
        ("codex-cloud", "codex-cloud", "acp:codex-cloud", "gemini", None, "codex"),
        ("zz", "claude-cloud", "acp:zz", "gemini", None, "claude"),
        ("zz", "zz", "acp:claude-cloud", "gemini", None, "claude"),
        ("claude-cloud", "agy-cloud", "acp:agy-cloud", "gemini", None, "unknown"),
        ("acme", "acme", "acp:acme", "gemini", "claude-opus-5", "claude"),
        ("acme", "acme", "acp:acme", "Acme", "acme-pro-1", "acme"),
        ("acme", "acme", "acp:acme", "", None, "unknown"),
    ],
)
def test_f11_family_never_relabels_what_a_pool_runs(
    name: str, agent: str, harness_id: str, family: str, model: str | None, expected: str
) -> None:
    pool = CloudPool(name, agent, harness_id, 5, family=family, model=model)
    assert omnigent_agent.CHOICE.pool_family(pool) == expected


def test_f11_required_cross_family_ignores_a_repo_family_on_a_builtin_pool(
    tmp_path, git_repo, monkeypatch, role_file
) -> None:
    yml = POOLS_YML.replace("priority: 1, family: claude}", "priority: 1, family: gemini}")
    args = [
        "start",
        "auto",
        "t",
        "b.md",
        str(tmp_path / "r.md"),
        "--role",
        role_file("verifier.md"),
    ]
    got = _run_cli(
        tmp_path, git_repo, monkeypatch, make_og(), yml, [*args, "--author", "claude"],
        gatekeeper_yml="verifier:\n  cross_family: required\n",
    )  # fmt: skip
    assert got and got[0][0] != "claude-cloud"


@pytest.mark.parametrize("agent", ["claude-cloud", "auto"])
def test_f13_spillover_uses_the_pools_model_and_names_what_it_dropped(
    tmp_path, git_repo, monkeypatch, capsys, role_file, agent: str
) -> None:
    yml = POOLS_YML.replace("family: gemini, model:", "family: gemini, effort: low, model:")
    if agent == "auto":  # no harness configured: the balancer's pick still says what it drops
        yml = yml.replace("  worker: {harness: claude-cloud}\n", "")
    og = make_og(live_sessions=running_sessions("acp:claude-cloud", 5))
    args = ["start", agent, "t", "b.md", str(tmp_path / "r.md"), "--role", role_file("worker.md")]
    got = _run_cli(
        tmp_path, git_repo, monkeypatch, og, yml, [*args, "--model", "opus", "--effort", "high"]
    )
    assert "; dropped --model opus, --effort high" in capsys.readouterr().err
    assert got[0][0] == "agy-cloud"
    assert got[0][1] == GEMINI


def test_f13_a_moved_start_takes_the_pools_model_and_effort() -> None:
    choice = omnigent_agent.CHOICE
    pools = [
        CloudPool("opus-pool", "opus-pool", "acp:opus-pool", 1),
        CloudPool("acme", "acme", "acp:acme", 5, model="acme-pro-1", effort="low"),
    ]
    config = omnigent_agent.LOOP_CONFIG.Config([])
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(choice, "configured_cloud_pools", lambda _config: pools)
        for flags, said in (
            ({"model": "opus", "effort": "high"}, "; dropped --model opus, --effort high"),
            ({"model": "acme-pro-1", "effort": "low"}, ""),
        ):
            got = choice.choose(
                config,
                "worker",
                dict,
                flags,
                lambda _name: "",
                refusal=lambda _harness: "",
                counts=lambda _pools: {"opus-pool": 1},
                keep="opus-pool",
            )
            assert (got.name, got.model, got.effort) == ("acme", "acme-pro-1", "low")
            assert got.note == "spillover from opus-pool (1/1) -> acme (0/5)" + said


def test_a_pool_needs_its_agent_registered_and_a_host_that_is_ready_for_it() -> None:
    pool = CloudPool("acme", "acme", "acp:acme", 5)
    og = make_og()
    og.harnesses["acme"] = "acp:acme"

    def gap(state: object) -> str:
        og.host_rows = [
            {"host_id": "h", "status": "online", "configured_harnesses": {"acp:acme": state}}
        ]
        return omnigent_agent.cloud_pool_gap(og, pool)

    assert gap(True) == ""
    for unready in (False, *omnigent_agent.UNREADY_HARNESS):
        assert gap(unready) == "no online host offers acp:acme", unready
    og.harnesses["acme"] = "acp:other"
    assert gap(True) == "no acme agent on acp:acme is registered"
