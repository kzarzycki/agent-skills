"""`omnigent_telemetry.py` follows every page of `/v1/usage/telemetry` and fails loudly when a source fails (T9)."""

from __future__ import annotations

import json

import pytest
from test_omnigent_telemetry import NOW, SINCE, TELEMETRY, USAGE, session, telemetry


class Pages:
    """A fake server answering `/v1/usage/telemetry` page by page, the usage call from `USAGE`."""

    def __init__(self, pages: list[object]) -> None:
        self.pages, self.paths = pages, []

    def __call__(self, named: str = "") -> Pages:
        return self

    def call(self, method: str, path: str, **_kw: object) -> object:
        if path.startswith("/v1/usage?"):
            return USAGE
        self.paths.append(path)
        page = self.pages[len(self.paths) - 1]
        if isinstance(page, Exception):
            raise page
        return page


def page(ids: list[str], **extra: object) -> dict:
    return {**TELEMETRY, "sessions": [session(i, i) for i in ids], "truncated": [], **extra}


def test_pages_are_followed_by_cursor_and_their_sessions_merged() -> None:
    server = Pages(
        [
            page(["a", "b"], next_cursor="c 1", truncated=["x"]),
            page(["b", "c"], next_cursor="c2", truncated=["x", "y"]),
            page(["d"]),
        ]
    )
    got = telemetry.fetch_telemetry(server, SINCE, int(NOW), 2)
    assert [s["id"] for s in got["sessions"]] == ["a", "b", "c", "d"]
    assert got["truncated"] == ["x", "y"]
    assert server.paths[0].endswith("&max_sessions=2")
    assert server.paths[1].endswith("&cursor=c%201") and server.paths[2].endswith("&cursor=c2")


def test_has_more_without_a_cursor_pages_by_offset() -> None:
    server = Pages([page(["a", "b"], has_more=True), page(["c"], has_more=False)])
    got = telemetry.fetch_telemetry(server, SINCE, int(NOW), 2)
    assert [s["id"] for s in got["sessions"]] == ["a", "b", "c"]
    assert server.paths[1].endswith("&offset=2")


def test_an_unpaginated_response_is_one_request() -> None:
    server = Pages([TELEMETRY])
    got = telemetry.fetch_telemetry(server, SINCE, int(NOW), 500)
    assert len(server.paths) == 1 and len(got["sessions"]) == len(TELEMETRY["sessions"])


def test_a_cursor_that_does_not_advance_is_an_error_not_a_loop() -> None:
    server = Pages([page(["a"], next_cursor="same")] * 3)
    with pytest.raises(telemetry.Fail, match="does not advance"):
        telemetry.fetch_telemetry(server, SINCE, int(NOW), 1)


@pytest.mark.parametrize("failure", ["HTTP 422 Unprocessable", "timed out"])
def test_a_failed_page_fails_the_run_loudly(monkeypatch, capsys, failure: str) -> None:
    server = Pages([page(["a"], next_cursor="c2"), telemetry.Fail(failure)])
    monkeypatch.setattr(telemetry, "Omnigent", server)
    monkeypatch.setattr(telemetry, "codex_rate_limits", lambda: None)
    assert telemetry.main(["--json"]) == 1
    out, err = capsys.readouterr()
    assert "ERROR: the report is incomplete" in err and failure in err
    left_out = json.loads(out)["left_out"]
    assert all(failure in left_out[name] for name in telemetry.API_SECTIONS)
