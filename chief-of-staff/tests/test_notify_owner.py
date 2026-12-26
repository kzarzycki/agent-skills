"""notify-owner: a 0600 Apprise config, no secret in argv or output, setup confirmed by the owner (#5294).

Apprise is a stub here, so no test reaches a network; acceptance/5294 runs the real one.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import notify_owner

TOKEN = "tk_0123456789abcdefghijklmnopqrs"
URL = f"ntfys://{TOKEN}@push.example/owner"

STUB = """
import json, logging, os

class AppriseConfig:
    def add(self, path):
        self.path = path

class Service:
    secure_protocol = "ntfys"
    priority = "default"

class Apprise:
    def add(self, config):
        self.config = config
        self.services = [Service()] if open(config.path).read().strip() else []

    def __iter__(self):
        return iter(self.services)

    def notify(self, title, body):
        url = open(self.config.path).read().strip()
        logging.getLogger("apprise").critical("posting to %s", url)
        if os.environ.get("STUB_MODE") == "raise":
            raise RuntimeError(url)
        with open(os.environ["STUB_LOG"], "w") as log:
            json.dump([title, body, self.services[0].priority, self.config.path], log)
        return os.environ.get("STUB_MODE") != "reject"
"""


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "apprise.yml"
    path.write_text(URL + "\n")
    path.chmod(0o600)
    return path


def run(tmp_path: Path, *args: str, mode: str = "") -> subprocess.CompletedProcess:
    """The script in its own process, with a stub `apprise` and nothing of Omnigent's."""
    (tmp_path / "apprise.py").write_text(STUB)
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        "PYTHONPATH": str(tmp_path),
        "STUB_LOG": str(tmp_path / "sent.json"),
        "STUB_MODE": mode,
    }
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "notify_owner.py"), *args],
        env=env,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        check=False,
    )


def test_send_runs_standalone_and_hands_apprise_the_config_file(
    tmp_path: Path, config: Path
) -> None:
    done = run(
        tmp_path,
        "send",
        "--title",
        "Login needed",
        "--link",
        "https://ui.example/inbox",
        "--urgency",
        "urgent",
        "--config",
        str(config),
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert (tmp_path / "sent.json").read_text() == (
        f'["Login needed", "https://ui.example/inbox", "max", "{config}"]'
    )


def test_the_environment_names_the_config_unless_a_flag_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTIFY_OWNER_CONFIG", "/from/env.yml")
    assert notify_owner.config_path() == Path("/from/env.yml")
    assert notify_owner.config_path("/from/flag.yml") == Path("/from/flag.yml")


def test_the_default_config_is_under_home_and_url_is_a_link_alias(tmp_path: Path) -> None:
    default = tmp_path / ".config" / "notify-owner" / "apprise.yml"
    notify_owner.write_config(default, URL)
    done = run(tmp_path, "send", "--title", "Hi", "--url", "https://ui.example")
    assert done.returncode == 0, done.stderr
    assert "https://ui.example" in (tmp_path / "sent.json").read_text()


@pytest.mark.parametrize("mode", ["raise", "reject"])
@pytest.mark.parametrize("flags, code", [([], 1), (["--non-blocking"], 0)])
def test_a_failed_delivery_is_reported_without_the_url_or_token(
    tmp_path: Path, config: Path, mode: str, flags: list[str], code: int
) -> None:
    done = run(tmp_path, "send", "--title", "Hi", "--config", str(config), *flags, mode=mode)
    assert done.returncode == code
    assert "not sent" in done.stderr
    assert TOKEN not in done.stdout + done.stderr
    assert "ntfys://" not in done.stdout + done.stderr


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620])
def test_a_config_others_can_reach_is_refused(tmp_path: Path, config: Path, mode: int) -> None:
    config.chmod(mode)
    done = run(tmp_path, "send", "--title", "Hi", "--config", str(config))
    assert done.returncode == 1
    assert "0600" in done.stderr
    assert not (tmp_path / "sent.json").exists()


def test_a_missing_or_empty_config_is_not_sent(tmp_path: Path, config: Path) -> None:
    missing = run(tmp_path, "send", "--title", "Hi", "--config", str(tmp_path / "none.yml"))
    config.write_text("")
    empty = run(tmp_path, "send", "--title", "Hi", "--config", str(config))
    assert (missing.returncode, empty.returncode) == (1, 1)
    assert "setup" in missing.stderr
    assert "no usable service" in empty.stderr


@pytest.mark.parametrize(
    "title, link",
    [
        (TOKEN, None),
        (f"see {URL}", None),
        ("password: hunter2hunter2", None),
        ("x" * 121, None),
        ("two\nlines", None),
        (" ", None),
        ("Hi", "https://user:pass@ui.example"),
        ("Hi", f"https://ui.example/?t={TOKEN}"),
        ("Hi", "https://ui.example/?token=abcdefgh12345678"),
        ("Hi", "file:///etc/passwd"),
        ("Hi", "http://["),
        ("Hi", "ftp://ui.example/file"),
        ("Hi", "https://ui.example/a b"),
        ("Hi", "https://ui.example/" + "x" * 500),
    ],
)
def test_a_secret_like_or_oversized_payload_is_refused_unquoted(
    tmp_path: Path, config: Path, title: str, link: str | None
) -> None:
    args = ["send", "--title", title, "--config", str(config)]
    done = run(tmp_path, *args, *(["--link", link] if link else []))
    assert done.returncode == 2
    assert not (tmp_path / "sent.json").exists()
    for given in (title, link):
        assert not given or not given.strip() or given not in done.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["send", "--title", "Hi", "--token", TOKEN],
        ["send", "--title", "Hi", "--urgency", TOKEN],
        [URL],
    ],
)
def test_a_token_typed_as_an_argument_is_never_echoed(tmp_path: Path, args: list[str]) -> None:
    done = run(tmp_path, *args)
    assert done.returncode == 2
    assert TOKEN not in done.stdout + done.stderr


def answers(events: list[str], replies: list[str]):
    queue = iter(replies)

    def ask(prompt: str) -> str:
        events.append(prompt)
        return next(queue)

    return ask


@pytest.mark.parametrize("arrived, code", [("y", 0), ("n", 1), ("", 1)])
def test_setup_order_and_arrival_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arrived: str,
    code: int,
) -> None:
    events: list[str] = []
    path = tmp_path / "new" / "apprise.yml"
    monkeypatch.setattr("builtins.print", lambda *a, **k: events.append(" ".join(map(str, a))))

    def secret() -> str:
        events.append("hidden prompt")
        return TOKEN

    def transport(*args) -> bool:
        events.append("test push")
        return True

    ask = answers(events, ["push.example:8443", "", "yes", arrived])
    assert notify_owner.setup(path, ask, secret, transport) == code

    order = ["hidden prompt", "Wrote", "On the phone", "ready?", "test push", "arrive on"]
    found = [next(i for i, event in enumerate(events) if mark in event) for mark in order]
    assert found == sorted(found)
    assert TOKEN not in "".join(events)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert f"ntfys://{TOKEN}@push.example:8443/owner?" in path.read_text()
    assert ("Setup done." in events) == (code == 0)


def test_setup_sends_nothing_until_the_phone_is_ready(tmp_path: Path) -> None:
    pushed: list[tuple] = []
    ask = answers([], ["https://push.example", "owner", "n"])
    code = notify_owner.setup(tmp_path / "a.yml", ask, lambda: TOKEN, lambda *a: pushed.append(a))
    assert (code, pushed) == (1, [])


def test_setup_fails_when_the_test_push_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def transport(*args) -> bool:
        raise OSError(URL)

    ask = answers([], ["https://push.example", "owner", "y"])
    assert notify_owner.setup(tmp_path / "a.yml", ask, lambda: TOKEN, transport) == 1
    out, err = capsys.readouterr()
    assert "Test push failed" in err
    assert TOKEN not in out + err


def test_setup_never_asks_for_or_prints_the_phone_login(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    prompts: list[str] = []
    ask = answers(prompts, ["https://push.example", "owner", "y", "y"])
    notify_owner.setup(tmp_path / "a.yml", ask, lambda: TOKEN, lambda *a: True)
    assert len(prompts) == 4
    assert not any(word in p.lower() for p in prompts for word in ("password", "login"))
    assert TOKEN not in capsys.readouterr().out


@pytest.mark.parametrize(
    "replies, token",
    [
        (["http://push.example"], TOKEN),
        (["https://u:p@push.example"], TOKEN),
        (["https://push.example/path"], TOKEN),
        (["https://ntfy.sh"], TOKEN),
        (["https://["], TOKEN),
        (["https://push.example", "bad/topic"], TOKEN),
        (["https://push.example", "owner"], ""),
    ],
)
def test_setup_refuses_bad_input_and_writes_nothing(
    tmp_path: Path, replies: list[str], token: str
) -> None:
    path = tmp_path / "a.yml"
    with pytest.raises(notify_owner.Refused):
        notify_owner.setup(path, answers([], replies), lambda: token, lambda *a: True)
    assert not path.exists()


def test_the_token_is_never_read_with_echo(monkeypatch: pytest.MonkeyPatch) -> None:
    def echoing(prompt: str) -> str:
        warnings.warn("cannot hide", notify_owner.getpass.GetPassWarning, stacklevel=2)
        return TOKEN

    monkeypatch.setattr(notify_owner.getpass, "getpass", echoing)
    with pytest.raises(notify_owner.Refused):
        notify_owner.read_token()


def test_rewriting_a_loose_config_tightens_it(config: Path) -> None:
    config.chmod(0o644)
    notify_owner.write_config(config, URL)
    assert stat.S_IMODE(config.stat().st_mode) == 0o600
    assert [p.name for p in config.parent.iterdir()] == ["apprise.yml"]


def test_redaction_covers_the_named_patterns() -> None:
    for secret in (URL, "ntfy://host/t", "https://a:b@host/x", TOKEN):
        assert secret not in notify_owner.redact(f"failed: {secret} end")
