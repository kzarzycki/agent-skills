"""Unit and integration tests for scripts/activity_telemetry.py and omnigent_telemetry --activities."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "omnigent-telemetry" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


activity = _load("activity_telemetry")
telemetry = _load("omnigent_telemetry")

NOW = 1_800_000_000.0
SINCE = telemetry.window_start(7, NOW)


def _session(
    sid: str,
    *,
    title: str = "worker task",
    role: str | None = None,
    pr_num: int | None = None,
    workspace: str = "/work/repo",
    cost_usd: float = 2.0,
    input_tokens: int = 100_000,
    output_tokens: int = 50_000,
    cache_read_input_tokens: int = 2_000_000,
    created_at: float = SINCE + 100,
    updated_at: float = SINCE + 700,
    sub_agent_name: str | None = None,
) -> dict:
    labels: dict[str, object] = {}
    if role:
        labels["omni.role"] = role
    if pr_num is not None:
        labels["omni.pr"] = str(pr_num)
    return {
        "id": sid,
        "parent_id": None,
        "root_id": sid,
        "title": title,
        "created_at": created_at,
        "updated_at": updated_at,
        "archived": False,
        "items": 10,
        "agent": "codex-native-ui",
        "host": "host-a",
        "workspace": workspace,
        "live_status": "idle",
        "sub_agent_name": sub_agent_name,
        "labels": labels,
        "usage": {
            "cost_usd": cost_usd,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_input_tokens": cache_read_input_tokens,
        },
        "compactions": 0,
        "inherited_items": 0,
    }


def _call_pair(cid: str, name: str, args: dict | str, call_ts: float, out_ts: float) -> list[dict]:
    raw = args if isinstance(args, str) else json.dumps(args)
    return [
        {
            "id": f"fc-{cid}",
            "type": "function_call",
            "call_id": cid,
            "name": name,
            "arguments": raw,
            "created_at": call_ts,
        },
        {
            "id": f"fco-{cid}",
            "type": "function_call_output",
            "call_id": cid,
            "output_len": 120,
            "created_at": out_ts,
        },
    ]


def test_shell_wrappers_and_task_runners_classify_to_expected_subactivities() -> None:
    cases = [
        ("bash -lc 'mise run test-unit'", "worker", "testing.unit", "mise:test-unit"),
        ("zsh -c 'uv run pytest tests/test_a.py'", "worker", "testing.unit", "uv:pytest"),
        ("mise r lint", "worker", "building.lint", "mise:lint"),
        ("just typecheck", "worker", "building.typecheck", "just:typecheck"),
        ("pnpm run build", "worker", "building.compile", "pnpm:build"),
        ("uv sync", "worker", "building.deps", "uv:sync"),
        ("uv venv", "worker", "overhead.env", "uv:venv"),
        ("mise run smoke", "worker", "testing.smoke", "mise:smoke"),
        ("uv run mutate.py --test 'pytest'", "verifier", "verifying.mutation", "mutate.py"),
        ("uv run approvals.py check merge 42", "lead", "verifying.gate", "approvals:check"),
        ("git diff origin/main...HEAD", "verifier", "verifying.review", "git:diff"),
        ("git diff origin/main...HEAD", "worker", "exploring.inspect", "git:diff"),
        ("git commit -m 'msg'", "worker", "overhead.git", "git:commit"),
        ("gh pr create --draft", "lead", "overhead.forge", "gh:pr"),
        ("ssh runner pytest", "worker", "testing.unit", "ssh:pytest"),
        (
            "ssh -p 2222 -o BatchMode=yes user@host 'mise run test'",
            "worker",
            "testing.unit",
            "ssh:mise:test",
        ),
        ("sleep 5; tail test.log", "worker", "testing.unit", "shell:detached-test-wait"),
        (
            "sleep 10 && pgrep -f pytest && tail -n 20 run-tests.log",
            "worker",
            "testing.unit",
            "shell:detached-test-wait",
        ),
        ("sleep 10", "worker", "waiting.sync_poll", "sleep"),
        (
            "python3 scripts/omnigent_agent.py wait s1 out.md",
            "lead",
            "waiting.sync_poll",
            "omnigent_agent:wait",
        ),
        (
            "python3 scripts/omnigent_agent.py start codex t b r",
            "lead",
            "overhead.orchestration",
            "omnigent_agent:start",
        ),
    ]
    for cmd, role, want_bucket, want_tag in cases:
        buckets, conf, _packed = activity.classify_shell_command(cmd, role)
        assert buckets[0][0] == want_bucket, (cmd, buckets)
        assert buckets[0][2] == want_tag, (cmd, buckets)
        assert conf >= 0.8


def test_compound_shell_dominance_weights_heavy_tests_above_featherweight_checks() -> None:
    cmd = "cd /repo && git status && git rev-parse HEAD && uv run pytest -q tests/ && tail -n 20 out.log"
    buckets, _conf, packed = activity.classify_shell_command(cmd, "worker")
    assert packed is True
    by_b = {b: w for b, w, _ in buckets}
    # pytest (10.0) must dominate git status (0.5) + rev-parse (0.5) + tail (0.5)
    assert by_b["testing.unit"] > 0.85

    # Compound ssh and nested launcher wrappers preserve full weighted classification and dominance
    for wrapped_cmd in (
        "ssh runner 'cat README.md; pytest -q'",
        "env CI=1 ssh runner 'cat README.md; pytest -q'",
        "timeout 120 ssh runner 'cat README.md; pytest -q'",
        "uv run bash -c 'cat README.md; pytest -q'",
        "mise x -- bash -c 'cat README.md; pytest -q'",
        "ssh runner 'cat README.md | head -n 5; pytest -q'",
    ):
        w_buckets, _w_conf, w_packed = activity.classify_shell_command(wrapped_cmd, "worker")
        assert w_packed is True, wrapped_cmd
        w_by_b = {b: w for b, w, _ in w_buckets}
        assert w_buckets[0][0] == "testing.unit", (wrapped_cmd, w_buckets)
        assert w_by_b["testing.unit"] == pytest.approx(10.0 / 11.5, abs=1e-4), (
            wrapped_cmd,
            w_buckets,
        )
        assert w_by_b["exploring.read"] == pytest.approx(1.5 / 11.5, abs=1e-4), (
            wrapped_cmd,
            w_buckets,
        )

    # Compound build + detached test poll keeps BOTH building.compile and testing.unit
    poll_buckets, _poll_conf, poll_packed = activity.classify_shell_command(
        "mise run build; sleep 5; tail test.log", "worker"
    )
    assert poll_packed is True
    poll_by_b = {b: w for b, w, _ in poll_buckets}
    assert poll_by_b["building.compile"] == pytest.approx(0.5, abs=1e-4)
    assert poll_by_b["testing.unit"] == pytest.approx(0.5, abs=1e-4)

    # SSH-wrapped detached test poll still resolves to testing.unit (100%)
    ssh_poll, _ssh_poll_conf, ssh_poll_packed = activity.classify_shell_command(
        "ssh runner 'sleep 5; tail test.log'", "worker"
    )
    assert ssh_poll_packed is False
    assert ssh_poll[0][0] == "testing.unit"
    assert ssh_poll[0][1] == pytest.approx(1.0, abs=1e-4)

    # Unrelated sleep + non-test tail + later pytest keeps wait, read, AND testing
    unrel_buckets, _unrel_conf, unrel_packed = activity.classify_shell_command(
        "sleep 5; tail README.md; pytest -q", "worker"
    )
    assert unrel_packed is True
    unrel_by_b = {b: w for b, w, _ in unrel_buckets}
    assert set(unrel_by_b) == {"testing.unit", "waiting.sync_poll", "exploring.read"}
    assert unrel_by_b["testing.unit"] == pytest.approx(10.0 / 18.5, abs=1e-4)
    assert unrel_by_b["waiting.sync_poll"] == pytest.approx(8.0 / 18.5, abs=1e-4)
    assert unrel_by_b["exploring.read"] == pytest.approx(0.5 / 18.5, abs=1e-4)

    # Detached test poll followed by an unrelated sleep preserves that second explicit wait
    extra_sleep, _extra_conf, extra_packed = activity.classify_shell_command(
        "sleep 5; tail test.log; sleep 300", "worker"
    )
    assert extra_packed is True
    extra_by_b = {b: w for b, w, _ in extra_sleep}
    assert set(extra_by_b) == {"testing.unit", "waiting.sync_poll"}
    assert extra_by_b["testing.unit"] == pytest.approx(10.0 / 18.0, abs=1e-4)
    assert extra_by_b["waiting.sync_poll"] == pytest.approx(8.0 / 18.0, abs=1e-4)


def test_leading_shell_wrapper_preserves_outer_statements() -> None:
    # Regression for #3523: a leading `bash -c '...'` must keep BOTH inner statements AND outer trailing commands
    outer_tail, _ot_conf, ot_packed = activity.classify_shell_command(
        "bash -c 'cat README.md; pytest -q'; git status", "worker"
    )
    assert ot_packed is True
    ot_by_b = {b: w for b, w, _ in outer_tail}
    assert set(ot_by_b) == {"testing.unit", "exploring.read", "overhead.git"}
    assert ot_by_b["testing.unit"] == pytest.approx(10.0 / 12.0, abs=1e-4)
    assert ot_by_b["exploring.read"] == pytest.approx(1.5 / 12.0, abs=1e-4)
    assert ot_by_b["overhead.git"] == pytest.approx(0.5 / 12.0, abs=1e-4)


def test_detached_test_poll_propagates_through_shell_and_ssh_wrappers() -> None:
    # Regression for #3523: separately wrapped test-log probes still pair with a preceding local sleep
    for wrapped_poll in (
        "sleep 5; ssh runner 'tail test.log'",
        "sleep 5; bash -c 'tail test.log'",
        "sleep 5; env CI=1 ssh runner 'pgrep -f pytest && tail -n 20 run-tests.log'",
    ):
        wp, _wp_conf, wp_packed = activity.classify_shell_command(wrapped_poll, "worker")
        assert wp_packed is False, (wrapped_poll, wp)
        assert wp[0][0] == "testing.unit", (wrapped_poll, wp)
        assert wp[0][1] == pytest.approx(1.0, abs=1e-4), (wrapped_poll, wp)


def test_inline_shell_comments_do_not_split_or_swallow_statements() -> None:
    # Regression for #3523: inline comments are stripped at the shell lexical boundary before
    # statement splitting, quote continuation, or detached test-probe detection
    for commented_cmd in (
        "sleep 5; tail README.md # test.log",
        "sleep 5; ssh runner 'tail README.md # test.log'",
        "sleep 5; tail README.md # note; pytest -q",
        "sleep 5; tail README.md # note && pytest -q",
        "sleep 5; tail README.md # note || pytest -q",
        "sleep 5; ssh runner 'tail README.md # note; tail test.log'",
    ):
        cm, _cm_conf, cm_packed = activity.classify_shell_command(commented_cmd, "worker")
        assert cm_packed is True, (commented_cmd, cm)
        cm_by_b = {b: w for b, w, _ in cm}
        assert set(cm_by_b) == {"waiting.sync_poll", "exploring.read"}, (commented_cmd, cm)
        assert cm_by_b["waiting.sync_poll"] == pytest.approx(8.0 / 8.5, abs=1e-4)
        assert cm_by_b["exploring.read"] == pytest.approx(0.5 / 8.5, abs=1e-4)

    # Semicolon inside a comment after sleep must not synthesize a trailing test probe
    only_sleep, _os_conf, os_packed = activity.classify_shell_command(
        "sleep 5 # waiting; tail test.log", "worker"
    )
    assert os_packed is False
    assert [(b, round(w, 4)) for b, w, _ in only_sleep] == [("waiting.sync_poll", 1.0)]

    # Unmatched quote or trailing backslash inside a comment must not swallow the next real line
    for next_line_cmd in (
        "sleep 5; tail README.md # don't run tests\npytest -q",
        "sleep 5; tail README.md # \\\npytest -q",
    ):
        nl, _nl_conf, nl_packed = activity.classify_shell_command(next_line_cmd, "worker")
        assert nl_packed is True, (next_line_cmd, nl)
        nl_by_b = {b: w for b, w, _ in nl}
        assert set(nl_by_b) == {"waiting.sync_poll", "exploring.read", "testing.unit"}, (
            next_line_cmd,
            nl,
        )

    # Quoted test.log followed by an ordinary comment still pairs as detached test wait
    quoted_log, _ql_conf, ql_packed = activity.classify_shell_command(
        "sleep 5; tail 'test.log' # ordinary", "worker"
    )
    assert ql_packed is False
    assert [(b, round(w, 4)) for b, w, _ in quoted_log] == [("testing.unit", 1.0)]


def test_multiline_continuations_and_heredocs_stay_intact() -> None:
    cmd = (
        "uv run \\\n"
        "  pytest -q \\\n"
        "  tests/test_sample.py\n"
        "python3 - <<'PY'\n"
        "from pathlib import Path\n"
        "Path('src/app.py').write_text('x')\n"
        "PY\n"
    )
    buckets, _conf, packed = activity.classify_shell_command(cmd, "worker")
    assert packed is True
    names = {b for b, _, _ in buckets}
    assert "testing.unit" in names and "coding.edit" in names


def test_generic_repl_tool_parses_embedded_calls_detached_test_poll_and_truncated_json() -> None:
    # Detached test polling inside a generic REPL tool
    poll_code = "await sleep(20000); await sh(`pgrep pytest && tail -n 5 pt.log`);"
    buckets, conf, src, _ = activity.classify_tool_call(
        "mcp__runner__repl", json.dumps({"code": poll_code}), "worker"
    )
    assert src == "repl" and conf >= 0.85
    assert buckets[0][0] == "testing.unit"

    # Truncated JSON payload fallback recovers embedded write/edit calls
    truncated = (
        '{"code": "edit(\\"src/mod.py\\", \\"a\\", \\"b\\"); // truncated without closing quote'
    )
    buckets2, _conf2, src2, _ = activity.classify_tool_call("repl", truncated, "worker")
    assert src2 == "repl"
    assert buckets2[0][0] == "coding.edit"


def test_direct_tools_separate_bookkeeping_async_questions_and_blocking_waits() -> None:
    b_loop, _, _, _ = activity.classify_tool_call(
        "write_file", json.dumps({"Path": "/repo/tmp/loop/pr10-v1.md"}), "lead"
    )
    assert b_loop[0][0] == "overhead.orchestration"

    b_nb, _, _, _ = activity.classify_tool_call(
        "NotebookEdit", json.dumps({"notebook_path": "/repo/analysis/a.ipynb"}), "worker"
    )
    assert b_nb[0][0] == "coding.notebook"

    b_test, _, _, _ = activity.classify_tool_call(
        "Edit", json.dumps({"file_path": "/repo/tests/test_foo.py"}), "worker"
    )
    assert b_test[0][0] == "coding.edit"

    b_unk, _, _, _ = activity.classify_tool_call("UnknownCustomTool", "{}", "worker")
    assert b_unk[0][0] == "unclassified.unknown"

    b_doc, _, _, _ = activity.classify_tool_call(
        "Edit", json.dumps({"file_path": "/repo/README.md"}), "worker"
    )
    assert b_doc[0][0] == "coding.docs"

    # Async owner question is overhead.orchestration, never blocking wait
    b_ask, _, _, _ = activity.classify_tool_call(
        "call_mcp_tool",
        json.dumps({"ToolName": "sys_ask_user_question", "Arguments": {"question": "ok?"}}),
        "lead",
    )
    assert b_ask[0][0] == "overhead.orchestration"

    # Explicit schedule timer is blocking wait
    b_sched, _, _, _ = activity.classify_tool_call(
        "schedule", json.dumps({"DurationSeconds": 60}), "lead"
    )
    assert b_sched[0][0] == "waiting.sync_poll"


def test_time_decomposition_llm_tool_split_and_distinct_token_attribution() -> None:
    s_exact = _session(
        "s-exact",
        title="build #42",
        role="worker",
        cost_usd=10.0,
        input_tokens=800_000,
        output_tokens=200_000,
        cache_read_input_tokens=10_000_000,
        created_at=1000.0,
        updated_at=2600.0,
    )
    items_exact = [
        {"type": "message", "role": "user", "created_at": 1000.0},
        # LLM thinks 10s, tool runs 50s (exact pair: out - call = 50s > 1s)
        *_call_pair("c1", "Bash", {"command": "pytest -q"}, 1010.0, 1060.0),
        # Blocking wait: 40s (excluded from active_seconds, counted in blocking_wait_seconds)
        *_call_pair("c2", "schedule", {"DurationSeconds": 40}, 1060.0, 1100.0),
        # Turn 2 after 500s user idle gap (> 300s IDLE_GAP_SECONDS)
        {"type": "message", "role": "user", "created_at": 1600.0},
        # LLM thinks 20s, Edit takes 20s
        *_call_pair("c3", "Edit", {"file_path": "/repo/src/app.py"}, 1620.0, 1640.0),
    ]

    s_comp = _session(
        "s-comp",
        title="verify #42 pass 1",
        role="verifier",
        cost_usd=2.0,
        input_tokens=100_000,
        output_tokens=0,
        cache_read_input_tokens=1_000_000,
        created_at=2000.0,
        updated_at=2100.0,
    )
    # Completion-only harness: call and output share timestamp (dt == 0)
    items_comp = [
        {"type": "message", "role": "user", "created_at": 2000.0},
        *_call_pair("v1", "Bash", {"command": "git diff origin/main"}, 2030.0, 2030.0),
    ]

    rep = activity.analyze_activities(
        [s_exact, s_comp],
        {"s-exact": items_exact, "s-comp": items_comp},
        total_matched=2,
        scope_desc="PR #42",
    )
    sm = rep["summary"]
    assert sm["active_seconds"] == pytest.approx(130.0)  # 60 + 40 + 30
    assert sm["blocking_wait_seconds"] == pytest.approx(40.0)
    assert sm["idle_seconds"] == pytest.approx(500.0)
    assert sm["calendar_span_seconds"] == pytest.approx(1700.0)
    assert sm["llm_seconds"] == pytest.approx(30.0)  # 10 + 20 on s-exact only
    assert sm["tool_seconds"] == pytest.approx(70.0)  # 50 + 20 on s-exact only
    assert sm["uncached_tokens"] == 1_100_000
    assert sm["cache_read_tokens"] == 11_000_000
    assert rep["coverage"]["exact_pair_sessions"] == 1
    assert rep["coverage"]["analyzed_sessions"] == 2

    # Uncached and cache-read tokens remain distinct per category and sum to totals
    cats = {c["category"]: c for c in rep["categories"]}
    assert sum(c["uncached_tokens"] for c in cats.values()) == pytest.approx(1_100_000, abs=5)
    assert sum(c["cache_read_tokens"] for c in cats.values()) == pytest.approx(11_000_000, abs=5)
    assert cats["testing"]["cost_usd"] > cats["coding"]["cost_usd"]
    assert cats["verifying"]["active_seconds"] == pytest.approx(30.0)
    assert "waiting" not in cats
    assert [r["role"] for r in rep["by_role"]] == ["worker", "verifier"]


def test_filter_sessions_supports_scope_flags_and_cost_ordered_cap() -> None:
    sessions = [
        _session(
            "w1", title="build #77", role="worker", pr_num=77, workspace="/w/alpha", cost_usd=5.0
        ),
        _session("w2", title="fix #77", role="worker", workspace="/w/alpha", cost_usd=1.0),
        _session("v1", title="pr-77 pass 1", role="verifier", workspace="/w/alpha", cost_usd=3.0),
        _session("chat", title="quick question", workspace="/w/beta", cost_usd=9.0),
    ]
    sel, total = activity.filter_sessions(sessions, loop_only=True, max_sessions=2)
    assert total == 3
    assert [s["id"] for s in sel] == ["w1", "v1"]  # highest cost first

    sel_pr, total_pr = activity.filter_sessions(sessions, pr_num=77, max_sessions=0)
    assert total_pr == 3 and {s["id"] for s in sel_pr} == {"w1", "w2", "v1"}

    sel_role, _ = activity.filter_sessions(sessions, role="verifier", workspace="ALPHA")
    assert [s["id"] for s in sel_role] == ["v1"]


def test_local_item_cache_hits_on_matching_updated_at_and_invalidates_on_change(
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    class FakeClient:
        def call(self, method: str, path: str, **kw: object) -> dict:
            calls.append(path)
            if "after=p1" in path:
                return {
                    "items": [
                        {"id": "i2", "type": "message", "role": "assistant", "created_at": 20}
                    ],
                    "has_more": False,
                }
            return {
                "items": [{"id": "i1", "type": "message", "role": "user", "created_at": 10}],
                "has_more": True,
                "next_cursor": "p1",
            }

    s1 = _session("sess-1", updated_at=500)
    items1, st1 = activity.fetch_session_items(
        FakeClient(), [s1], use_cache=True, cache_dir=tmp_path
    )
    assert st1 == {"hits": 0, "misses": 1, "errors": 0, "incomplete": 0}
    assert len(items1["sess-1"]) == 2
    assert len(calls) == 2  # paginated

    # Second run with same updated_at hits cache with zero server calls
    items2, st2 = activity.fetch_session_items(
        FakeClient(), [s1], use_cache=True, cache_dir=tmp_path
    )
    assert st2 == {"hits": 1, "misses": 0, "errors": 0, "incomplete": 0}
    assert len(calls) == 2 and items2 == items1

    # Updated timestamp invalidates cache and refetches
    s1_newer = {**s1, "updated_at": 600}
    _, st3 = activity.fetch_session_items(
        FakeClient(), [s1_newer], use_cache=True, cache_dir=tmp_path
    )
    assert st3 == {"hits": 0, "misses": 1, "errors": 0, "incomplete": 0}
    assert len(calls) == 4

    # Bypass cache flag forces fresh fetch even when updated_at matches
    _, st4 = activity.fetch_session_items(
        FakeClient(), [s1_newer], use_cache=False, cache_dir=tmp_path
    )
    assert st4 == {"hits": 0, "misses": 1, "errors": 0, "incomplete": 0}
    assert len(calls) == 6


def test_pagination_fetches_past_ten_pages_and_never_caches_incomplete(tmp_path: Path) -> None:
    calls: list[str] = []

    class TwelvePageClient:
        def call(self, method: str, path: str, timeout: float = 60.0) -> dict:
            calls.append(path)
            if "after=" not in path:
                page = 1
            else:
                page = int(path.split("after=p")[1]) + 1
            return {
                "items": [{"id": f"i{page}", "type": "message", "created_at": page}],
                "has_more": page < 12,
                "next_cursor": f"p{page}" if page < 12 else None,
            }

    s_long = _session("long1", updated_at=700)
    # 1. Default max_pages handles >10 pages completely and caches the full 12 items
    items, st = activity.fetch_session_items(
        TwelvePageClient(), [s_long], use_cache=True, cache_dir=tmp_path
    )
    assert len(items["long1"]) == 12
    assert st == {"hits": 0, "misses": 1, "errors": 0, "incomplete": 0}
    assert len(calls) == 12

    items_cached, st_cached = activity.fetch_session_items(
        TwelvePageClient(), [s_long], use_cache=True, cache_dir=tmp_path
    )
    assert len(items_cached["long1"]) == 12
    assert st_cached == {"hits": 1, "misses": 0, "errors": 0, "incomplete": 0}
    assert len(calls) == 12

    # 2. If max_pages is hit while has_more=True, mark incomplete and NEVER cache it
    s_cut = _session("cut1", updated_at=800)
    calls_before = len(calls)
    items_cut, st_cut = activity.fetch_session_items(
        TwelvePageClient(), [s_cut], use_cache=True, cache_dir=tmp_path, max_pages=3
    )
    assert len(items_cut["cut1"]) == 3
    assert st_cut == {"hits": 0, "misses": 1, "errors": 0, "incomplete": 1}
    assert len(calls) - calls_before == 3

    # Next call must miss cache (not silently reuse the truncated 3-item fetch)
    items_retry, st_retry = activity.fetch_session_items(
        TwelvePageClient(), [s_cut], use_cache=True, cache_dir=tmp_path
    )
    assert len(items_retry["cut1"]) == 12
    assert st_retry == {"hits": 0, "misses": 1, "errors": 0, "incomplete": 0}


def test_activity_flags_fire_at_thresholds_and_stay_quiet_below() -> None:
    # 1. Trigger all 4 flags
    s_bad = _session("bad", role="worker", cost_usd=10.0)
    items_bad = [
        {"type": "message", "role": "user", "created_at": 100.0},
        # 30s overhead (30% >= 25%)
        *_call_pair("a", "Bash", {"command": "git push origin main"}, 100.0, 130.0),
        # 30s testing (30% >= 25%)
        *_call_pair("b", "Bash", {"command": "pytest -q"}, 130.0, 160.0),
        # 40s unclassified (1/4 calls = 25% >= 10%)
        *_call_pair("c", "Bash", {"command": "mysterytool --run"}, 160.0, 200.0),
        # 30s blocking wait (30 / 130 = 23% >= 20%)
        *_call_pair("d", "schedule", {"DurationSeconds": 30}, 200.0, 230.0),
    ]
    rep_bad = activity.analyze_activities([s_bad], {"bad": items_bad})
    kinds = {f.split(":")[0] for f in rep_bad["flags"]}
    assert kinds == {
        "HIGH_OVERHEAD",
        "HIGH_BLOCKING_WAIT",
        "TEST_THINK_BOTTLENECK",
        "HIGH_UNCLASSIFIED",
    }
    assert any("mysterytool" in f for f in rep_bad["flags"])

    # 2. Stay quiet below thresholds
    s_ok = _session("ok", role="worker", cost_usd=4.0)
    items_ok = [
        {"type": "message", "role": "user", "created_at": 100.0},
        *_call_pair("e", "Edit", {"file_path": "/repo/src/main.py"}, 100.0, 180.0),
        *_call_pair("f", "Bash", {"command": "pytest -q"}, 180.0, 195.0),
        *_call_pair("g", "Bash", {"command": "git commit -m 'x'"}, 195.0, 200.0),
        *_call_pair("h", "schedule", {"DurationSeconds": 5}, 200.0, 205.0),
    ]
    rep_ok = activity.analyze_activities([s_ok], {"ok": items_ok})
    assert rep_ok["flags"] == []


def test_activity_flags_exact_boundary_thresholds() -> None:
    def _kinds(items: list[dict]) -> set[str]:
        s = _session("bnd", role="worker", cost_usd=1.0)
        rep = activity.analyze_activities([s], {"bnd": items})
        return {f.split(":")[0] for f in rep["flags"]}

    # 1. HIGH_OVERHEAD: exact 25% fires; 24% stays quiet
    assert "HIGH_OVERHEAD" in _kinds(
        [
            {"type": "message", "role": "user", "created_at": 0.0},
            *_call_pair("o1", "Bash", {"command": "git push origin main"}, 0.0, 25.0),
            *_call_pair("o2", "Edit", {"file_path": "/repo/src/a.py"}, 25.0, 100.0),
        ]
    )
    assert "HIGH_OVERHEAD" not in _kinds(
        [
            {"type": "message", "role": "user", "created_at": 0.0},
            *_call_pair("o1", "Bash", {"command": "git push origin main"}, 0.0, 24.0),
            *_call_pair("o2", "Edit", {"file_path": "/repo/src/a.py"}, 24.0, 100.0),
        ]
    )

    # 2. HIGH_BLOCKING_WAIT: exact 20% of (active + wait) fires; 19% stays quiet
    assert "HIGH_BLOCKING_WAIT" in _kinds(
        [
            {"type": "message", "role": "user", "created_at": 0.0},
            *_call_pair("w1", "Edit", {"file_path": "/repo/src/a.py"}, 0.0, 80.0),
            *_call_pair("w2", "schedule", {"DurationSeconds": 20}, 80.0, 100.0),
        ]
    )
    assert "HIGH_BLOCKING_WAIT" not in _kinds(
        [
            {"type": "message", "role": "user", "created_at": 0.0},
            *_call_pair("w1", "Edit", {"file_path": "/repo/src/a.py"}, 0.0, 81.0),
            *_call_pair("w2", "schedule", {"DurationSeconds": 19}, 81.0, 100.0),
        ]
    )

    # 3. TEST_THINK_BOTTLENECK: exact 25% testing fires; 24% stays quiet
    assert "TEST_THINK_BOTTLENECK" in _kinds(
        [
            {"type": "message", "role": "user", "created_at": 0.0},
            *_call_pair("t1", "Bash", {"command": "pytest -q"}, 0.0, 25.0),
            *_call_pair("t2", "Edit", {"file_path": "/repo/src/a.py"}, 25.0, 100.0),
        ]
    )
    assert "TEST_THINK_BOTTLENECK" not in _kinds(
        [
            {"type": "message", "role": "user", "created_at": 0.0},
            *_call_pair("t1", "Bash", {"command": "pytest -q"}, 0.0, 24.0),
            *_call_pair("t2", "Edit", {"file_path": "/repo/src/a.py"}, 24.0, 100.0),
        ]
    )

    # 4. HIGH_UNCLASSIFIED: exact 1/10 (10%) fires; 1/11 (~9.1%) stays quiet
    base_nine = [
        {"type": "message", "role": "user", "created_at": 0.0},
        *[
            it
            for i in range(9)
            for it in _call_pair(
                f"e{i}", "Edit", {"file_path": "/repo/src/a.py"}, float(i * 10), float((i + 1) * 10)
            )
        ],
    ]
    assert "HIGH_UNCLASSIFIED" in _kinds(
        [*base_nine, *_call_pair("u1", "Bash", {"command": "mysterytool"}, 90.0, 100.0)]
    )
    assert "HIGH_UNCLASSIFIED" not in _kinds(
        [
            *base_nine,
            *_call_pair("e9", "Edit", {"file_path": "/repo/src/a.py"}, 90.0, 100.0),
            *_call_pair("u1", "Bash", {"command": "mysterytool"}, 100.0, 110.0),
        ]
    )


def test_cli_activities_end_to_end_json_text_and_zero_js_html(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    s1 = _session("root0001", title="build #99", role="worker", pr_num=99, cost_usd=8.0)
    items_doc = {
        "items": [
            {"type": "message", "role": "user", "created_at": SINCE + 100},
            *_call_pair(
                "k1", "Bash", {"command": "uv run pytest tests/"}, SINCE + 110, SINCE + 170
            ),
            *_call_pair("k2", "Edit", {"file_path": "/repo/src/x.py"}, SINCE + 180, SINCE + 200),
        ],
        "has_more": False,
    }
    tel_doc = {
        "daily_cost": [],
        "models": [],
        "sessions": [s1],
        "scheduled_tasks": [],
        "sidebar": {"unarchived": 0, "from_scheduled_tasks": 0},
        "truncated": [],
    }

    item_calls = 0

    class FakeServer:
        def __call__(self, named: str = "") -> FakeServer:
            return self

        def call(self, method: str, path: str, **kw: object) -> dict:
            nonlocal item_calls
            if path.startswith("/v1/usage/telemetry"):
                return tel_doc
            if path.startswith("/v1/usage"):
                return {
                    "cost_today": 8.0,
                    "cost_last_7d": 8.0,
                    "cost_last_30d": 8.0,
                    "sessions": [],
                }
            if path.startswith("/v1/sessions/root0001/items"):
                item_calls += 1
                return items_doc
            raise AssertionError(f"unexpected path {path}")

    monkeypatch.setattr(telemetry, "Omnigent", FakeServer())
    monkeypatch.setattr(telemetry, "codex_rate_limits", lambda: None)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    html_out = tmp_path / "report.html"
    # Default run without --activities must not fetch items and leaves activities=None
    rc_default = telemetry.main(["--json"])
    assert rc_default == 0
    default_report = json.loads(capsys.readouterr().out)
    assert default_report["activities"] is None
    assert item_calls == 0

    # Primary --pr-num option works identically to --pr alias
    rc = telemetry.main(["--activities", "--pr-num", "99", "--html", str(html_out), "--json"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["activities"]["scope"] == "PR #99"
    assert report["activities"]["summary"]["sessions_analyzed"] == 1
    assert report["activities"]["command_sinks"][0]["cmd"] == "uv:pytest"

    rc_alias = telemetry.main(["--activities", "--pr", "99", "--json"])
    assert rc_alias == 0
    alias_report = json.loads(capsys.readouterr().out)
    assert alias_report["activities"]["scope"] == "PR #99"

    txt = telemetry.text(report)
    assert "Activities (PR #99)" in txt
    assert "Top command sinks" in txt
    assert "uv:pytest" in txt
    assert "Role x sub-activity" in txt
    assert "testing.unit | 1.2m | 70.0% | $5.60 | 105.0k | 1.4M" in txt
    assert "0.0% unclassified" in txt

    page = html_out.read_text(encoding="utf-8")
    assert "<script" not in page
    assert "Time by category" in page
    assert "<h3>Activity categories</h3>" in page
    assert "<th>uncached</th><th>cache read</th><th>calls</th>" in page
    assert (
        "<td>testing</td><td>1.2m</td><td>70.0%</td><td>$5.60</td><td>70.0%</td><td>105.0k</td><td>1.4M</td><td>1</td>"
        in page
    )
    assert "<details><summary>worker" in page
    assert "uv:pytest" in page
    assert "0.0% unclassified" in page


def test_role_drilldown_renders_all_subactivities_without_silent_cap() -> None:
    s = _session("many-subs", role="worker", cost_usd=11.0)
    calls = [
        ("Edit", {"file_path": "/repo/src/a.py"}),  # coding.edit
        ("Edit", {"file_path": "/repo/README.md"}),  # coding.docs
        ("NotebookEdit", {"notebook_path": "/repo/a.ipynb"}),  # coding.notebook
        ("Read", {"file_path": "/repo/src/a.py"}),  # exploring.read
        ("Grep", {"pattern": "foo"}),  # exploring.search
        ("Bash", {"command": "git log -n 1"}),  # exploring.inspect
        ("Bash", {"command": "mise run build"}),  # building.compile
        ("Bash", {"command": "mypy src/"}),  # building.typecheck
        ("Bash", {"command": "ruff check ."}),  # building.lint
        ("Bash", {"command": "uv sync"}),  # building.deps
        ("Bash", {"command": "pytest -q"}),  # testing.unit (11th, smallest duration)
    ]
    items: list[dict] = [{"type": "message", "role": "user", "created_at": 0.0}]
    t = 0.0
    for idx, (tool_name, args) in enumerate(calls):
        # Give earlier items slightly longer durations so testing.unit ranks 11th
        dur = 20.0 - idx
        items.extend(_call_pair(f"m{idx}", tool_name, args, t, t + dur))
        t += dur
    rep = activity.analyze_activities([s], {"many-subs": items})
    role_subs = [sub["activity"] for sub in rep["by_role"][0]["subactivities"]]
    assert len(role_subs) == 11
    assert role_subs[-1] == "testing.unit"

    txt = "\n".join(activity.render_activities_text(rep))
    role_txt = txt.split("Role x sub-activity", 1)[1]
    html_str = "\n".join(activity.render_activities_html(rep))
    role_html = html_str.split("<h3>Role drill-down</h3>", 1)[1]
    for sub_name in role_subs:
        assert sub_name in role_txt, f"{sub_name} missing from text role drill-down"
        assert sub_name in role_html, f"{sub_name} missing from HTML role drill-down"


def test_activity_telemetry_has_no_setup_specific_tool_names() -> None:
    src = (SCRIPTS / "activity_telemetry.py").read_text(encoding="utf-8")
    assert "code-mode" not in src and "code_mode" not in src and "codemode" not in src.lower()


def test_emitted_taxonomy_identifiers_match_spec_contract() -> None:
    import re

    spec_buckets = {
        "coding.edit",
        "coding.docs",
        "coding.notebook",
        "exploring.read",
        "exploring.search",
        "exploring.inspect",
        "building.compile",
        "building.typecheck",
        "building.lint",
        "building.deps",
        "testing.unit",
        "testing.e2e",
        "testing.smoke",
        "verifying.mutation",
        "verifying.gate",
        "verifying.review",
        "verifying.evidence",
        "overhead.git",
        "overhead.forge",
        "overhead.tracker",
        "overhead.orchestration",
        "overhead.env",
        "waiting.sync_poll",
        "unclassified.unknown",
    }
    src = (SCRIPTS / "activity_telemetry.py").read_text(encoding="utf-8")
    emitted = set(
        re.findall(
            r'"((?:coding|exploring|building|testing|verifying|overhead|waiting|unclassified)\.[a-z0-9_]+)"',
            src,
        )
    )
    assert emitted <= spec_buckets, f"unexpected buckets: {emitted - spec_buckets}"
    assert spec_buckets <= emitted, f"missing spec buckets: {spec_buckets - emitted}"


def test_completion_only_gaps_and_exact_pair_waits_not_double_counted() -> None:
    # 1. Completion-only non-wait long gap (>300s): counted once as idle (400s), active=0
    s_idle = _session("co-idle", role="worker", cost_usd=1.0)
    rep_idle = activity.analyze_activities(
        [s_idle],
        {
            "co-idle": [
                {"type": "message", "role": "user", "created_at": 0.0},
                *_call_pair("c1", "Bash", {"command": "pytest -q"}, 400.0, 400.0),
            ]
        },
    )
    assert rep_idle["summary"]["idle_seconds"] == pytest.approx(400.0)
    assert rep_idle["summary"]["active_seconds"] == pytest.approx(0.0)
    assert rep_idle["summary"]["blocking_wait_seconds"] == pytest.approx(0.0)

    # 2. Completion-only long blocking wait (>300s): counted once as blocking wait, NOT also idle
    s_wait = _session("co-wait", role="worker", cost_usd=1.0)
    rep_wait = activity.analyze_activities(
        [s_wait],
        {
            "co-wait": [
                {"type": "message", "role": "user", "created_at": 0.0},
                *_call_pair("w1", "schedule", {"DurationSeconds": 400}, 400.0, 400.0),
            ]
        },
    )
    assert rep_wait["summary"]["blocking_wait_seconds"] == pytest.approx(400.0)
    assert rep_wait["summary"]["idle_seconds"] == pytest.approx(0.0)

    # 3. Exact-pair blocking wait preceded by 10s of LLM work: 40s wait, 10s active LLM
    s_ex = _session("ex-wait", role="worker", cost_usd=2.0)
    rep_ex = activity.analyze_activities(
        [s_ex],
        {
            "ex-wait": [
                {"type": "message", "role": "user", "created_at": 0.0},
                *_call_pair("w2", "schedule", {"DurationSeconds": 40}, 10.0, 50.0),
            ]
        },
    )
    assert rep_ex["summary"]["blocking_wait_seconds"] == pytest.approx(40.0)
    assert rep_ex["summary"]["active_seconds"] == pytest.approx(10.0)
    assert rep_ex["summary"]["llm_seconds"] == pytest.approx(10.0)
    assert rep_ex["summary"]["tool_seconds"] == pytest.approx(0.0)
    assert rep_ex["summary"]["idle_seconds"] == pytest.approx(0.0)


def test_active_time_cost_and_token_weighting_conserves_totals() -> None:
    # 1. Equal active time (10s each) with vastly different argument lengths -> exact 50/50 split
    s_eq = _session(
        "eq-time",
        role="worker",
        cost_usd=10.0,
        input_tokens=6_000,
        output_tokens=4_000,
        cache_read_input_tokens=200_000,
    )
    items_eq = [
        {"type": "message", "role": "user", "created_at": 0.0},
        *_call_pair("a1", "Bash", {"command": "pytest"}, 0.0, 10.0),
        {"type": "message", "role": "user", "created_at": 20.0},
        *_call_pair(
            "a2",
            "Bash",
            {"command": "git push origin main " + ("# " + "x" * 4000)},
            20.0,
            30.0,
        ),
    ]
    rep_eq = activity.analyze_activities([s_eq], {"eq-time": items_eq})
    cats_eq = {c["category"]: c for c in rep_eq["categories"]}
    assert cats_eq["testing"]["cost_usd"] == pytest.approx(5.0, abs=1e-4)
    assert cats_eq["overhead"]["cost_usd"] == pytest.approx(5.0, abs=1e-4)
    assert cats_eq["testing"]["uncached_tokens"] == 5_000
    assert cats_eq["overhead"]["uncached_tokens"] == 5_000
    assert cats_eq["testing"]["cache_read_tokens"] == 100_000
    assert cats_eq["overhead"]["cache_read_tokens"] == 100_000

    # 2. Separate pure blocking-wait turn must NOT absorb or leak session cost/tokens
    s_wait = _session(
        "wait-turn",
        role="worker",
        cost_usd=10.0,
        input_tokens=6_000,
        output_tokens=4_000,
        cache_read_input_tokens=200_000,
    )
    items_wait = [
        {"type": "message", "role": "user", "created_at": 0.0},
        *_call_pair("w1", "Bash", {"command": "pytest -q"}, 0.0, 10.0),
        {"type": "message", "role": "user", "created_at": 20.0},
        *_call_pair("w2", "schedule", {"DurationSeconds": 40, "note": "x" * 2000}, 20.0, 60.0),
    ]
    rep_wait = activity.analyze_activities([s_wait], {"wait-turn": items_wait})
    cats_wait = {c["category"]: c for c in rep_wait["categories"]}
    assert sum(c["cost_usd"] for c in rep_wait["categories"]) == pytest.approx(10.0, abs=1e-4)
    assert cats_wait["testing"]["cost_usd"] == pytest.approx(10.0, abs=1e-4)
    assert cats_wait["testing"]["uncached_tokens"] == 10_000
    assert cats_wait["testing"]["cache_read_tokens"] == 200_000

    # 3. Zero-active-time session (completion-only idle gap) still conserves cost and tokens
    s_zero = _session(
        "zero-act",
        role="worker",
        cost_usd=6.0,
        input_tokens=2_000,
        output_tokens=1_000,
        cache_read_input_tokens=50_000,
    )
    items_zero = [
        {"type": "message", "role": "user", "created_at": 0.0},
        *_call_pair("z1", "Bash", {"command": "pytest -q"}, 400.0, 400.0),
    ]
    rep_zero = activity.analyze_activities([s_zero], {"zero-act": items_zero})
    assert sum(c["cost_usd"] for c in rep_zero["categories"]) == pytest.approx(6.0, abs=1e-4)
    assert sum(c["uncached_tokens"] for c in rep_zero["categories"]) == 3_000
    assert sum(c["cache_read_tokens"] for c in rep_zero["categories"]) == 50_000

    # 4. Exact wait with pre-call LLM followed by pytest in the same turn:
    # pre-wait LLM cost stays in overhead and must NOT double pytest's command-sink cost
    s_mix = _session(
        "mix-wait-test",
        role="worker",
        cost_usd=10.0,
        input_tokens=6_000,
        output_tokens=4_000,
        cache_read_input_tokens=200_000,
    )
    items_mix = [
        {"type": "message", "role": "user", "created_at": 0.0},
        *_call_pair("mw1", "schedule", {"DurationSeconds": 40}, 10.0, 50.0),
        *_call_pair("mw2", "Bash", {"command": "pytest -q"}, 50.0, 60.0),
    ]
    rep_mix = activity.analyze_activities([s_mix], {"mix-wait-test": items_mix})
    cats_mix = {c["category"]: c for c in rep_mix["categories"]}
    assert cats_mix["overhead"]["active_seconds"] == pytest.approx(10.0)
    assert cats_mix["overhead"]["cost_usd"] == pytest.approx(5.0, abs=1e-4)
    assert cats_mix["testing"]["active_seconds"] == pytest.approx(10.0)
    assert cats_mix["testing"]["cost_usd"] == pytest.approx(5.0, abs=1e-4)
    pytest_sink = next(c for c in rep_mix["command_sinks"] if c["cmd"] == "pytest")
    assert pytest_sink["active_seconds"] == pytest.approx(10.0)
    assert pytest_sink["cost_usd"] == pytest.approx(5.0, abs=1e-4)
    assert pytest_sink["uncached_tokens"] == 5_000
    assert pytest_sink["cache_read_tokens"] == 100_000


def test_infer_role_prefers_lead_markers_over_pass_substrings() -> None:
    # Regression for #3696: lead titles mentioning "pass N" / "review" / "land" must not be verifier
    assert (
        activity.infer_role(
            _session("l1", title="Project weekend: calls lane #3206 land, #3266 pass 2")
        )
        == "lead"
    )
    assert activity.infer_role(_session("l2", title="Lead: #42 pass 2 follow-up")) == "lead"
    assert activity.infer_role(_session("l3", title="Coordinator: #42 review")) == "lead"
    assert activity.infer_role(_session("l4", title="Calls lane #99 pass 3")) == "lead"
    assert activity.infer_role(_session("p1", title="PM: sprint pass 2")) == "pm"
    assert activity.infer_role(_session("l5", title="verify #42 pass 2", role="lead")) == "lead"

    # Genuine verifiers, workers, land, and interactive sessions still classify accurately
    assert activity.infer_role(_session("v1", title="pr-77 pass 1")) == "verifier"
    assert activity.infer_role(_session("v2", title="verify #42 pass 2")) == "verifier"
    assert activity.infer_role(_session("v3", title="pr182-verifier-p2")) == "verifier"
    assert activity.infer_role(_session("v4", title="security audit #10")) == "verifier"
    assert (
        activity.infer_role(_session("v5", title="verifier: calls lane #99 pass 2")) == "verifier"
    )
    assert activity.infer_role(_session("w1", title="build #42")) == "worker"
    assert activity.infer_role(_session("w2", title="s120-parser-worker")) == "worker"
    assert activity.infer_role(_session("la1", title="land #42")) == "land"
    assert activity.infer_role(_session("i1", title="quick question")) == "interactive"


def test_chronological_timeline_buckets_stage_shifts_and_renders_stacked_html() -> None:
    base = 1_800_000_000.0
    # 3 distinct 1-hour stages across a 3h span (auto-scales to 30m buckets; also test pinned 1h)
    s1 = _session(
        "tl-w1",
        title="build #10",
        role="worker",
        cost_usd=6.0,
        created_at=base,
        updated_at=base + 7200,
    )
    items_w1 = [
        # Hour 0: coding-heavy
        {"type": "message", "role": "user", "created_at": base + 60},
        *_call_pair("t1", "Edit", {"file_path": "/repo/src/a.py"}, base + 60, base + 260),
        # Hour 1: pure blocking wait turn (must still show up in timeline!)
        {"type": "message", "role": "user", "created_at": base + 3660},
        *_call_pair("t2", "schedule", {"DurationSeconds": 180}, base + 3660, base + 3840),
    ]
    s2 = _session(
        "tl-l1",
        title="lead: land #10",
        role="lead",
        cost_usd=4.0,
        created_at=base + 10800,
        updated_at=base + 11100,
    )
    items_l1 = [
        # Hour 3: overhead-heavy landing (event span = 10800s = 3h -> auto-scales to 30m)
        {"type": "message", "role": "user", "created_at": base + 10860},
        *_call_pair("t3", "Bash", {"command": "gh pr merge 10"}, base + 10860, base + 11060),
    ]

    rep = activity.analyze_activities(
        [s1, s2],
        {"tl-w1": items_w1, "tl-l1": items_l1},
        bucket_seconds=3600,
    )
    tl = rep["timeline"]
    assert tl["bucket_seconds"] == 3600
    assert len(tl["buckets"]) == 3
    assert tl["buckets"][0]["dominant_category"] == "coding"
    assert tl["buckets"][0]["categories"]["coding"]["share"] == pytest.approx(1.0)
    assert tl["buckets"][1]["dominant_category"] == "waiting"
    assert tl["buckets"][1]["blocking_wait_seconds"] == pytest.approx(180.0)
    assert tl["buckets"][1]["categories"]["waiting"]["share"] == pytest.approx(1.0)
    assert tl["buckets"][2]["dominant_category"] == "overhead"
    assert tl["buckets"][2]["categories"]["overhead"]["share"] == pytest.approx(1.0)

    # Auto-scaled bucket selection adapts to span without explicit bucket_seconds
    rep_auto = activity.analyze_activities([s1, s2], {"tl-w1": items_w1, "tl-l1": items_l1})
    assert rep_auto["timeline"]["bucket_seconds"] == 1800

    txt = "\n".join(activity.render_activities_text(rep))
    assert "Chronological timeline (bucket 1.00h)" in txt
    assert "window (UTC) | active | wait | calls | cost | coding" in txt

    html_str = "\n".join(activity.render_activities_html(rep))
    assert "<script" not in html_str
    assert "Chronological timeline (bucket 1.00h)" in html_str
    assert "<div class=stack>" in html_str
    assert "Timeline mix by window" in html_str


def test_time_to_first_code_and_chronological_session_summary_table() -> None:
    base = 1_800_000_000.0
    # Pass out of chronological order to verify sorting by created_at
    s_late = _session(
        "sess-late",
        title="pr-55 pass 2-r1",
        role="verifier",
        cost_usd=1.5,
        input_tokens=10_000,
        output_tokens=5_000,
        cache_read_input_tokens=500_000,
        created_at=base + 1000,
        updated_at=base + 1400,
    )
    items_late = [
        {"type": "message", "role": "user", "created_at": base + 1000},
        *_call_pair("v1", "Bash", {"command": "pytest -q"}, base + 1010, base + 1060),
        {"type": "error", "created_at": base + 1070, "message": "transient error"},
    ]
    s_early = _session(
        "sess-early",
        title="build #55",
        role="worker",
        cost_usd=5.0,
        input_tokens=50_000,
        output_tokens=20_000,
        cache_read_input_tokens=1_500_000,
        created_at=base,
        updated_at=base + 500,
    )
    items_early = [
        {"type": "message", "role": "user", "created_at": base},
        *_call_pair("r1", "Read", {"file_path": "/repo/src/a.py"}, base + 10, base + 20),
        # First coding.edit at +120s, followed by a later coding.edit at +420s (TTFC must stay +120s)
        *_call_pair("e1", "Edit", {"file_path": "/repo/src/a.py"}, base + 120, base + 160),
        *_call_pair("e1b", "Edit", {"file_path": "/repo/src/a.py"}, base + 420, base + 440),
    ]
    s_mid = _session(
        "sess-mid",
        title="fix #55",
        role="worker",
        cost_usd=3.0,
        created_at=base + 400,
        updated_at=base + 1100,
    )
    items_mid = [
        {"type": "message", "role": "user", "created_at": base + 400},
        # Docs edit does NOT count as coding.edit
        *_call_pair("d1", "Edit", {"file_path": "/repo/README.md"}, base + 450, base + 460),
        # First coding.edit at +600s after s_mid created_at, plus a later edit at +680s
        *_call_pair("e2", "Edit", {"file_path": "/repo/src/b.py"}, base + 1000, base + 1050),
        *_call_pair("e2b", "Edit", {"file_path": "/repo/src/b.py"}, base + 1080, base + 1090),
    ]

    rep = activity.analyze_activities(
        [s_late, s_mid, s_early],
        {"sess-late": items_late, "sess-mid": items_mid, "sess-early": items_early},
    )
    rows = rep["sessions"]
    assert [r["id"] for r in rows] == ["sess-early", "sess-mid", "sess-late"]
    assert rows[0]["time_to_first_code_seconds"] == pytest.approx(120.0)
    assert rows[1]["time_to_first_code_seconds"] == pytest.approx(600.0)
    assert rows[2]["time_to_first_code_seconds"] is None
    assert rows[2]["pass_num"] == 2
    assert rows[2]["retry_count"] == 2  # -r1 + 1 error item

    assert rep["summary"]["sessions_with_code"] == 2
    assert rep["summary"]["median_time_to_first_code_seconds"] == pytest.approx(360.0)
    assert rep["summary"]["epic_time_to_first_code_seconds"] == pytest.approx(120.0)

    txt = "\n".join(activity.render_activities_text(rep))
    assert "Per-session summary (3 sessions, chronological)" in txt
    assert "Median 1st code 6.0m" in txt
    assert "p2/r2" in txt

    html_str = "\n".join(activity.render_activities_html(rep))
    assert "Per-session summary (3 sessions)" in html_str
    assert "Median 1st code" in html_str


def test_significant_idle_gap_breakdown_consumes_structured_wait_kind_and_infers_fallback() -> None:
    base = 1_800_000_000.0
    s1 = _session(
        "gap-lead",
        title="lead: epic #20",
        role="lead",
        cost_usd=2.0,
        created_at=base,
        updated_at=base + 12_000,
    )
    items = [
        {"type": "message", "role": "user", "created_at": base, "content": "Start work"},
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 30,
            "content": "STILL WORKING: waiting on host build lock /tmp/build.lock",
        },
        # Gap 1: 600s (10m) — idle (>300s) but below 15m threshold -> NOT in idle_gaps
        {"type": "message", "role": "user", "created_at": base + 630, "content": "ping"},
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 660,
            "content": "STILL WORKING: waiting on host build lock /tmp/build.lock",
        },
        # Gap 2: 1800s (30m) inferred host_lock
        {
            "type": "message",
            "role": "user",
            "created_at": base + 2460,
            "content": "Build lock released, continue",
        },
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 2500,
            "content": "Running checks",
            "wait_kind": "child_session",
            "wait_target": "verifier-abc123",
        },
        # Gap 3: 1200s (20m) structured wait_kind overrides text
        {
            "type": "message",
            "role": "user",
            "created_at": base + 3700,
            "content": "continue",
            "wake_trigger": "child_completed:verifier-abc123",
        },
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 3720,
            "content": "Hit usage limit, resets 06:00 UTC",
        },
        # Gap 4: 3600s (60m) inferred quota_wall
        {
            "type": "message",
            "role": "user",
            "created_at": base + 7320,
            "content": "Supervisor: usage limit lifted, resumed",
        },
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 7350,
            "content": "Checking status",
        },
        # Gap 5: 1500s (25m) inferred silent_stall via supervisor nudge
        {
            "type": "message",
            "role": "user",
            "created_at": base + 8850,
            "content": "Supervisor: your turn ended with no ending and no named wait. Resume line sent.",
        },
        *_call_pair("k1", "Edit", {"file_path": "/repo/src/x.py"}, base + 8860, base + 8880),
    ]

    rep = activity.analyze_activities([s1], {"gap-lead": items})
    gaps = rep["idle_gaps"]
    assert len(gaps) == 4  # 10m gap excluded; 30m, 20m, 60m, 25m included
    assert [g["wait_kind"] for g in gaps] == [
        "host_lock",
        "child_session",
        "quota_wall",
        "silent_stall",
    ]
    assert gaps[0]["wait_kind_source"] == "inferred"
    assert gaps[1]["wait_kind_source"] == "structured"
    assert gaps[1]["wait_target"] == "verifier-abc123"
    assert gaps[1]["wake_trigger"] == "child_completed:verifier-abc123"
    assert rep["summary"]["significant_idle_gap_count"] == 4
    assert rep["summary"]["significant_idle_gap_seconds"] == pytest.approx(8100.0)

    by_kind = {r["wait_kind"]: r for r in rep["idle_gap_summary"]}
    assert by_kind["quota_wall"]["total_seconds"] == pytest.approx(3600.0)
    assert sum(r["share"] for r in rep["idle_gap_summary"]) == pytest.approx(1.0, abs=1e-3)

    txt = "\n".join(activity.render_activities_text(rep))
    assert "Idle gaps >= 15m (4 gaps)" in txt
    assert "child_session [server]" in txt
    assert "quota_wall" in txt

    html_str = "\n".join(activity.render_activities_html(rep))
    assert "Idle-gap breakdown (&gt;= 15m)" in html_str or "Idle-gap breakdown (>= 15m)" in html_str
    assert "child_session [server]" in html_str


def test_per_turn_usage_snapshots_and_usage_timeline_replace_proration_and_plot_context_growth() -> (
    None
):
    base = 1_800_000_000.0
    # Session 1: item-embedded per-turn usage.
    # Both turns take identical 10s active time, but turn 1 (exploring) costs $1 / 100k ctx
    # and turn 2 (coding) costs $9 / 900k ctx. Must attribute $1 vs $9 (not $5 / $5 proration)!
    s_items = _session(
        "tu-items",
        title="build #88",
        role="worker",
        cost_usd=10.0,
        input_tokens=100_000,
        output_tokens=20_000,
        cache_read_input_tokens=900_000,
        created_at=base,
        updated_at=base + 100,
    )
    items_1 = [
        {"type": "message", "role": "user", "created_at": base},
        *_call_pair("a1", "Read", {"file_path": "/repo/src/a.py"}, base, base + 10),
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 10,
            "content": "Read file",
            "usage": {
                "input_tokens": 10_000,
                "output_tokens": 2_000,
                "cache_read_input_tokens": 90_000,
                "cost_usd": 1.0,
                "context_tokens": 100_000,
            },
        },
        {"type": "message", "role": "user", "created_at": base + 20},
        *_call_pair("a2", "Edit", {"file_path": "/repo/src/a.py"}, base + 20, base + 30),
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 30,
            "content": "Edited file",
            "usage": {
                "input_tokens": 90_000,
                "output_tokens": 18_000,
                "cache_read_input_tokens": 810_000,
                "cost_usd": 9.0,
                "context_tokens": 900_000,
            },
        },
    ]

    # Session 2: external usage_timeline (30 turns -> downsampled in HTML to <= MAX_CONTEXT_BARS)
    s_ext = _session(
        "tu-ext",
        title="lead: long lane",
        role="lead",
        cost_usd=3.0,
        input_tokens=30_000,
        output_tokens=30_000,
        cache_read_input_tokens=3_000_000,
        created_at=base + 200,
        updated_at=base + 500,
    )
    items_2: list[dict] = []
    ext_tl: list[dict] = []
    for i in range(1, 31):
        t0 = base + 200 + i * 5
        items_2.append({"type": "message", "role": "user", "created_at": t0})
        items_2.extend(_call_pair(f"l{i}", "Bash", {"command": "git status"}, t0, t0 + 2))
        ext_tl.append(
            {
                "turn_index": i,
                "input_tokens": 1_000,
                "output_tokens": 1_000,
                "cache_read_input_tokens": i * 10_000,
                "cost_usd": 0.1,
                "context_tokens": i * 10_000,
            }
        )

    rep = activity.analyze_activities(
        [s_items, s_ext],
        {"tu-items": items_1, "tu-ext": items_2},
        usage_timeline_by_sid={"tu-ext": ext_tl},
    )
    cats = {c["category"]: c for c in rep["categories"]}
    assert cats["exploring"]["cost_usd"] == pytest.approx(1.0, abs=1e-4)
    assert cats["coding"]["cost_usd"] == pytest.approx(9.0, abs=1e-4)
    assert cats["coding"]["cache_read_tokens"] == 810_000
    assert cats["exploring"]["cache_read_tokens"] == 90_000
    assert rep["coverage"]["per_turn_usage_sessions"] == 2

    tu = rep["turn_usage"]
    assert tu["sessions_with_per_turn_usage"] == 2
    by_sid = {u["session_id"]: u for u in tu["sessions"]}
    assert by_sid["tu-items"]["start_context_tokens"] == 100_000
    assert by_sid["tu-items"]["peak_context_tokens"] == 900_000
    assert by_sid["tu-ext"]["turns_recorded"] == 30
    assert by_sid["tu-ext"]["peak_context_tokens"] == 300_000

    txt = "\n".join(activity.render_activities_text(rep))
    assert "Per-turn usage & context growth (2 sessions)" in txt
    assert "per-turn usage on 2/2 sessions" in txt

    html_str = "\n".join(activity.render_activities_html(rep))
    assert "<script" not in html_str
    assert "Per-turn usage &amp; context growth (2 sessions)" in html_str
    assert "class=ctx-chart" in html_str
    # 30-turn session downsampled to MAX_CONTEXT_BARS bars in HTML while keeping T1 and T30
    assert len(activity._downsample_points(by_sid["tu-ext"]["points"])) == activity.MAX_CONTEXT_BARS
    assert "<span>T30</span>" in html_str


def test_fetch_usage_timelines_only_queries_advertising_sessions() -> None:
    queried: list[str] = []

    class FakeClient:
        def call(self, method: str, path: str, **kw: object) -> dict:
            queried.append(path)
            return {
                "turns": [
                    {
                        "turn_index": 1,
                        "input_tokens": 500,
                        "output_tokens": 100,
                        "cost_usd": 0.05,
                        "context_tokens": 500,
                    }
                ]
            }

    s_plain = _session("plain", title="worker")
    s_adv = {**_session("adv", title="worker"), "has_usage_timeline": True}
    s_emb = {
        **_session("emb", title="worker"),
        "usage_timeline": [{"turn_index": 1, "cost_usd": 0.2, "context_tokens": 1000}],
    }
    got = activity.fetch_usage_timelines(FakeClient(), [s_plain, s_adv, s_emb])
    assert queried == ["/v1/sessions/adv/usage-timeline"]
    assert set(got) == {"adv", "emb"}


def test_infer_wait_kind_distinguishes_all_idle_causes_and_cli_bucket_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert activity._infer_wait_kind("Runner went away", "runner_relaunched") == "runner_offline"
    assert activity._infer_wait_kind("STILL WORKING: waiting on Mergify queue", "") == "ci_queue"
    assert (
        activity._infer_wait_kind("STILL WORKING: waiting on verifier pass 1", "")
        == "child_session"
    )
    assert activity._infer_wait_kind("USER NEEDED: pick option", "[answer to q1] A") == "user_or_pm"
    assert activity._infer_wait_kind("", "") == "unknown"

    with pytest.raises(SystemExit):
        telemetry.main(["--activities", "--timeline-bucket-minutes", "0"])

    # Verify --timeline-bucket-minutes wires through main() into timeline.bucket_seconds
    s1 = _session("cli-tl", title="build #12", role="worker", cost_usd=1.0)
    items_doc = {
        "items": [
            {"type": "message", "role": "user", "created_at": SINCE + 100},
            *_call_pair("c1", "Edit", {"file_path": "/repo/src/a.py"}, SINCE + 110, SINCE + 170),
        ],
        "has_more": False,
    }
    tel_doc = {
        "daily_cost": [],
        "models": [],
        "sessions": [s1],
        "scheduled_tasks": [],
        "sidebar": {"unarchived": 0, "from_scheduled_tasks": 0},
        "truncated": [],
    }

    class FakeServer:
        def __call__(self, named: str = "") -> FakeServer:
            return self

        def call(self, method: str, path: str, **kw: object) -> dict:
            if path.startswith("/v1/usage/telemetry"):
                return tel_doc
            if path.startswith("/v1/usage"):
                return {
                    "cost_today": 1.0,
                    "cost_last_7d": 1.0,
                    "cost_last_30d": 1.0,
                    "sessions": [],
                }
            if path.startswith("/v1/sessions/cli-tl/items"):
                return items_doc
            raise AssertionError(f"unexpected path {path}")

    monkeypatch.setattr(telemetry, "Omnigent", FakeServer())
    monkeypatch.setattr(telemetry, "codex_rate_limits", lambda: None)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    rc = telemetry.main(["--activities", "--timeline-bucket-minutes", "30", "--json"])
    assert rc == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["activities"]["timeline"]["bucket_seconds"] == 1800


def test_idle_gap_exact_900s_boundary_and_intra_turn_unknown_classification() -> None:
    base = 1_800_000_000.0
    s1 = _session("gap-edge", title="worker #99", role="worker", cost_usd=1.0, created_at=base)
    items = [
        {"type": "message", "role": "user", "created_at": base, "content": "start"},
        {"type": "message", "role": "assistant", "created_at": base + 10, "content": "ok"},
        # 899s between-turn gap: just below 900s threshold -> NOT recorded
        {"type": "message", "role": "user", "created_at": base + 909, "content": "next step"},
        {"type": "message", "role": "assistant", "created_at": base + 920, "content": "working"},
        # Exact 900s between-turn gap woken by plain user message -> recorded as user_or_pm
        {
            "type": "message",
            "role": "user",
            "created_at": base + 1820,
            "content": "please continue",
        },
        *_call_pair("r1", "Read", {"file_path": "/repo/a.py"}, base + 1825, base + 1830),
        # Intra-turn 1200s gap between two agent tool calls -> must be unknown, NOT user_or_pm
        *_call_pair("r2", "Read", {"file_path": "/repo/b.py"}, base + 3030, base + 3035),
    ]
    rep = activity.analyze_activities([s1], {"gap-edge": items})
    gaps = rep["idle_gaps"]
    assert len(gaps) == 2
    assert gaps[0]["kind"] == "between_turns"
    assert gaps[0]["duration_seconds"] == pytest.approx(900.0)
    assert gaps[0]["wait_kind"] == "user_or_pm"
    assert gaps[1]["kind"] == "intra_turn"
    assert gaps[1]["duration_seconds"] == pytest.approx(1200.0)
    assert gaps[1]["wait_kind"] == "unknown"


def test_per_turn_token_only_and_partial_snapshots_conserve_session_cost() -> None:
    base = 1_800_000_000.0
    # 1. Token-only snapshots (no cost_usd field): must allocate session cost by token share
    s_tok = _session(
        "tok-only",
        title="build #70",
        role="worker",
        cost_usd=10.0,
        input_tokens=10_000,
        output_tokens=0,
        cache_read_input_tokens=90_000,
        created_at=base,
        updated_at=base + 100,
    )
    items_tok = [
        {"type": "message", "role": "user", "created_at": base},
        *_call_pair("t1", "Read", {"file_path": "/repo/src/a.py"}, base, base + 10),
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 10,
            "usage": {"input_tokens": 2_000, "output_tokens": 0, "cache_read_input_tokens": 18_000},
        },
        {"type": "message", "role": "user", "created_at": base + 20},
        *_call_pair("t2", "Edit", {"file_path": "/repo/src/a.py"}, base + 20, base + 30),
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 30,
            "usage": {"input_tokens": 8_000, "output_tokens": 0, "cache_read_input_tokens": 72_000},
        },
    ]
    rep_tok = activity.analyze_activities([s_tok], {"tok-only": items_tok})
    cats_tok = {c["category"]: c for c in rep_tok["categories"]}
    assert sum(c["cost_usd"] for c in rep_tok["categories"]) == pytest.approx(10.0, abs=1e-4)
    assert sum(b["cost_usd"] for b in rep_tok["timeline"]["buckets"]) == pytest.approx(
        10.0, abs=1e-4
    )
    assert cats_tok["exploring"]["cost_usd"] == pytest.approx(2.0, abs=1e-4)
    assert cats_tok["coding"]["cost_usd"] == pytest.approx(8.0, abs=1e-4)

    # 2. Partial snapshots: turn 1 has explicit cost_usd=$2, turn 2 has no snapshot -> $8 remainder
    s_part = _session(
        "partial-snap",
        title="build #71",
        role="worker",
        cost_usd=10.0,
        input_tokens=50_000,
        output_tokens=10_000,
        cache_read_input_tokens=100_000,
        created_at=base + 200,
        updated_at=base + 300,
    )
    items_part = [
        {"type": "message", "role": "user", "created_at": base + 200},
        *_call_pair("p1", "Read", {"file_path": "/repo/src/a.py"}, base + 200, base + 210),
        {
            "type": "message",
            "role": "assistant",
            "created_at": base + 210,
            "usage": {
                "input_tokens": 10_000,
                "output_tokens": 2_000,
                "cache_read_input_tokens": 20_000,
                "cost_usd": 2.0,
            },
        },
        {"type": "message", "role": "user", "created_at": base + 220},
        *_call_pair("p2", "Edit", {"file_path": "/repo/src/a.py"}, base + 220, base + 230),
    ]
    rep_part = activity.analyze_activities([s_part], {"partial-snap": items_part})
    cats_part = {c["category"]: c for c in rep_part["categories"]}
    assert sum(c["cost_usd"] for c in rep_part["categories"]) == pytest.approx(10.0, abs=1e-4)
    assert cats_part["exploring"]["cost_usd"] == pytest.approx(2.0, abs=1e-4)
    assert cats_part["coding"]["cost_usd"] == pytest.approx(8.0, abs=1e-4)


def test_choose_bucket_seconds_tiers_and_positional_usage_timeline_alignment() -> None:
    # All auto-bucket width tiers from 15m up to 24h
    assert activity._choose_bucket_seconds(3600) == 900  # <= 2h -> 15m
    assert activity._choose_bucket_seconds(2 * 3600) == 900
    assert activity._choose_bucket_seconds(3 * 3600) == 1800  # <= 6h -> 30m
    assert activity._choose_bucket_seconds(12 * 3600) == 3600  # <= 18h -> 1h
    assert activity._choose_bucket_seconds(36 * 3600) == 7200  # <= 48h -> 2h
    assert activity._choose_bucket_seconds(72 * 3600) == 14400  # <= 96h -> 4h
    assert activity._choose_bucket_seconds(5 * 86400) == 21600  # <= 7d -> 6h
    assert activity._choose_bucket_seconds(10 * 86400) == 86400  # > 7d -> 24h

    # Positional fallback when usage_timeline rows omit turn_index / turn
    turns: list[dict] = [{"usage_snapshot": None}, {"usage_snapshot": None}]
    activity._align_usage_timeline(
        turns,
        [
            {"input_tokens": 100, "output_tokens": 50, "cost_usd": 0.25},
            {"input_tokens": 200, "output_tokens": 100, "cost_usd": 0.75},
        ],
    )
    assert turns[0]["usage_snapshot"] is not None
    assert turns[0]["usage_snapshot"]["cost_usd"] == pytest.approx(0.25)
    assert turns[1]["usage_snapshot"] is not None
    assert turns[1]["usage_snapshot"]["cost_usd"] == pytest.approx(0.75)
