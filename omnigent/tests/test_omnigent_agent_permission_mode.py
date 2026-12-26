"""``Omnigent.permission_mode_of``: what it reads from an agent's downloaded spec (#2982)."""

import io
import tarfile
from email.message import Message
from urllib.error import HTTPError

import pytest
from test_omnigent_agent import _agent_server, _bundle, _copies, omnigent_agent


def _archive(files: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, text in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(text.encode())
            tar.addfile(info, io.BytesIO(text.encode()))
    return out.getvalue()


BLOCK = "executor:\n  config:\n    permission_mode: {}\n"


@pytest.mark.parametrize(
    ("files", "mode"),
    [
        ({"config.yaml": BLOCK.format("bypassPermissions")}, "bypassPermissions"),
        ({"./config.yaml": BLOCK.format("'plan'  # why")}, "plan"),
        ({"config.yaml": "executor: {config: {cwd: /w, permission_mode: plan}}\n"}, "plan"),
        ({"config.yaml": "name: a\n"}, ""),
        ({"config.yaml": "# permission_mode: plan\n"}, ""),
        ({"README.md": BLOCK.format("plan")}, ""),
        ({"config.yaml": 'executor:\n  config:\n    "permission_mode": "plan"\n'}, "plan"),
        # a declared nothing is no mode, unless quoted
        ({"config.yaml": BLOCK.format("null")}, ""),
        ({"config.yaml": BLOCK.format("~")}, ""),
        ({"config.yaml": BLOCK.format("")}, ""),
        ({"config.yaml": BLOCK.format("'null'")}, "null"),
        # only executor.config's key counts, not the same words elsewhere
        (
            {"config.yaml": "instructions: |\n  permission_mode: auto\n" + BLOCK.format("plan")},
            "plan",
        ),
        (
            {"config.yaml": "instructions: |\n  permission_mode: auto\nexecutor:\n  config: {}\n"},
            "",
        ),
        ({"config.yaml": "permission_mode: auto\nexecutor:\n  permission_mode: auto\n"}, ""),
        ({"config.yaml": "executor: claude-native\n"}, ""),
        ({"config.yaml": ""}, ""),
        # "./" adds no depth, so the agent's own config still beats a sub-agent's listed first
        (
            {"sub/config.yaml": BLOCK.format("plan"), "./config.yaml": BLOCK.format("auto")},
            "auto",
        ),
        # a file whose name only ends in config.yaml is another file
        (
            {"old-config.yaml": BLOCK.format("plan"), "agent/config.yaml": BLOCK.format("auto")},
            "auto",
        ),
        # a sub-agent's own config, listed first, is not the agent's
        (
            {"agents/sub/config.yaml": BLOCK.format("plan"), "config.yaml": BLOCK.format("auto")},
            "auto",
        ),
    ],
)
def test_the_mode_is_the_one_the_agent_s_own_config_declares(
    monkeypatch: pytest.MonkeyPatch, files: dict[str, str], mode: str
) -> None:
    asked: list[tuple] = []

    def call(self: object, method: str, path: str, **options: object) -> bytes:
        asked.append((method, path, options))
        return _archive(files)

    monkeypatch.setattr(omnigent_agent.Omnigent, "call", call)
    og = object.__new__(omnigent_agent.Omnigent)
    assert og.permission_mode_of("c1") == mode
    assert asked == [("GET", "/v1/agents/c1/download", {"raw": True})]


def test_a_raw_call_returns_the_body_unparsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(omnigent_agent, "urlopen", lambda *_, **__: io.BytesIO(b'{"a": 1}'))
    og = object.__new__(omnigent_agent.Omnigent)
    og.base, og._token = "http://omnigent.test", "t"
    assert og.call("GET", "/x", raw=True) == b'{"a": 1}'
    assert og.call("GET", "/x") == {"a": 1}


def _reader(monkeypatch: pytest.MonkeyPatch, body: bytes) -> object:
    monkeypatch.setattr(omnigent_agent.Omnigent, "call", lambda *_, **__: body)
    return object.__new__(omnigent_agent.Omnigent)


def test_a_directory_called_config_yaml_is_not_the_config(monkeypatch: pytest.MonkeyPatch) -> None:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        folder = tarfile.TarInfo("config.yaml")
        folder.type = tarfile.DIRTYPE
        tar.addfile(folder)
        text = BLOCK.format("plan").encode()
        info = tarfile.TarInfo("agent/config.yaml")
        info.size = len(text)
        tar.addfile(info, io.BytesIO(text))
    assert _reader(monkeypatch, out.getvalue()).permission_mode_of("c1") == "plan"


GOOD = _archive({"config.yaml": BLOCK.format("plan") + "# " + "x" * 50})


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"<html>not an archive</html>",
        GOOD[: len(GOOD) // 2],
        GOOD[:10] + b"\xff" * 40,  # a gzip header over bytes that do not inflate
    ],
    ids=["empty", "not-gzip", "truncated", "corrupt"],
)
def test_an_unreadable_download_fails_naming_the_agent(
    monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    with pytest.raises(omnigent_agent.Fail, match=r"agent c1's downloaded spec is no readable"):
        _reader(monkeypatch, body).permission_mode_of("c1")


@pytest.mark.parametrize("error", [tarfile.ReadError, EOFError, OSError, omnigent_agent.zlib.error])
def test_each_way_reading_an_archive_breaks_fails_naming_the_agent(
    monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise error("broken")

    og = _reader(monkeypatch, GOOD)
    monkeypatch.setattr(omnigent_agent.tarfile, "open", broken)
    with pytest.raises(omnigent_agent.Fail, match=r"agent c1's .*broken"):
        og.permission_mode_of("c1")


def test_a_spec_that_is_not_yaml_fails_naming_the_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    og = _reader(monkeypatch, _archive({"config.yaml": "executor: [\n"}))
    with pytest.raises(omnigent_agent.Fail, match=r"agent c1's .*config\.yaml: not YAML"):
        og.permission_mode_of("c1")


def _server_answering_downloads(
    monkeypatch: pytest.MonkeyPatch, pages: dict[str, object], codes: dict[str, int]
) -> list[tuple]:
    """``_agent_server``, but the HTTP request for agent ``i``'s download answers ``codes[i]``, through the real ``call``."""
    real = omnigent_agent.Omnigent.call
    calls = _agent_server(monkeypatch, pages)
    stub = omnigent_agent.Omnigent.call

    def call(
        self: object, method: str, path: str, body: object = None, **options: object
    ) -> object:
        agent = path.removesuffix("/download").rpartition("/")[2]
        if path.endswith("/download") and agent in codes:
            self.base, self._token = "http://omnigent.test", "t"
            return real(self, method, path, body, **options)
        return stub(self, method, path, body, **options)

    def refuse(request: object, **_: object) -> None:
        agent = request.full_url.removesuffix("/download").rpartition("/")[2]
        raise HTTPError(request.full_url, codes[agent], "refused", Message(), io.BytesIO(b""))

    monkeypatch.setattr(omnigent_agent.Omnigent, "call", call)
    monkeypatch.setattr(omnigent_agent, "urlopen", refuse)
    monkeypatch.setattr(omnigent_agent, "RETRY_SECONDS", ())
    return calls


@pytest.mark.parametrize("code", [404, 405])
def test_a_server_with_no_download_route_still_starts_identical_copies_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], code: int
) -> None:
    calls = _server_answering_downloads(monkeypatch, _copies({}), {"c1": code, "c2": code})
    omnigent_agent.Omnigent().create("claude-cloud", "t")
    assert calls[-1][2]["agent_id"] == "c2"
    assert "c1, c2 are all called claude-cloud" in (err := capsys.readouterr().err)
    assert "permission modes were not compared" in err


def test_compared_modes_print_no_note(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _agent_server(monkeypatch, _copies({}))
    omnigent_agent.Omnigent().create("claude-cloud", "t")
    assert "not compared" not in capsys.readouterr().err


def test_a_server_with_no_download_route_still_refuses_copies_whose_configs_differ(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = _copies({"instructions": "other"})
    _server_answering_downloads(monkeypatch, pages, {"c1": 404, "c2": 404})
    with pytest.raises(omnigent_agent.Fail, match=r"c1 \(version 1, permission mode unknown\), c2"):
        omnigent_agent.Omnigent().create("claude-cloud", "t")


def test_a_copy_whose_spec_is_gone_does_not_match_one_that_was_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = {**_copies({}), "/v1/agents/c2/download": _bundle(None)}
    _server_answering_downloads(monkeypatch, pages, {"c1": 404})
    with pytest.raises(omnigent_agent.Fail, match=r"mode unknown\), c2 \(.* mode none\)"):
        omnigent_agent.Omnigent().create("claude-cloud", "t")


@pytest.mark.parametrize("code", [403, 500, 503])
def test_any_other_download_failure_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    calls = _server_answering_downloads(monkeypatch, _copies({}), {"c1": code, "c2": code})
    with pytest.raises(omnigent_agent.Fail, match=f"/v1/agents/c1/download: HTTP {code}"):
        omnigent_agent.Omnigent().create("claude-cloud", "t")
    assert all(path != "/v1/sessions" for _, path, _ in calls)
