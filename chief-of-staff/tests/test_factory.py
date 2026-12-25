"""factory.py: the Factory Dashboard reads its repos, server and private words from the setup's values (#3238)."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts" / "factory.py"
)


def run(*args: str, home: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *([f"--home={home}"] if home else []), *args],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"]},
    )


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch):
    sys.path.insert(0, str(SCRIPT.parent))
    import factory as module

    monkeypatch.delenv("RUNNER_SERVER_URL", raising=False)
    return module


def values(tmp_path: Path, text: str):
    import cos_values

    (tmp_path / "cos.yml").write_text(text)
    return cos_values.load(home=tmp_path)


def test_the_self_check_passes() -> None:
    done = run("--check")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    "text",
    [
        "dashboard:\n  port: 9999\n",
        "server: https://a.invalid\n",
        "dashboard:\n  repos: {o/r: r}\n",
    ],
)
def test_a_setup_without_repos_or_server_is_told_which_keys_to_set(
    tmp_path: Path, text: str
) -> None:
    (tmp_path / "cos.yml").write_text(text)
    done = run("--once", home=tmp_path)
    assert done.returncode == 1
    assert "`server` and `dashboard.repos`" in done.stderr


def test_a_bad_values_file_named_by_file_is_one_error_line(tmp_path: Path) -> None:
    bad = tmp_path / "elsewhere.yml"
    bad.write_text("dashboard:\n  reposs: {o/r: r}\n")
    done = run("--once", "--file", str(bad), home=tmp_path)
    assert done.returncode == 1
    assert done.stderr.startswith("error: ") and "dashboard.reposs" in done.stderr
    assert "Traceback" not in done.stderr


def test_it_serves_on_127_0_0_1_unless_the_setup_says_otherwise(tmp_path: Path, factory) -> None:
    assert factory.address(values(tmp_path, "")) == ("127.0.0.1", 8765)
    assert factory.address(values(tmp_path, "dashboard:\n  bind: 100.64.0.1\n  port: 9000\n")) == (
        "100.64.0.1",
        9000,
    )


def test_no_prometheus_means_no_call_and_no_panel(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def urlopen(*_: object, **__: object) -> None:
        raise AssertionError("Prometheus called with none configured")

    monkeypatch.setattr(factory.urllib.request, "urlopen", urlopen)
    factory.configure(values(tmp_path, "server: https://a.invalid\n"))
    assert factory.spend() is None and factory.PROM is None

    class Og:
        def call(self, method: str, path: str) -> dict:
            return {"data": []} if path.startswith("/v1/sessions") else {"hosts": []}

    monkeypatch.setattr(factory, "gh_repo", lambda full: {})
    assert (
        factory.collect(Og(), str, {}, 0)["prometheus"] is False
    )  # the page reads this to leave the panel out
    assert "d.prometheus === false) return h" in (SCRIPT.parent / "factory.html").read_text()
    factory.configure(values(tmp_path, "dashboard:\n  prometheus: http://prom.invalid/api/v1/\n"))
    monkeypatch.setattr(factory, "spend", lambda: None)
    assert factory.collect(Og(), str, {}, 0)["prometheus"] is True


@pytest.mark.parametrize(
    ("text", "addr"),
    [("", ("127.0.0.1", 8765)), ("  bind: 100.64.0.1\n  port: 9000\n", ("100.64.0.1", 9000))],
)
def test_the_server_listens_where_the_setup_says(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch, text: str, addr: tuple
) -> None:
    import types

    (tmp_path / "cos.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n" + text
    )
    monkeypatch.setitem(sys.modules, "cos_page", types.ModuleType("cos_page"))
    monkeypatch.setattr(
        factory.threading, "Thread", lambda **_: types.SimpleNamespace(start=lambda: None)
    )
    seen = []

    class Server:
        def __init__(self, where: tuple, _handler: object) -> None:
            seen.append(where)

        def serve_forever(self) -> None:
            pass

    monkeypatch.setattr(factory, "ThreadingHTTPServer", Server)
    factory.main(["--home", str(tmp_path)])
    assert seen == [addr]


def test_no_redact_words_leave_titles_as_they_are(tmp_path: Path, factory) -> None:
    factory.configure(values(tmp_path, ""))
    assert factory.clean("plan the work") == "plan the work"


def test_without_server_the_sessions_own_server_is_used(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RUNNER_SERVER_URL", "https://own.invalid/")
    factory.configure(values(tmp_path, ""))
    assert factory.LINK == "https://own.invalid/c/"


def test_a_missing_omnigent_skill_stops_the_start_with_its_message(tmp_path: Path) -> None:
    import shutil

    (tmp_path / "cos.yml").write_text(
        "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n  port: 1\n"
    )
    # an install of the chief of staff alone: its tree holds no omnigent-agents skill, nor does the empty home's cache
    scripts = tmp_path / "project/.agents/skills/chief-of-staff/scripts"
    shutil.copytree(SCRIPT.parent, scripts, ignore=shutil.ignore_patterns("__pycache__"))
    (scripts.parent / "SKILL.md").write_text("x")
    done = subprocess.run(
        [sys.executable, "-B", str(scripts / SCRIPT.name), f"--home={tmp_path}"],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home")},
    )
    assert done.returncode == 1 and "omnigent-agents" in done.stderr, done.stderr


def test_configure_reads_every_dashboard_key(tmp_path: Path, factory) -> None:
    import cos_values

    (tmp_path / "cos.yml").write_text(
        "server: https://agents.example.invalid/\nboard: b/board.md\n"
        "dashboard:\n  repos: {o/r: r}\n  aliases: {old: r}\n  projects: {p1: r}\n"
        "  redact: [plan\\w*]\n  prometheus: http://prom.invalid/api/v1/\n"
    )
    factory.configure(cos_values.load(home=tmp_path))
    assert factory.LINK == "https://agents.example.invalid/c/"
    assert factory.BOARD == tmp_path.resolve() / "b" / "board.md"
    assert (factory.REPOS, factory.ALIASES, factory.PROJECTS) == (
        {"o/r": "r"},
        {"old": "r"},
        {"p1": "r"},
    )
    assert factory.PROM == "http://prom.invalid/api/v1"  # the trailing slash is dropped
    assert factory.clean("planB ok") == "[private] ok"
    assert (
        factory.repo_of({"project_id": "p1"}) == "r"
        and factory.repo_of({"workspace": "/w/old-wt"}) == "r"
    )


def test_spend_reads_cost_burn_breaker_and_prs_from_prometheus(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import json
    import urllib.parse

    factory.configure(
        values(
            tmp_path,
            "dashboard:\n  repos: {o/r: r}\n  aliases: {o/old: o/r}\n  prometheus: http://p.invalid/api/v1\n",
        )
    )
    attrs = {
        "omnigent_harness": "acp",
        "model": "m1",
        "omnigent_host_name": "h1",
        "omnigent_project_name": "P",
        "omnigent_role": "lead",
    }
    answers = {
        "omnigent_usage_cost_USD_total[24h]": [(attrs, 2.0)],
        "omnigent_usage_tokens_total[24h]": [(attrs, 1000.0)],
        "omnigent_role)(increase(omnigent_usage_cost_USD_total[7d]))": [(attrs, 9.0)],
        "rate(omnigent_usage_cost_USD_total[15m])": [({"omnigent_harness": "acp"}, 0.1)],
        "rate(omnigent_usage_tokens_total[15m])": [({"omnigent_harness": "acp"}, 50.0)],
        'cost_per_minute_USD_per_min{scope="user"}': [({"omnigent_harness": "all"}, 0.5)],
        'token_mode="weighted"': [({"omnigent_harness": "all"}, 900.0)],
        'token_mode="raw"': [({"omnigent_harness": "all"}, 4000.0)],
        'max by (omnigent_harness)(omnigent_burn_rate_cost_per_minute_USD_per_min{scope="session"})': [
            ({"omnigent_harness": "all"}, 0.2)
        ],
        "by (omnigent_pr)(increase(omnigent_usage_cost_USD_total[7d])) > 0": [
            ({"omnigent_pr": "o/r#5,o/old#6,o/r#7,o/tr"}, 3.0)
        ],
        "circuit_breaker_events_total": [
            ({"action": "warn", "scope": "user", "signal": "raw_tokens"}, 2.0)
        ],
        "rate_limit_used_percent": [
            ({"omnigent_harness": "codex", "window": "weekly", "job": "x"}, 41.26)
        ],
    }

    def urlopen(url: str, timeout: int) -> io.BytesIO:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["query"][0]
        hit = [v for k, v in answers.items() if k in q]
        assert len(hit) == 1, q
        result = [{"metric": m, "value": [0, str(v)]} for m, v in hit[0]]
        return io.BytesIO(json.dumps({"data": {"result": result}}).encode())

    monkeypatch.setattr(factory.urllib.request, "urlopen", urlopen)
    s = factory.spend()
    assert s["rows"] == [
        {
            "harness": "acp",
            "model": "m1",
            "host": "h1",
            "project": "P",
            "role": "lead",
            "cost": 2.0,
            "tokens": 1000.0,
            "cost7d": 9.0,
        }
    ]
    assert s["burn"] == [
        {"harness": "acp", "usd_min": 0.1, "tok_min": 50.0},
        {
            "harness": "all",
            "usd_min": 0.5,
            "tok_min": 900.0,
            "raw_min": 4000.0,
            "top_session_usd_min": 0.2,
        },
    ]
    assert s["prs"] == {
        "o/r#5": 1.0,
        "o/r#6": 1.0,
        "o/r#7": 1.0,
    }  # split evenly; alias folded; cut-off ref dropped
    assert s["events"] == [{"action": "warn", "scope": "user", "signal": "raw_tokens", "n": 2}]
    assert s["limits"] == [
        {"labels": {"omnigent_harness": "codex", "window": "weekly"}, "used": 41.3}
    ]


def test_sessions_carry_their_parent_and_items_and_ended_ones_mark_orphans(
    tmp_path: Path, factory
) -> None:
    factory.configure(
        values(tmp_path, "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n")
    )
    lead, worker, gone = "a" * 32, "b" * 32, "c" * 32
    live = [
        {"id": lead, "labels": {}, "title": "lead", "status": "idle"},
        {
            "id": worker,
            "labels": {"omni.created_by": lead, "omni.pr": "o/r#5"},
            "title": "w",
            "status": "idle",
        },
    ]
    ended = [
        {
            "id": gone,
            "archived": True,
            "labels": {"omni.role": "verifier", "omni.pr": "o/r#6", "omni.created_by": lead},
            "title": "v",
        }
    ]

    class Og:
        def call(self, method: str, path: str) -> dict:
            if path.startswith("/v1/sessions"):
                return {"data": live + ended if "include_archived=true" in path else live}
            return {"hosts": []}

    rows, _, by_pr, _ = factory.collect_omnigent(Og(), str, 0)
    assert [(r["id"], r["parent"], r["items"]) for r in rows] == [
        (lead, None, []),
        (worker, lead, ["o/r#5"]),
    ]
    assert [(s["id"], s["status"]) for s in by_pr[("o/r", 6)]] == [(gone, "archived")]
    assert [s["id"] for s in by_pr[("team", lead)]] == [
        lead,
        worker,
        gone,
    ]  # an ended verifier stays in its lead's tree
    assert factory.claim(by_pr[("o/r", 5)]) == "claimed"
    assert factory.claim(by_pr[("o/r", 6)]) == "orphaned"
    assert factory.claim([]) == "unclaimed"


def test_an_issue_is_held_by_the_sessions_on_its_open_prs(tmp_path: Path, factory) -> None:
    factory.configure(
        values(tmp_path, "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n")
    )
    issue = lambda n, prs=(): {
        "number": n,
        "title": "t",
        "url": "u",
        "updatedAt": None,
        "labels": {"nodes": [{"name": "approved:spec"}]},
        "parent": None,
        "subIssuesSummary": {"total": 0, "completed": 0},
        "closedByPullRequestsReferences": {"nodes": [{"number": p} for p in prs]},
    }
    pr = {
        "number": 5,
        "title": "t",
        "url": "u",
        "isDraft": True,
        "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": None,
        "reviewDecision": None,
        "labels": {"nodes": []},
        "closingIssuesReferences": {"nodes": [{"number": 1}]},
        "commits": {"nodes": []},
        "comments": {"nodes": []},
    }
    r = {
        "open": {"nodes": [pr]},
        "issues": {"nodes": [issue(1, [5]), issue(2)]},
        "merged": {"nodes": []},
        "refs": {"nodes": []},
    }
    held = [{"id": "w", "link": "l", "role": "worker", "status": "idle", "title": "w"}]
    shaped = factory.shape_repo("o/r", r, {("o/r", 5): held}, 0)
    assert shaped["prs"][0]["claim"] == "claimed"
    got = {i["number"]: (i["claim"], [s["id"] for s in i["sessions"]]) for i in shaped["issues"]}
    assert got == {1: ("claimed", ["w"]), 2: ("unclaimed", [])}


def test_limits_reads_breaker_and_usage_and_keeps_the_last_good_one(
    factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(factory.STATE, "usage", {"cost_today": 1.0})
    breaker = {"mode": "audit", "trips": []}

    class Og:
        def call(self, method: str, path: str) -> dict:
            if path == "/v1/usage":
                raise OSError("usage down")
            return breaker

    errors: dict = {}
    assert factory.limits(Og(), errors) == {"breaker": breaker, "usage": {"cost_today": 1.0}}
    assert errors == {"usage": "usage down"}

    class Ok:
        def call(self, method: str, path: str) -> dict:
            return (
                {"cost_today": 3.14159, "cost_last_7d": None, "x": 1}
                if path == "/v1/usage"
                else breaker
            )

    assert factory.limits(Ok(), {})["usage"] == {
        "cost_today": 3.14,
        "cost_last_7d": 0,
        "cost_last_30d": 0,
    }


def test_each_pr_carries_its_cost(tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch) -> None:
    factory.configure(
        values(tmp_path, "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n")
    )
    monkeypatch.setattr(factory, "collect_omnigent", lambda og, asks, now: ([], [], {}, []))
    monkeypatch.setattr(factory, "limits", lambda og, errors: {"breaker": None, "usage": None})
    monkeypatch.setattr(factory, "spend", lambda: {"prs": {"o/r#5": 2.5}})
    monkeypatch.setattr(factory, "gh_repo", lambda full: "raw")
    monkeypatch.setattr(
        factory,
        "shape_repo",
        lambda full, r, by_pr, now: {"full": full, "prs": [{"number": 5}, {"number": 6}]},
    )
    prs = factory.collect(None, str, {}, 10**9)["repos"][0]["prs"]
    assert [p["cost"] for p in prs] == [2.5, None]


def test_archived_sessions_are_optional_and_only_archived_ones_count_as_ended(
    tmp_path: Path, factory
) -> None:
    factory.configure(
        values(tmp_path, "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n")
    )
    live = [{"id": "a" * 32, "labels": {"omni.pr": "o/r#5"}, "title": "x", "status": "idle"}]
    racing = {
        "id": "b" * 32,
        "labels": {"omni.pr": "o/r#6"},
        "title": "y",
        "status": "idle",
    }  # not archived yet

    class Og:
        def __init__(self, fail: bool) -> None:
            self.fail = fail

        def call(self, method: str, path: str) -> dict:
            if "include_archived=true" in path:
                if self.fail:
                    raise OSError("down")
                return {"data": [*live, racing]}
            return {"data": live} if path.startswith("/v1/sessions") else {"hosts": []}

    rows, _, by_pr, _ = factory.collect_omnigent(Og(True), str, 0)
    assert [r["id"] for r in rows] == ["a" * 32] and ("o/r", 6) not in by_pr
    rows, _, by_pr, _ = factory.collect_omnigent(Og(False), str, 0)
    assert ("o/r", 6) not in by_pr  # in neither list as archived: it shows once Omnigent lists it


def test_an_ended_session_with_an_open_card_raises_no_card(tmp_path: Path, factory) -> None:
    factory.configure(
        values(tmp_path, "server: https://a.invalid\ndashboard:\n  repos: {o/r: r}\n")
    )
    ended = {
        "id": "c" * 32,
        "archived": True,
        "labels": {},
        "title": "z",
        "pending_elicitations_count": 1,
    }

    class Og:
        def call(self, method: str, path: str) -> dict:
            if path.startswith("/v1/sessions"):
                return {"data": [ended] if "include_archived=true" in path else []}
            return {"hosts": []}

        def info(self, sid: str) -> dict:  # an ended session's card would show if it were read
            return {"pending_elicitations": [{"q": "deploy?"}]}

    assert factory.collect_omnigent(Og(), str, 0)[1] == []


def test_a_session_is_never_its_own_parent(factory) -> None:
    assert factory.up_of({"id": "a", "parent_session_id": "a"}) is None
    assert factory.up_of({"id": "a", "labels": {"omni.created_by": "b"}}) == "b"


def test_spend_drops_empty_events_cut_refs_and_an_unreachable_prometheus(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import json

    factory.configure(
        values(tmp_path, "dashboard:\n  repos: {o/r: r}\n  prometheus: http://p.invalid/api/v1\n")
    )

    def urlopen(url: str, timeout: int) -> io.BytesIO:
        if "omnigent_pr" in url:
            result = [{"metric": {"omnigent_pr": "o/r#5,o/r#"}, "value": [0, "4"]}]
        elif "circuit_breaker" in url:
            result = [{"metric": {"action": "warn"}, "value": [0, "0.2"]}]
        else:
            result = []
        return io.BytesIO(json.dumps({"data": {"result": result}}).encode())

    monkeypatch.setattr(factory.urllib.request, "urlopen", urlopen)
    s = factory.spend()
    assert s["prs"] == {"o/r#5": 4.0} and s["events"] == []

    def down(url: str, timeout: int) -> None:
        raise OSError("refused")

    monkeypatch.setattr(factory.urllib.request, "urlopen", down)
    assert factory.spend() is None


HARNESS = r"""
const el = () => ({innerHTML: "", className: "", textContent: "", classList: {toggle() {}}});
const els = {}, on = {}; globalThis.document = {querySelector: s => (els[s] = els[s] || el()), addEventListener(t, f) { (on[t] = on[t] || []).push(f); }};
globalThis.localStorage = {getItem: () => null, setItem() {}}; globalThis.scrollY = 0; globalThis.scrollTo = () => {};
globalThis.setInterval = () => {}; globalThis.fetch = () => new Promise(() => {});
"""


def render(data: dict, then: str = "") -> str:
    import json
    import re
    import shutil

    if not shutil.which("node"):
        pytest.skip("node is not installed")
    page = (SCRIPT.parent / "factory.html").read_text()
    js = re.search(r"<script>(.*)</script>", page, re.DOTALL).group(1)
    test = (
        "D = "
        + json.dumps(data)
        + "; STAGES = D.stages; render(); "
        + then
        + " process.stdout.write(document.querySelector('#app').innerHTML);"
    )
    done = subprocess.run(
        ["node", "-e", HARNESS + js + test], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def page_data(**k: object) -> dict:
    return {
        "asof": 1,
        "github_asof": 1,
        "stages": ["Idea", "Spec approved", "Building", "Verifying", "Queued", "Shipped"],
        "needs": [],
        "sessions": [],
        "hosts": [],
        "repos": [],
        "errors": {},
        "spend": None,
        "prometheus": False,
        "breaker": None,
        "usage": None,
        **k,
    }


def test_the_page_escapes_breaker_and_spend_strings() -> None:
    bad = "<img src=x onerror=alert(1)>"
    spend = {"attrs": [bad], "rows": [], "burn": [], "prs": {}, "events": [], "limits": []}
    html = render(
        page_data(
            prometheus=True,
            spend=spend,
            usage={"cost_today": 1, "cost_last_7d": 2, "cost_last_30d": 3},
            breaker={"mode": bad, "thresholds": {"user": {"quota_velocity_percent": bad}}},
        )
    )
    assert "<img" not in html and "&lt;img" in html


def test_the_session_tree_keeps_sessions_that_start_each_other() -> None:
    import time

    now = time.time()
    s = lambda i, parent: {
        "id": i,
        "parent": parent,
        "title": "t-" + i,
        "link": "https://h/c/" + i,
        "status": "idle",
        "role": "lead",
        "host": "h",
        "updated": now,
        "items": [],
        "mine": False,
    }
    html = render(page_data(sessions=[s("a", "b"), s("b", "a"), s("c", "a")]))
    assert all("t-" + i in html for i in "abc")


@pytest.mark.parametrize(
    ("k", "shown"),
    [
        ({}, False),
        ({"usage": {"cost_today": 1, "cost_last_7d": 2, "cost_last_30d": 3}}, True),
        ({"breaker": {"mode": "audit"}}, True),
        ({"prometheus": True}, True),
    ],
)
def test_the_spend_section_shows_when_anything_fills_it(k: dict, shown: bool) -> None:
    assert ('id="spend"' in render(page_data(**k))) is shown


def test_a_claim_gap_names_its_cost() -> None:
    pr = {
        "number": 5,
        "title": "p",
        "url": "https://github.com/o/r/pull/5",
        "stage": "Building",
        "ci": None,
        "hold": False,
        "draft": True,
        "updated": None,
        "issues": [],
        "sessions": [],
        "claim": "unclaimed",
        "cost": 2.5,
    }
    repo = {
        "repo": "r",
        "full": "o/r",
        "prs": [pr],
        "issues": [],
        "merged": [],
        "completed": [],
        "tags": [],
        "issues_capped": False,
    }
    html = render(page_data(repos=[repo]))
    gaps = html[html.index('id="gaps"') : html.index('id="backlog"')]
    assert "unclaimed" in gaps and "$2.50" in gaps


def test_a_group_chip_regroups_the_spend_table() -> None:
    row = {
        "harness": "acp",
        "model": "m1",
        "host": "h",
        "project": "P",
        "role": "lead",
        "cost": 1,
        "tokens": 1,
        "cost7d": 1,
    }
    spend = {
        "attrs": ["harness", "model"],
        "rows": [row],
        "burn": [],
        "prs": {},
        "events": [],
        "limits": [],
    }
    click = "on.click.forEach(f => f({target: {classList: {contains: () => false}, closest: () => ({dataset: {group: 'model'}})}}));"
    html = render(page_data(prometheus=True, spend=spend), click)
    assert "Spend by model" in html and "m1" in html


def test_a_session_below_a_parent_loop_nests_under_it() -> None:
    import time

    now = time.time()
    s = lambda i, parent: {
        "id": i,
        "parent": parent,
        "title": "t-" + i,
        "link": "https://h/c/" + i,
        "status": "idle",
        "role": "lead",
        "host": "h",
        "updated": now,
        "items": [],
        "mine": False,
    }
    html = render(page_data(sessions=[s("c", "a"), s("a", "b"), s("b", "a")]))
    tree = html[html.index('id="lineage"') :]
    assert tree.index("t-b") < tree.index("t-a") < tree.index("t-c") or tree.index(
        "t-a"
    ) < tree.index("t-c")
    assert "Older (0)" in tree


def test_action_queue_groups_cards_splits_approvals_and_flags_stale_board_items(
    tmp_path: Path, factory
) -> None:
    (tmp_path / "board.md").write_text(
        "## Needs the owner\n"
        "- 🔴 Still open reminder on o/r#10\n"
        "- Old PR o/r#99 already merged\n"
        "- 🟡 Archived lead deadbeef needs follow-up\n"
    )
    (tmp_path / "projects/app").mkdir(parents=True)
    (tmp_path / "projects/app/board.md").write_text(
        "## Needs the owner\n- Manager ask for secretplan_v2\n"
    )
    factory.configure(
        values(
            tmp_path,
            "server: https://a.invalid\n"
            "board: board.md\n"
            "managers:\n  - scope: [r]\n    registry: r.registry\n    board: projects/app/board.md\n"
            "dashboard:\n  repos: {o/r: r}\n  redact: [secretplan\\w*]\n",
        )
    )
    now = 1_700_000_000.0
    pm_id, brain_id, archived_id = "1" * 32, "2" * 32, "deadbeef" + "0" * 24
    sessions = [
        {
            "id": pm_id,
            "link": "https://a.invalid/c/" + pm_id,
            "title": "App PM",
            "repo": "r",
            "role": "manager",
            "status": "idle",
            "parent": None,
            "items": [],
            "host": "h1",
            "updated": now - 300,
            "line": "",
            "mine": False,
            "keep": False,
            "direct": False,
            "initiative": None,
            "progress_label": None,
            "paused_ending": False,
            "scheduled": False,
            "cards": 1,
        },
        {
            "id": brain_id,
            "link": "https://a.invalid/c/" + brain_id,
            "title": "Brainstorm: New UI",
            "repo": "r",
            "role": "direct",
            "status": "idle",
            "parent": pm_id,
            "items": [],
            "host": "h2",
            "updated": now - 600,
            "line": "",
            "mine": False,
            "keep": True,
            "direct": True,
            "initiative": None,
            "progress_label": None,
            "paused_ending": False,
            "scheduled": False,
            "cards": 2,
        },
    ]
    raw_cards = [
        factory.extract_elicitation(
            {
                "elicitation_id": "question_merge1",
                "created_at": now - 200,
                "params": {
                    "policy_name": "ask_user_question",
                    "ask_user_question": {
                        "questions": [
                            {
                                "header": "Merge PR #10",
                                "question": "Merge PR #10 (https://github.com/o/r/pull/10)?",
                                "options": [{"label": "(Recommended) Merge now"}],
                            }
                        ]
                    },
                },
            },
            sessions[0],
            str,
            now,
        ),
        factory.extract_elicitation(
            {
                "elicitation_id": "question_b1",
                "created_at": now - 900,
                "params": {
                    "policy_name": "ask_user_question",
                    "ask_user_question": {
                        "questions": [
                            {
                                "header": "Layout",
                                "question": "Pick layout for secretplan_v2?",
                                "options": [{"label": "(Recommended) 2-zone"}],
                            }
                        ]
                    },
                },
            },
            sessions[1],
            str,
            now,
        ),
        factory.extract_elicitation(
            {
                "elicitation_id": "question_b2",
                "created_at": now - 500,
                "params": {
                    "policy_name": "ask_user_question",
                    "ask_user_question": {
                        "questions": [
                            {
                                "header": "Hygiene",
                                "question": "Keep parked drawer?",
                                "options": [{"label": "(Recommended) Yes"}],
                            }
                        ]
                    },
                },
            },
            sessions[1],
            str,
            now,
        ),
    ]
    repos = [
        {
            "repo": "r",
            "full": "o/r",
            "prs": [
                {
                    "number": 10,
                    "title": "Covered by card",
                    "url": "https://github.com/o/r/pull/10",
                    "stage": "Verifying",
                    "ci": "pass",
                    "hold": False,
                    "draft": False,
                    "risk_high": True,
                    "needs_owner": False,
                    "updated": "2023-11-14T22:00:00Z",
                    "sessions": [],
                },
                {
                    "number": 11,
                    "title": "Risk high ready",
                    "url": "https://github.com/o/r/pull/11",
                    "stage": "Verifying",
                    "ci": "pass",
                    "hold": False,
                    "draft": False,
                    "risk_high": True,
                    "needs_owner": False,
                    "updated": "2023-11-14T22:00:00Z",
                    "sessions": [],
                },
            ],
            "issues": [],
            "merged": [],
            "completed": [],
            "closed_numbers": [99],
            "tags": [],
        }
    ]
    bullets = factory.board_items(repos, sessions, {archived_id})
    q = factory.build_action_queue(raw_cards, repos, sessions, bullets, {}, now)
    # Merge card for #10 deduplicates PR #10; PR #11 (risk:high + CI pass) adds a second approval.
    assert [a["kind"] for a in q["approvals"]] == ["merge", "merge"]
    assert q["approvals"][0]["recommended"] == "(Recommended) Merge now"
    assert "PR #11" in q["approvals"][1]["title"]
    # Two brainstorm cards collapse into one card_group row with redaction intact.
    assert len(q["card_groups"]) == 1 and q["card_groups"][0]["count"] == 2
    assert "[private]" in q["card_groups"][0]["cards"][0]["question"]
    assert q["card_groups"][0]["cards"][0]["recommended"] == "(Recommended) 2-zone"
    # Closed PR #99 and archived session deadbeef move to parked.stale; manager board ask is redacted.
    assert len(q["parked"]["active"]) == 2 and len(q["parked"]["stale"]) == 2
    assert any("[private]" in b["ask"] and b["board"] == "app" for b in q["parked"]["active"])
    assert {b["stale_reason"] for b in q["parked"]["stale"]} == {
        "closed/merged: r#99",
        "session deadbeef archived",
    }


def test_initiatives_hybrid_discovery_progress_and_stale_radar(tmp_path: Path, factory) -> None:
    factory.configure(
        values(
            tmp_path,
            "server: https://a.invalid\n"
            "dashboard:\n  repos: {o/a: a, o/b: b}\n  stale_hours: 24\n  redact: [secretplan\\w*]\n",
        )
    )
    now = 1_700_000_000.0
    pm_id, direct_id, stale_id, lbl_id = "1" * 32, "2" * 32, "3" * 32, "4" * 32
    sess = lambda sid, **k: {
        "id": sid,
        "link": "https://a.invalid/c/" + sid,
        "title": "s",
        "repo": "a",
        "role": "other",
        "status": "idle",
        "parent": None,
        "items": [],
        "host": "h1",
        "updated": now - 60,
        "line": "",
        "mine": False,
        "keep": False,
        "direct": False,
        "initiative": None,
        "progress_label": None,
        "paused_ending": False,
        "scheduled": False,
        "cards": 0,
        **k,
    }
    sessions = [
        sess(pm_id, title="Harness PM", role="manager"),
        # CoS-launched --direct brainstorm: mine=False, keep=True, 1 card -> MUST NOT be dropped!
        sess(
            direct_id,
            title="Brainstorm secretplan_v2",
            parent=pm_id,
            keep=True,
            direct=True,
            cards=1,
        ),
        # Unparked idle session >24h -> must show as stale.
        sess(stale_id, title="Quiet thread", mine=True, updated=now - 30 * 3600),
        # Label-grouped initiative with explicit status.progress label.
        sess(
            lbl_id, title="Worker A", status="running", initiative="Speed Track", progress_label=70
        ),
    ]
    cards = [
        {
            "id": "question_1",
            "session": direct_id,
            "link": sessions[1]["link"],
            "title": sessions[1]["title"],
            "repo": "a",
            "ask": "Pick?",
            "header": "Pick",
            "question": "Pick?",
            "recommended": "A",
            "blocking": False,
            "created_at": now - 300,
            "source": "inbox",
        }
    ]
    repos = [
        {
            "repo": "a",
            "full": "o/a",
            "prs": [
                {
                    "number": 5,
                    "title": "Cross-repo part 1",
                    "url": "https://github.com/o/a/pull/5",
                    "stage": "Verifying",
                    "ci": "pass",
                    "hold": False,
                    "draft": False,
                    "risk_high": False,
                    "needs_owner": False,
                    "updated": "2023-11-14T22:00:00Z",
                    "sessions": [],
                }
            ],
            "issues": [],
            "closed_numbers": [2],
        },
        {
            "repo": "b",
            "full": "o/b",
            "prs": [],
            "issues": [
                {
                    "number": 8,
                    "title": "Cross-repo part 2",
                    "url": "https://github.com/o/b/issues/8",
                    "stage": "Spec approved",
                    "epic": False,
                    "progress": [0, 0],
                    "prs": [],
                    "children": [],
                    "needs_owner": False,
                    "updated": "2023-11-14T22:00:00Z",
                    "sessions": [],
                }
            ],
            "closed_numbers": [9],
        },
    ]
    manifest = [
        {
            "id": "cross-pilot",
            "title": "Cross-Repo Pilot",
            "owner": "example-pm",
            "summary": "a + b",
            "label": None,
            "epics": [],
            "issues": ["o/b#8"],
            "prs": ["o/a#5"],
            "sessions": [],
            "paused": None,
            # Stale override (>48h old) must decay back to deterministic (75+25)/2 = 50%
            "progress_override": {"pct": 95, "updated_at": "2020-01-01T00:00:00Z"},
        },
        {
            "id": "paused-one",
            "title": "Paused Track",
            "owner": None,
            "summary": None,
            "label": None,
            "epics": [],
            "issues": [],
            "prs": [],
            "sessions": [],
            "paused": "waiting on example",
            "progress_override": None,
        },
        {
            "id": "finished-one",
            "title": "Done Track",
            "owner": None,
            "summary": None,
            "label": None,
            "epics": [],
            "issues": ["o/a#2", "o/b#9"],
            "prs": [],
            "sessions": [],
            "paused": None,
            "progress_override": None,
        },
    ]
    inits, _ = factory.build_initiatives(manifest, repos, sessions, cards, now)
    by_id = {i["id"]: i for i in inits}
    # Coordinator PM is NOT listed as a standalone initiative.
    assert not any(i["title"] == "Harness PM" for i in inits)
    # Direct brainstorm is present, redacted, needs_you, 15% (Brainstorm with cards).
    d_init = by_id[f"sess-{direct_id[:8]}"]
    assert (
        d_init["state"] == "needs_you" and d_init["stage"] == "Brainstorm" and d_init["pct"] == 15
    )
    assert "[private]" in d_init["title"]
    # Manifest cross-repo combines repos a + b, decays stale override back to 50%.
    c_init = by_id["cross-pilot"]
    assert (
        c_init["repos"] == ["a", "b"] and c_init["pct"] == 50 and c_init["override_stale"] is True
    )
    # Label-grouped initiative respects status.progress=70.
    assert (
        by_id["lbl-speed-track"]["pct"] == 70 and by_id["lbl-speed-track"]["pct_source"] == "label"
    )
    # Idle >24h unparked session is flagged stale; finished manifest entry is done (100%).
    assert by_id[f"sess-{stale_id[:8]}"]["state"] == "stale"
    assert by_id["finished-one"]["state"] == "done" and by_id["finished-one"]["pct"] == 100


def test_page_renders_executive_top_fold_filters_and_ops_tabs() -> None:
    bad = "<script>alert(1)</script>"
    data = page_data(
        action_queue={
            "approvals": [
                {
                    "kind": "merge",
                    "source": "card",
                    "id": "q1",
                    "repo": "app",
                    "title": "Merge PR #42 " + bad,
                    "question": "Ready to merge?",
                    "recommended": "(Recommended) Merge",
                    "url": "https://github.com/o/app/pull/42",
                    "session_link": "https://a.invalid/c/1",
                    "created_at": 1,
                }
            ],
            "card_groups": [
                {
                    "session": "s2",
                    "link": "https://a.invalid/c/s2",
                    "title": "Brainstorm Alpha",
                    "repo": "app",
                    "host": "h1",
                    "count": 3,
                    "oldest_at": 1,
                    "cards": [
                        {
                            "id": "c1",
                            "header": "Scope",
                            "question": "Pick scope?",
                            "recommended": "Minimal",
                            "created_at": 1,
                        }
                    ],
                }
            ],
            "parked": {
                "active": [
                    {"urgent": False, "board": "board", "ask": "Long term note", "stale_reason": ""}
                ],
                "stale": [
                    {
                        "urgent": False,
                        "board": "board",
                        "ask": "Old PR #1",
                        "stale_reason": "closed/merged: app#1",
                    }
                ],
            },
        },
        initiatives=[
            {
                "id": "init-a",
                "title": "Initiative Alpha " + bad,
                "source": "manifest",
                "owner": "pm",
                "state": "needs_you",
                "stage": "Verify",
                "pct": 65,
                "pct_source": "auto",
                "override_stale": False,
                "progress_detail": "2/3 done",
                "summary": "Waiting on merge",
                "paused": None,
                "repos": ["app"],
                "link": "https://github.com/o/app/issues/1",
                "running": 1,
                "cards": 1,
                "card_stale": False,
                "updated": 1,
                "prs": [],
                "issues": [],
                "sessions": [],
            },
            {
                "id": "init-b",
                "title": "Stale Thread",
                "source": "direct",
                "owner": None,
                "state": "stale",
                "stage": "Brainstorm",
                "pct": 10,
                "pct_source": "auto",
                "override_stale": False,
                "progress_detail": "brainstorm",
                "summary": "No reply",
                "paused": None,
                "repos": [],
                "link": "",
                "running": 0,
                "cards": 0,
                "card_stale": False,
                "updated": 1,
                "prs": [],
                "issues": [],
                "sessions": [],
            },
        ],
    )
    html = render(data)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "Needs You Now" in html and "★ Rec: Merge" in html
    assert "3 cards" in html and "Brainstorm Alpha" in html
    assert "1 resolved/stale hidden" in html
    assert "65%" in html and "Initiative Alpha" in html and "Stale Thread" in html

    # Filter click shows only stale initiatives.
    click_stale = "on.click.forEach(f => f({target: {classList: {contains: () => false}, closest: s => s === '[data-filter]' ? {dataset: {filter: 'stale'}} : null}}));"
    filtered = render(data, click_stale)
    assert "Stale Thread" in filtered and "Initiative Alpha" not in filtered


NOW = 1_700_000_000.0


def configured(tmp_path: Path, factory, extra: str = ""):
    factory.configure(
        values(
            tmp_path,
            "server: https://a.invalid\n"
            + extra
            + "dashboard:\n  repos: {o/a: a}\n  stale_hours: 24\n  redact: [acme]\n",
        )
    )
    return factory


def session(sid: str, **k: object) -> dict:
    return {
        "id": sid,
        "link": "https://a.invalid/c/" + sid,
        "title": "s",
        "repo": "a",
        "role": "other",
        "status": "idle",
        "parent": None,
        "items": [],
        "host": "h1",
        "updated": NOW - 60,
        "initiative": None,
        "progress_label": None,
        "paused_ending": False,
        **k,
    }


def entry(entry_id: str, **k: object) -> dict:
    return {"id": entry_id, "title": entry_id, **k}


def repo(**k: object) -> dict:
    return {"repo": "a", "full": "o/a", "prs": [], "issues": [], "closed_numbers": [], **k}


@pytest.mark.parametrize(
    "refs, done",
    [
        ({}, False),  # pre-repo: nothing listed
        ({"issues": ["o/untracked#1"]}, False),
        ({"issues": ["o/a#404"]}, False),  # unknown number
        ({"issues": ["o/a#2", "o/a#404"]}, False),
        ({"issues": ["o/a#2"], "prs": ["o/a#3"]}, True),
    ],
)
def test_a_manifest_initiative_is_done_only_when_all_its_work_is_closed(
    tmp_path: Path, factory, refs: dict, done: bool
) -> None:
    configured(tmp_path, factory)
    inits, _ = factory.build_initiatives(
        [entry("x", **refs)], [repo(closed_numbers=[2, 3])], [], [], NOW
    )
    assert (inits[0]["state"] == "done") is done
    assert (inits[0]["pct"] == 100) is done


@pytest.mark.parametrize(
    "title, coordinator",
    [
        ("PM", True),
        (" CoS ", True),
        ("Chief of Staff", True),
        ("Project Manager", True),
        ("PM dashboard export bug", False),
        ("Fix cos() math rounding", False),
        ("Add pm timestamps to the clock", False),
    ],
)
def test_only_a_whole_coordinator_title_hides_a_session(
    tmp_path: Path, factory, title: str, coordinator: bool
) -> None:
    configured(tmp_path, factory)
    lead = session("1" * 32, title=title, role="lead", status="running")
    inits, _ = factory.build_initiatives([], [], [lead], [], NOW)
    assert [i["title"] for i in inits] == ([] if coordinator else [title])


def test_a_harness_parked_question_blocks_and_a_card_does_not(factory) -> None:
    params = {"policy_name": "ask_user_question"}
    parked = {"elicitation_id": "elicit_question_1", "params": params}
    assert factory.is_blocking_elicitation(parked)
    assert not factory.is_blocking_elicitation({"elicitation_id": "question_1", "params": params})


@pytest.mark.parametrize(
    "content",
    [
        b"initiatives:\n  - id: a\n    title: caf\x96\n",
        b"initiatives:\n  - {id: a, title: t, 1: x, other: y}\n",
        b"initiatives:\n  - id: a\n    title: 2024-13-45\n",
    ],
    ids=["bad-utf8", "non-string-key", "impossible-date"],
)
def test_a_bad_manifest_warns_and_the_pass_goes_on(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch, content: bytes
) -> None:
    configured(tmp_path, factory)
    (tmp_path / "initiatives.yml").write_bytes(content)
    assert factory.init_mod.load_manifest(tmp_path / "initiatives.yml")[1]  # warns, never raises
    lead = session("1" * 32, title="Real work", status="running")
    monkeypatch.setattr(factory, "collect_omnigent", lambda *a: ([lead], [], {}, []))
    monkeypatch.setattr(factory, "limits", lambda *a: {})
    monkeypatch.setattr(factory, "spend", lambda: None)
    data = factory.collect(None, None, {"at": NOW}, NOW)
    assert data["errors"]["initiatives"]
    assert [i["title"] for i in data["initiatives"]] == ["Real work"]


def test_manifest_ids_and_board_names_are_redacted(tmp_path: Path, factory) -> None:
    (tmp_path / "acme").mkdir()
    (tmp_path / "acme/board.md").write_text("## Needs the owner\n- An ask\n")
    configured(
        tmp_path,
        factory,
        "managers:\n  - scope: [a]\n    registry: a.registry\n    board: acme/board.md\n",
    )
    lead = session("1" * 32)
    inits, ref_to_init = factory.build_initiatives(
        [entry("acme-launch", sessions=[lead["id"]])], [], [lead], [], NOW
    )
    bullets = factory.board_items([], [], set())
    assert [b["board"] for b in bullets] == ["[private]"]
    assert "acme" not in json.dumps([inits, ref_to_init, bullets])


@pytest.mark.parametrize("hours, pct", [(47, 95), (49, 10)])
def test_a_manual_progress_override_expires_after_48_hours(factory, hours: int, pct: int) -> None:
    at = dt.datetime.fromtimestamp(NOW - hours * 3600, dt.UTC).isoformat()
    got = factory.compute_progress([], 0, False, None, {"pct": 95, "updated_at": at}, 0.0, NOW)
    assert got[0] == pct and got[4] is (pct != 95)


@pytest.mark.parametrize("draft", [True, False])
def test_a_draft_high_risk_pr_waits_for_no_approval(tmp_path: Path, factory, draft: bool) -> None:
    configured(tmp_path, factory)
    pr = {"number": 5, "title": "t", "ci": "pass", "draft": draft, "risk_high": True, "updated": ""}
    repos = [repo(prs=[pr])]
    inits, ref_to_init = factory.build_initiatives([], repos, [], [], NOW)
    queue = factory.build_action_queue([], repos, [], [], ref_to_init, NOW)
    assert (inits[0]["state"] == "needs_you") is not draft
    assert [a["id"] for a in queue["approvals"]] == ([] if draft else ["pr-a-5"])


@pytest.mark.parametrize(
    "lead, cards",
    [
        ({"status": "running"}, []),  # else active
        ({"updated": NOW - 30 * 3600}, []),  # else stale
        ({}, [{"session": "1" * 32, "created_at": NOW}]),  # else needs_you
    ],
    ids=["active", "stale", "needs_you"],
)
def test_paused_suppresses_every_alert(tmp_path: Path, factory, lead: dict, cards: list) -> None:
    configured(tmp_path, factory)
    s = session("1" * 32, **lead)
    manifest = [entry("x", sessions=[s["id"]], paused="waiting")]
    inits, _ = factory.build_initiatives(manifest, [], [s], cards, NOW)
    assert inits[0]["state"] == "paused"


def test_a_pass_survives_a_manifest_loader_that_raises(
    tmp_path: Path, factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(path: Path) -> None:
        raise TypeError("unforeseen")

    configured(tmp_path, factory)
    monkeypatch.setattr(factory.init_mod, "load_manifest", boom)
    monkeypatch.setattr(factory, "collect_omnigent", lambda *a: ([], [], {}, []))
    monkeypatch.setattr(factory, "limits", lambda *a: {})
    monkeypatch.setattr(factory, "spend", lambda: None)
    assert "unforeseen" in factory.collect(None, None, {"at": NOW}, NOW)["errors"]["initiatives"]


@pytest.mark.parametrize(
    ("labels", "keep", "reason"),
    [
        ({"omnigent.keep": " updater binary stale "}, True, "updater binary stale"),
        ({"omnigent.keep": ""}, False, None),
        ({"omnigent.keep": "  \n "}, False, None),
        ({}, False, None),
        ({"omni.keep": "true"}, True, None),
        ({"omnigent.keep": "secretplan_v2 broke"}, True, "[private] broke"),
    ],
)
def test_a_session_is_kept_for_its_omnigent_keep_reason(
    tmp_path: Path, factory, labels: dict, keep: bool, reason: str | None
) -> None:
    factory.configure(values(tmp_path, "dashboard:\n  redact: [secretplan\\w*]\n"))

    class Og:
        def call(self, method: str, path: str) -> dict:
            if path.startswith("/v1/sessions"):
                return {"data": [{"id": "s1", "status": "idle", "labels": labels}]}
            return {"hosts": []}

    (row,), *_ = factory.collect_omnigent(Og(), str, 0)
    assert (row["keep"], row["keep_reason"]) == (keep, reason)
