"""`record verdict` reports the pass as an verifier-verdict OTLP span when a collector is configured, and
never fails for one (T8a)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from approvals_harness import approvals, pull
from test_approvals import REPORT

ENDPOINT_VARS = ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")


@pytest.fixture(autouse=True)
def no_collector(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ENDPOINT_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def forge(monkeypatch: pytest.MonkeyPatch) -> None:
    pr = pull()
    pr["reviewThreads"] = {"totalCount": 0, "nodes": []}
    monkeypatch.setattr(approvals, "pull_request", lambda _n: pr)
    monkeypatch.setattr(
        approvals, "diff_lines", lambda _b, _h: {"app.py": [10, 11, 12, 13, 30, 31]}
    )
    monkeypatch.setattr(approvals, "post_review", lambda *_a, **_k: None)
    monkeypatch.setattr(approvals, "hand_over", lambda _n: None)


@pytest.fixture
def collector():
    got: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append({"path": self.path, "json": json.loads(body)})
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_a: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", got
    server.shutdown()


def attrs(span: dict[str, Any]) -> dict[str, Any]:
    return {a["key"]: next(iter(a["value"].values())) for a in span["attributes"]}


def record(tmp_path: Path) -> int:
    report = tmp_path / "report.md"
    report.write_text(REPORT)
    return approvals.main(["record", "verdict", "7", str(report)])


def test_verdict_otel_posts_the_span_with_its_attributes(
    forge: None, collector, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url + "/")
    assert record(tmp_path) == 0
    assert got[0]["path"] == "/v1/traces"
    resource = got[0]["json"]["resourceSpans"][0]
    assert resource["resource"]["attributes"] == [
        {"key": "service.name", "value": {"stringValue": "gatekeeper"}}
    ]
    span = resource["scopeSpans"][0]["spans"][0]
    assert span["name"] == "verifier.verdict"
    found = attrs(span)
    assert set(found) == {
        "pass_num",
        "post_satisfied",
        "blocker",
        "major",
        "minor",
        "reverted",
        "family",
        "repo",
        "pr",
    }
    assert found["pr"] == "7"
    assert found["reverted"] is False
    assert found["family"]
    assert found["repo"] == pull()["baseRepository"]["nameWithOwner"]


def test_verdict_otel_span_name_is_the_deployments_when_set(
    forge: None, collector, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", url + "/custom")
    monkeypatch.setenv("GATEKEEPER_VERDICT_SPAN_NAME", "team.verifier.verdict")
    assert record(tmp_path) == 0
    assert got[0]["path"] == "/custom"
    assert got[0]["json"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["name"] == (
        "team.verifier.verdict"
    )


def test_verdict_otel_attributes_take_the_names_the_deployment_gives(
    forge: None, collector, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)
    names = {"family": "team.v.family", "pr": "team.pr", "blocker": "team.v.blocker_count"}
    monkeypatch.setenv("GATEKEEPER_VERDICT_ATTRIBUTES", json.dumps(names))
    assert record(tmp_path) == 0
    found = attrs(got[0]["json"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0])
    assert {"team.v.family", "team.pr", "team.v.blocker_count", "pass_num", "repo"} <= set(found)
    assert not {"family", "pr", "blocker"} & set(found)


def test_verdict_otel_a_bad_attribute_map_warns_and_keeps_the_names(
    forge: None,
    collector,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)
    monkeypatch.setenv("GATEKEEPER_VERDICT_ATTRIBUTES", "[1")
    assert record(tmp_path) == 0
    assert "pass_num" in attrs(got[0]["json"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0])
    assert "GATEKEEPER_VERDICT_ATTRIBUTES ignored" in capsys.readouterr().err


def test_verdict_otel_sends_nothing_when_no_endpoint_is_set(
    forge: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sent: list[object] = []
    monkeypatch.setattr(approvals.verdict_otel, "emit", sent.append)
    assert record(tmp_path) == 0
    assert sent == []


def test_verdict_otel_unreachable_endpoint_warns_and_the_verdict_still_records(
    forge: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")
    assert record(tmp_path) == 0
    assert "verdict span not sent" in capsys.readouterr().err
