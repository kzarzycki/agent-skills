"""``start`` through the command line against a stand-in server over real HTTP (#5621): the server
holds a session of the title, and only a create that got no answer, or a gateway's, may brief it."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import no_sleep, trusted_folders  # noqa: F401  (fixtures, applied by name)

omnigent_agent = base.omnigent_agent


class Server(ThreadingHTTPServer):
    status: int | None = None  # what the create answers; None: nothing within the timeout

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.asked: list[str] = []
        self.items: list[dict] = []  # what was posted to the session, as its history shows it
        self.release = threading.Event()


class Handler(BaseHTTPRequestHandler):
    server: Server

    def answer(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self.server.asked.append(f"GET {self.path}")
        if self.path == "/v1/agents":
            self.answer(
                200,
                {"data": [{"id": "a1", "name": "claude-native-ui", "harness": "claude-native"}]},
            )
        elif self.path == "/v1/hosts":
            self.answer(200, {"hosts": [{"host_id": "h", "name": "here", "status": "online"}]})
        elif self.path.startswith("/v1/sessions?"):
            row = {"id": "s0", "title": "t", "created_at": time.time() + 1}
            self.answer(200, {"data": [row]})
        elif self.path.startswith("/v1/sessions/s0/items"):
            self.answer(200, {"data": self.server.items[::-1]})
        elif self.path.startswith("/v1/sessions/s0"):
            self.answer(200, {"id": "s0", "title": "t", "status": "idle", "data": []})
        else:
            self.answer(200, {"data": []})

    def do_POST(self) -> None:
        self.server.asked.append(f"POST {self.path}")
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/v1/sessions/s0/events":
            item = {"id": str(len(self.server.items)), "type": "message", **body.get("data", {})}
            self.server.items.append(item)
        if self.path != "/v1/sessions":
            self.answer(200, {})
        elif self.server.status is None:
            self.server.release.wait(10)
        else:
            self.answer(self.server.status, {"error": {"message": "host is at its max_load"}})

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    config = tmp_path / "config.yaml"
    config.write_text("host:\n  host_id: h\n")
    monkeypatch.setattr(omnigent_agent, "CONFIG", config)
    monkeypatch.setattr(omnigent_agent.Omnigent, "token", lambda self: "t")
    monkeypatch.setattr(omnigent_agent, "HTTP_SECONDS", 1.0)
    monkeypatch.setattr(omnigent_agent, "POLL_SECONDS", 0.1)
    monkeypatch.chdir(tmp_path)
    server = Server()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.release.set()
    server.shutdown()
    server.server_close()


def start(server: Server, tmp_path: Path) -> int:
    url = f"http://127.0.0.1:{server.server_port}"
    words = ["--server", url, "start", "claude", "t", "do X", str(tmp_path / "r.md")]
    words += ["--top-level", "--host", "h", "--workspace", str(tmp_path), "--no-subscribe"]
    return omnigent_agent.main(words)


@pytest.mark.parametrize("status", [503, 500, 403])
def test_a_refused_create_exits_nonzero_and_briefs_nothing(
    server: Server,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    status: int,
) -> None:
    server.status = status
    assert start(server, tmp_path) == 1
    after = server.asked[server.asked.index("POST /v1/sessions") + 1 :]
    assert after == []  # no lookup by title, no brief
    assert f"start failed: POST /v1/sessions: HTTP {status}" in capsys.readouterr().err


@pytest.mark.parametrize("status", [502, 504, None])
def test_a_create_that_failed_in_transit_briefs_the_session_it_made(
    server: Server,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    status: int | None,
) -> None:
    server.status = status
    rc = start(server, tmp_path)
    err = capsys.readouterr().err
    assert rc == 0, err
    assert "briefing session s0, made anyway" in err
    assert "POST /v1/sessions/s0/events" in server.asked
