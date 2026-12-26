"""The gatekeeper's timing spans (gatekeeper_otel.py, #5154): their OTLP/HTTP payload, that an unreachable collector
changes nothing and says nothing, and that an unset endpoint sends nothing."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from approvals_harness import approvals

otel = approvals.gatekeeper_otel


@pytest.fixture(autouse=True)
def no_dead_collectors(monkeypatch: pytest.MonkeyPatch) -> None:
    """One test's failed post must not stop the next test's: the set is the process's, not a test's."""
    monkeypatch.setattr(otel, "DEAD", set())


@pytest.fixture
def collector():
    got: list[dict[str, Any]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append({"path": self.path, "headers": dict(self.headers), "json": json.loads(body)})
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_a: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", got
    server.shutdown()
    server.server_close()


def span_of(post: dict[str, Any]) -> dict[str, Any]:
    return post["json"]["resourceSpans"][0]["scopeSpans"][0]["spans"][0]


def attrs(span: dict[str, Any]) -> dict[str, Any]:
    return {a["key"]: next(iter(a["value"].values())) for a in span["attributes"]}


def test_step_span_payload(collector, monkeypatch: pytest.MonkeyPatch) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url + "/")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", "authorization=Bearer%20abc,x-team=a")
    assert approvals.traced_check("lint", ["sh", "-c", "exit 2"])[0] == 2
    assert got[0]["path"] == "/v1/traces"
    assert got[0]["headers"]["Authorization"] == "Bearer abc"
    assert got[0]["headers"]["X-Team"] == "a"
    resource = got[0]["json"]["resourceSpans"][0]["resource"]
    assert resource["attributes"] == [
        {"key": "service.name", "value": {"stringValue": "gatekeeper"}}
    ]
    span = span_of(got[0])
    assert span["name"] == "gatekeeper.step"
    assert len(span["traceId"]) == 32 and len(span["spanId"]) == 16
    assert int(span["endTimeUnixNano"]) > int(span["startTimeUnixNano"])
    assert span["status"] == {"code": 2}
    # names and exit codes only: the command line never leaves the host
    assert attrs(span) == {
        "gatekeeper.step": "lint",
        "gatekeeper.exit_code": "2",
        "gatekeeper.outcome": "failed",
    }


@pytest.mark.parametrize(
    ("argv", "command", "step"),
    [
        (["check", "merge", "7"], "check", "merge"),
        (["land", "7"], "land", None),
        (["record", "verdict", "7", "report.md"], "record", "verdict"),
        (["verdict", "7", "report.md"], "record", "verdict"),
    ],
)
def test_command_span(
    collector,
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    command: str,
    step: str | None,
) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)

    def verb(*_a: object) -> int:
        approvals.traced_check("lint", ["true"])
        return 3

    monkeypatch.setattr(approvals, "dispatch", verb)
    assert approvals.main(argv) == 3
    inner, outer = (span_of(post) for post in got)
    assert outer["name"] == "gatekeeper.command"
    wanted = {
        "gatekeeper.command": command,
        "gatekeeper.exit_code": "3",
        "gatekeeper.outcome": "waiting",
    }
    assert attrs(outer) == wanted | ({"gatekeeper.step": step} if step else {})
    assert attrs(inner)["gatekeeper.command"] == command
    assert inner["traceId"] == outer["traceId"]
    assert inner["parentSpanId"] == outer["spanId"]
    assert "TRACEPARENT" not in os.environ


def test_span_joins_the_callers_trace(collector, monkeypatch: pytest.MonkeyPatch) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)
    caller = f"00-{'a' * 32}-{'b' * 16}-01"
    monkeypatch.setenv("TRACEPARENT", caller)
    approvals.traced_check("lint", ["true"])
    span = span_of(got[0])
    assert (span["traceId"], span["parentSpanId"]) == ("a" * 32, "b" * 16)
    assert os.environ["TRACEPARENT"] == caller


def test_a_check_out_of_time_is_a_timeout(collector, monkeypatch: pytest.MonkeyPatch) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)
    approvals.traced_check("slow", ["sleep", "30"], budget=0.2)
    assert attrs(span_of(got[0]))["gatekeeper.outcome"] == "timeout"


def test_a_block_that_raises_is_an_error(collector, monkeypatch: pytest.MonkeyPatch) -> None:
    url, got = collector
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)
    with pytest.raises(OSError):
        approvals.traced_check("gone", ["/no/such/program"])
    assert attrs(span_of(got[0])) == {"gatekeeper.step": "gone", "gatekeeper.outcome": "error"}


@pytest.mark.parametrize("url", ["http://127.0.0.1:9", "not a url"])
# pytest takes a thread's uncaught exception off stderr, so it has to fail the test as a warning
@pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")
def test_unreachable_collector_is_silent(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], url: str
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", url)
    assert approvals.traced_check("lint", ["true"])[0] == 0
    assert capfd.readouterr() == ("", "")


def test_a_silent_collector_is_waited_for_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(otel, "TIMEOUT", 0.5)
    with socket.create_server(("127.0.0.1", 0)) as mute:  # accepts, never answers
        monkeypatch.setenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT", f"http://127.0.0.1:{mute.getsockname()[1]}"
        )
        began = time.monotonic()
        for _ in range(8):
            assert approvals.traced_check("lint", ["true"])[0] == 0
        assert time.monotonic() - began < 8 * 0.5


def test_no_endpoint_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(otel, "_post", lambda *_a: pytest.fail("posted with no endpoint"))
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "http://127.0.0.1:9")
    assert approvals.traced_check("lint", ["true"])[0] == 0
    assert "TRACEPARENT" not in os.environ
