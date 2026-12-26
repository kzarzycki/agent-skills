"""``Omnigent.permission_mode_of``: what it reads from an agent's downloaded spec (#2982)."""

import io
import tarfile

import pytest
from test_omnigent_agent import omnigent_agent


def _archive(files: dict[str, str], dirs: tuple[str, ...] = ()) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name in dirs:
            folder = tarfile.TarInfo(name)
            folder.type = tarfile.DIRTYPE
            tar.addfile(folder)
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
        # a sub-agent's own config, listed first, is not the agent's
        (
            {"agents/sub/config.yaml": BLOCK.format("plan"), "config.yaml": BLOCK.format("auto")},
            "auto",
        ),
        # "./" doesn't make a path deeper
        (
            {"sub/config.yaml": BLOCK.format("plan"), "./config.yaml": BLOCK.format("auto")},
            "auto",
        ),
        ({"xconfig.yaml": BLOCK.format("plan"), "a/config.yaml": BLOCK.format("auto")}, "auto"),
        (
            {"config.yaml": "instructions: |\n  permission_mode: auto\n" + BLOCK.format("plan")},
            "plan",
        ),
        ({"config.yaml": "instructions: |\n  permission_mode: auto\n"}, ""),
        ({"config.yaml": BLOCK.format("null")}, ""),
        ({"config.yaml": BLOCK.format("~")}, ""),
        ({"config.yaml": 'executor:\n  config:\n    "permission_mode" : plan\n'}, "plan"),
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


def _fake(monkeypatch: pytest.MonkeyPatch, answer: bytes | int):
    def call(self: object, method: str, path: str, **options: object) -> bytes:
        if isinstance(answer, int):
            failure = omnigent_agent.Fail(f"{method} {path}: HTTP {answer}")
            failure.status = answer
            raise failure
        return answer

    monkeypatch.setattr(omnigent_agent.Omnigent, "call", call)
    return object.__new__(omnigent_agent.Omnigent)


def test_a_directory_called_config_yaml_is_not_the_config(monkeypatch: pytest.MonkeyPatch) -> None:
    blob = _archive({"a/config.yaml": BLOCK.format("auto")}, dirs=("config.yaml",))
    assert _fake(monkeypatch, blob).permission_mode_of("c1") == "auto"


def test_a_server_without_the_download_route_leaves_the_mode_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _fake(monkeypatch, 404).permission_mode_of("c1") is None
    with pytest.raises(omnigent_agent.Fail, match="HTTP 500"):
        _fake(monkeypatch, 500).permission_mode_of("c1")


@pytest.mark.parametrize(
    "blob", [b"", b"<html></html>", _archive({"config.yaml": "name: a\n" * 500})[:40]]
)
def test_an_unreadable_download_fails_naming_the_agent(
    monkeypatch: pytest.MonkeyPatch, blob: bytes
) -> None:
    with pytest.raises(omnigent_agent.Fail, match="agent c1: unreadable spec download"):
        _fake(monkeypatch, blob).permission_mode_of("c1")
