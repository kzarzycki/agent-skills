"""#4468: a ``login-status`` refresh that never reached the server (``network_error``, a TLS reset, a
timeout) is not a refused login: the watch keeps the last state and retries after ``LOGIN_RETRY``, as a
5xx does (#3254). Only the server's own refusal or an expired grant asks the owner to log in."""

WATCHES_LOGIN = True  # conftest's no-op `login_watch` stays off for this module

from pathlib import Path

import pytest
from test_omnigent_agent import omnigent_agent as oa
from test_omnigent_login_watch_2119 import Rig


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Rig:
    return Rig(monkeypatch, tmp_path)


@pytest.mark.parametrize(
    "reason",
    [
        "network_error",
        "network_error: TLS handshake reset",
        "timeout",
        "timed_out",
        "connection_error",
        "connection_reset",
        "unreachable",
        "tls_handshake_failed",
        "dns_failure",
    ],
)
def test_a_refresh_that_never_reached_the_server_is_retried_not_alerted(
    rig: Rig, reason: str
) -> None:
    rig.code, rig.reason = 2, reason
    rig.watch(0)
    assert rig.alerts == []
    assert any(k == "login-cli" and m and "unreachable" in m for k, m in rig.notes)
    rig.watch(oa.LOGIN_RETRY + 1)
    assert len(rig.runs) == 2


def test_a_network_error_keeps_the_last_state(rig: Rig) -> None:
    rig.code = 1  # expiring, alerted once
    rig.watch(0)
    rig.code, rig.reason = 2, "network_error"
    rig.watch(oa.LOGIN_POLL)
    assert len(rig.alerts) == 1 and rig.memo["label"] == "expiring"
    assert rig.memo["why"] == "grant ends soon"


@pytest.mark.parametrize(
    "reason", ["refused_http_401", "refused_http_403", "invalid_grant", "expired", "grant_expired"]
)
def test_the_server_refusing_or_an_expired_grant_still_asks_for_a_login(
    rig: Rig, reason: str
) -> None:
    rig.code, rig.reason = 2, reason
    rig.watch(0)
    [(eid, line)] = rig.alerts
    assert eid.startswith("login:cannot-renew:") and reason in line
    assert "`omnigent login https://omni.example`" in line
