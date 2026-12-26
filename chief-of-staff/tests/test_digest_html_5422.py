from __future__ import annotations

import http.client
import importlib.util
import re
import subprocess
import sys
import threading
from datetime import UTC, datetime
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"


def _load(name: str):
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cv = _load("cos_values")
factory = _load("factory")
digest_html = _load("digest_html")
decisions = _load("decisions")


# ---- cos_values: digest.forks schema validation ---------------------------------------------------------


def test_cos_values_digest_forks_valid_and_default(tmp_path):
    v0 = cv.load(home=tmp_path)
    assert v0.get("digest.forks") == []

    (tmp_path / "cos.yml").write_text(
        "digest:\n"
        "  forks:\n"
        "    - repo: alice/tool-fork\n"
        "      branch: mine\n"
        "      upstream: upstream-org/tool\n"
        "      upstream_branch: main\n"
        "      target_lag_days: 3\n"
        "    - repo: alice/other-fork\n"
        "      branch: custom\n"
        "      upstream: upstream-org/other\n"
        "      upstream_branch: main\n"
    )
    v = cv.load(home=tmp_path)
    forks = v.get("digest.forks")
    assert len(forks) == 2
    assert forks[0]["repo"] == "alice/tool-fork"
    assert forks[0]["target_lag_days"] == 3
    assert "target_lag_days" not in forks[1]


def test_cos_values_digest_forks_validation_errors(tmp_path):
    (tmp_path / "cos.yml").write_text(
        "digest:\n"
        "  forks:\n"
        "    - repo: alice/tool-fork\n"
        "      branch: mine\n"
        "      unknown_field: 1\n"
        "      target_lag_days: -2\n"
    )
    with pytest.raises(cv.ValuesError) as exc:
        cv.load(home=tmp_path)
    keys = set(exc.value.keys)
    assert "digest.forks[0].upstream" in keys
    assert "digest.forks[0].upstream_branch" in keys
    assert "digest.forks[0].unknown_field" in keys
    assert "digest.forks[0].target_lag_days" in keys


# ---- factory.py: /digest and /digest/<name>.html routes, traversal, redaction ---------------------------


@pytest.fixture
def factory_server(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    (tmp_path / "cos.yml").write_text(
        "server: https://agents.example.invalid\n"
        "reports_dir: reports\n"
        "dashboard:\n"
        "  repos:\n"
        "    owner-a/app: app\n"
        "  redact:\n"
        "    - secretcodename\\w*\n"
    )
    v = cv.load(home=tmp_path)
    factory.configure(v)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), factory.Page)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield port, reports, tmp_path
    httpd.shutdown()
    httpd.server_close()


def _req(port: int, method: str, path: str) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path)
    resp = conn.getresponse()
    body = resp.read()
    headers = {k.lower(): v for k, v in resp.getheaders()}
    conn.close()
    return resp.status, headers, body


def test_digest_route_404_when_missing_and_200_when_present(factory_server):
    port, reports, _ = factory_server

    status, _, _ = _req(port, "GET", "/digest")
    assert status == 404
    status, _, _ = _req(port, "HEAD", "/digest")
    assert status == 404

    (reports / "morning-digest.html").write_text(
        "<html><body><h1>Morning Digest</h1></body></html>"
    )

    status, headers, body = _req(port, "GET", "/digest")
    assert status == 200
    assert headers["content-type"] == "text/html; charset=utf-8"
    assert headers["cache-control"] == "no-store"
    assert b"<h1>Morning Digest</h1>" in body

    status, headers, body = _req(port, "HEAD", "/digest")
    assert status == 200
    assert headers["content-type"] == "text/html; charset=utf-8"
    assert headers["cache-control"] == "no-store"
    assert body == b""


def test_digest_named_html_and_redaction_scrubbing(factory_server):
    port, reports, _ = factory_server
    (reports / "2026-05-01.html").write_text(
        "<html><body><p>Plan secretcodename_alpha uses token ghp_1234567890abcdef and sk-abcdefgh123456</p></body></html>"
    )

    status, headers, body = _req(port, "GET", "/digest/2026-05-01.html")
    assert status == 200
    assert headers["content-type"] == "text/html; charset=utf-8"
    assert headers["cache-control"] == "no-store"
    text = body.decode("utf-8")
    assert "secretcodename_alpha" not in text
    assert "[private]" in text
    assert "ghp_1234567890abcdef" not in text
    assert "sk-abcdefgh123456" not in text
    assert text.count("[redacted]") == 2
    assert "<html><body><p>" in text

    status, _, body = _req(port, "HEAD", "/digest/2026-05-01.html")
    assert status == 200 and body == b""


@pytest.mark.parametrize(
    "bad_path",
    [
        "/digest/../secret.html",
        "/digest/%2e%2e/secret.html",
        "/digest/..%2fsecret.html",
        "/digest/sub/report.html",
        "/digest/report.txt",
        "/digest/report.html.bak",
        "/digest/bad%20name.html",
        "/digest/a..b.html",
        "/digest/.html",
    ],
)
def test_digest_rejects_path_traversal_and_invalid_filenames(factory_server, bad_path):
    port, reports, tmp_path = factory_server
    (tmp_path / "secret.html").write_text("<html>secret</html>")
    sub = reports / "sub"
    sub.mkdir()
    (sub / "report.html").write_text("<html>nested</html>")
    (reports / "report.txt").write_text("plain")

    status_get, _, _ = _req(port, "GET", bad_path)
    status_head, _, _ = _req(port, "HEAD", bad_path)
    assert status_get == 404
    assert status_head == 404


def test_digest_rejects_symlink_escaping_reports_dir(factory_server):
    port, reports, tmp_path = factory_server
    outside = tmp_path / "outside.html"
    outside.write_text("<html>outside secret</html>")
    (reports / "escape.html").symlink_to(outside)

    status, _, _ = _req(port, "GET", "/digest/escape.html")
    assert status == 404


def test_factory_html_contains_morning_digest_link():
    html_text = (SCRIPTS / "factory.html").read_text(encoding="utf-8")
    assert 'href="/digest"' in html_text
    assert "Morning Digest" in html_text


# ---- digest_html.py: fork health classification (green / amber / red) -----------------------------------


FORK_CFG = {
    "repo": "alice/tool-fork",
    "branch": "mine",
    "upstream": "upstream-org/tool",
    "upstream_branch": "main",
    "target_lag_days": 3,
}
NOW = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)


def test_fork_health_green_up_to_date_and_within_target():
    h0 = digest_html.classify_fork_health(
        FORK_CFG,
        {
            "ahead_by": 0,
            "behind_by": 4,
            "html_url": "https://github.com/upstream-org/tool/compare/alice:mine...main",
            "merge_base_commit": {"commit": {"committer": {"date": "2026-05-01T12:00:00Z"}}},
        },
        now=NOW,
    )
    assert h0.status == "healthy"
    assert h0.label == "Healthy"
    assert h0.commits_behind == 0
    assert h0.commits_ahead == 4
    assert h0.lag_days == 0.0
    assert "Up to date" in h0.reason

    h1 = digest_html.classify_fork_health(
        FORK_CFG,
        {
            "ahead_by": 5,
            "behind_by": 2,
            "merge_base_commit": {"commit": {"committer": {"date": "2026-05-08T12:00:00Z"}}},
        },
        now=NOW,
    )
    assert h1.status == "healthy"
    assert h1.commits_behind == 5
    assert h1.lag_days == 2.0
    assert "within 3d target" in h1.reason


def test_fork_health_amber_exceeds_target_or_stalled_sync():
    w1 = digest_html.classify_fork_health(
        FORK_CFG,
        {
            "ahead_by": 14,
            "behind_by": 1,
            "merge_base_commit": {"commit": {"committer": {"date": "2026-05-06T00:00:00Z"}}},
        },
        now=NOW,
    )
    assert w1.status == "warning"
    assert w1.label == "Warning"
    assert w1.lag_days == 4.5
    assert "> 3d target" in w1.reason

    w2 = digest_html.classify_fork_health(
        FORK_CFG,
        {
            "ahead_by": 2,
            "behind_by": 0,
            "sync_status": "stalled",
            "merge_base_commit": {"commit": {"committer": {"date": "2026-05-09T12:00:00Z"}}},
        },
        now=NOW,
    )
    assert w2.status == "warning"
    assert "stalled" in w2.reason


def test_fork_health_red_far_behind_failed_sync_or_api_error():
    u1 = digest_html.classify_fork_health(
        FORK_CFG,
        {
            "ahead_by": 40,
            "behind_by": 3,
            "merge_base_commit": {"commit": {"committer": {"date": "2026-05-01T12:00:00Z"}}},
        },
        now=NOW,
    )
    assert u1.status == "unhealthy"
    assert u1.label == "Unhealthy"
    assert u1.lag_days == 9.0
    assert "exceeds 2x" in u1.reason

    u2 = digest_html.classify_fork_health(
        FORK_CFG,
        {
            "ahead_by": 1,
            "behind_by": 0,
            "sync_status": "failed",
            "merge_base_commit": {"commit": {"committer": {"date": "2026-05-10T00:00:00Z"}}},
        },
        now=NOW,
    )
    assert u2.status == "unhealthy"
    assert "failed" in u2.reason

    u3 = digest_html.classify_fork_health(FORK_CFG, {"_error": "HTTP 404 Not Found"}, now=NOW)
    assert u3.status == "unhealthy"
    assert "HTTP 404" in u3.reason


# ---- decisions.py digest --html end-to-end --------------------------------------------------------------


def test_decisions_digest_html_cli_zero_cdn_redacted_and_interactive(tmp_path):
    (tmp_path / "tmp" / "loop").mkdir(parents=True)
    (tmp_path / "cos.yml").write_text(
        "cos_session: sess-morning-1\n"
        "dashboard:\n"
        "  repos:\n"
        "    owner-a/app: app\n"
        "  redact:\n"
        "    - topsecret\\w*\n"
    )
    (tmp_path / "tmp" / "loop" / "chief-of-staff.md").write_text(
        "# Board\n\n## Needs the owner\n"
        "- 🔴 Approve app#42 rollout for topsecret_proj\n"
        "- Review https://github.com/owner-a/app/pull/99\n"
    )
    decisions.append(
        tmp_path / "tmp" / "loop" / "decisions.md",
        "Shipped fix for owner-a/app#12 with <script>alert(1)</script>",
        "Fixes bug affecting topsecret_team (token ghp_1234567890abcdef)",
        "git revert abc123",
        by="cos",
        ref="https://github.com/owner-a/app/pull/12",
        diff="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new\n",
        now="2026-05-10T07:00Z",
    )

    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(SCRIPTS / "decisions.py"),
            "--home",
            str(tmp_path),
            "digest",
            "--html",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout

    # Self-contained HTML5, zero CDN
    assert out.lstrip().startswith("<!doctype html>")
    assert not re.search(r"<script[^>]+src=", out, re.IGNORECASE)
    assert not re.search(r'<link[^>]+href=["\']https?://', out, re.IGNORECASE)

    # Interactive & visual features present
    assert 'id="theme-toggle"' in out
    assert 'id="project-tabs"' in out
    assert 'id="digest-search"' in out
    assert 'class="decision-card filterable"' in out
    assert "<svg " in out
    assert "Needs You" in out
    assert "Decisions Taken" in out
    assert "Unified diff" in out
    assert "Reply in session sess-morning-1." in out

    # XSS escaped & redaction applied
    assert "<script>alert(1)</script>" not in out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in out
    assert "topsecret_proj" not in out
    assert "topsecret_team" not in out
    assert "[private]" in out
    assert "ghp_1234567890abcdef" not in out
    assert "[redacted]" in out


def test_decisions_digest_as_html_includes_forks_section(tmp_path):
    (tmp_path / "tmp" / "loop").mkdir(parents=True)
    (tmp_path / "cos.yml").write_text(
        "digest:\n"
        "  forks:\n"
        "    - repo: alice/green-fork\n"
        "      branch: mine\n"
        "      upstream: org/green\n"
        "      upstream_branch: main\n"
        "      target_lag_days: 3\n"
        "    - repo: alice/amber-fork\n"
        "      branch: mine\n"
        "      upstream: org/amber\n"
        "      upstream_branch: main\n"
        "      target_lag_days: 3\n"
        "    - repo: alice/red-fork\n"
        "      branch: mine\n"
        "      upstream: org/red\n"
        "      upstream_branch: main\n"
        "      target_lag_days: 3\n"
    )
    v = cv.load(home=tmp_path)

    def fake_fetcher(cfg):
        if "green" in cfg["repo"]:
            return {
                "ahead_by": 0,
                "behind_by": 2,
                "merge_base_commit": {"commit": {"committer": {"date": "2026-05-10T00:00:00Z"}}},
            }
        if "amber" in cfg["repo"]:
            return {
                "ahead_by": 10,
                "behind_by": 1,
                "merge_base_commit": {"commit": {"committer": {"date": "2026-05-06T00:00:00Z"}}},
            }
        return {
            "ahead_by": 50,
            "behind_by": 0,
            "merge_base_commit": {"commit": {"committer": {"date": "2026-04-28T00:00:00Z"}}},
        }

    html_out = decisions.digest_as_html(v, fork_fetcher=fake_fetcher, now=NOW)
    assert "Fork vs. Upstream Health" in html_out
    assert "1/3 healthy" in html_out
    assert "alice/green-fork" in html_out and "p-good" in html_out
    assert "alice/amber-fork" in html_out and "p-warn" in html_out
    assert "alice/red-fork" in html_out and "p-bad" in html_out
    assert "https://github.com/org/amber/compare/alice:mine...main" in html_out


def test_classify_fork_health_missing_merge_base_commit_no_crash():
    now = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)
    cfg = {
        "repo": "alice/fork",
        "branch": "mine",
        "upstream": "org/up",
        "upstream_branch": "main",
        "target_lag_days": 3,
    }
    h1 = digest_html.classify_fork_health(cfg, {"ahead_by": 2, "behind_by": 0}, now=now)
    assert h1.status == "warning"
    h2 = digest_html.classify_fork_health(
        cfg, {"ahead_by": 1, "behind_by": 5, "merge_base_commit": {}}, now=now
    )
    assert h2.status == "warning"
    assert "merge-base date unknown" in h2.reason
    h3 = digest_html.classify_fork_health(
        cfg,
        {
            "ahead_by": 1,
            "behind_by": 5,
            "merge_base_commit": {"commit": None},
            "merge_base_date": "2026-05-01T00:00:00Z",
        },
        now=now,
    )
    assert h3.status == "unhealthy"
    assert h3.lag_days == 9.5


def test_fetch_fork_compare_whitespace_only_stderr(monkeypatch):
    class _Proc:
        returncode = 1
        stderr = "   \n  "
        stdout = ""

    monkeypatch.setattr(digest_html.subprocess, "run", lambda *a, **k: _Proc())
    res = digest_html.fetch_fork_compare(
        {"repo": "a/b", "branch": "mine", "upstream": "u/b", "upstream_branch": "main"}
    )
    assert "exit 1" in res.get("_error", "")
