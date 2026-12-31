"""queue_trends.py: a merge queue's flakes and rejections over 7 days, read from Mergify's comments (#2085, #4290)."""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "chief-of-staff"
    / "scripts"
    / "queue_trends.py"
)
spec = importlib.util.spec_from_file_location("queue_trends", SCRIPT)
assert spec and spec.loader
qt = importlib.util.module_from_spec(spec)
sys.modules["queue_trends"] = qt
spec.loader.exec_module(qt)

NOW = time.time()
DAY = 86400.0


def iso(at: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))


class GitHub:
    """GitHub's comment listing and job logs, as ``gh`` answers them."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.comments: list[dict] = []
        self.logs: dict[int, str] = {}
        self.down: Exception | None = None
        monkeypatch.setattr(qt.OA, "rest_pages", self.pages)
        monkeypatch.setattr(qt.OA, "gh", self.gh)

    def pages(self, path: str) -> list[dict]:
        assert path.startswith("repos/o/r/issues/comments?since=")
        if self.down:
            raise self.down
        return self.comments

    def gh(self, *args: str) -> str:
        job = int(args[1].split("/jobs/")[1].split("/")[0])
        if job not in self.logs:
            raise qt.OA.Fail("HTTP 410")
        return self.logs[job]

    def entry(self, pr: int, *tests: str, code: str = "CHECKS_FAILED", ago: float = 60) -> None:
        """PR ``pr`` left the queue: dequeued on a job whose log fails ``tests``, or merged with no ``code``."""
        cid = len(self.comments) + 1
        state = {"state": "dequeued" if code else "merged", "left_at": iso(NOW - ago)}
        payload = json.dumps(state | ({"dequeue_reason": {"code": code}} if code else {}))
        url = f"https://github.com/o/r/actions/runs/1/job/{cid}"
        body = f"-*- Mergify Payload -*-\n{payload}\n-*- Mergify Payload End -*-"
        if code:
            body += f"\n\nFailing checks:\n- x [`qualify`]({url})\n\n"
        if tests:
            self.logs[cid] = "".join(f"2026-01-01T00:00:00.0Z FAILED {t} - boom\n" for t in tests)
        issue = f"https://api.github.com/repos/o/r/issues/{pr}"
        self.comments.append(
            {"id": cid, "user": {"login": "mergify[bot]"}, "issue_url": issue, "body": body}
        )


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> GitHub:
    return GitHub(monkeypatch)


def run(capsys: pytest.CaptureFixture[str], *flags: str) -> tuple[int, str, str]:
    code = qt.main(["--repo", "o/r", *flags])
    said = capsys.readouterr()
    return code, said.out, said.err


def test_a_test_that_failed_two_prs_is_a_flake_and_no_rejection(hub, capsys) -> None:
    hub.entry(12, "t::flaky")
    hub.entry(13, "t::flaky")
    hub.entry(14, "t::flaky", "t::own")
    code, out, _ = run(capsys, "--json")
    counts = json.loads(out)["o/r"]
    assert code == 1 and counts["flakes"] == {"t::flaky": [12, 13, 14]}
    assert counts["rejected"] == ["3"]  # its own test failed too
    assert "`t::flaky` failed merge-queue runs of #12, #13, #14" in run(capsys)[1]


def test_one_pr_failing_twice_is_no_flake(hub, capsys) -> None:
    hub.entry(12, "t::a")
    hub.entry(12, "t::a")
    code, out, _ = run(capsys)
    assert (code, out) == (0, "o/r: no flake, rejections within bounds\n")


def test_rejections_are_reported_over_a_fifth_of_five_entries(hub, capsys) -> None:
    for pr in range(1, 4):
        hub.entry(pr, code="")
    hub.entry(10, "t::a")
    assert run(capsys)[0] == 0  # 1 of 4: under the floor
    hub.entry(4, code="")
    assert run(capsys)[0] == 0  # 1 of 5: 20% is not over it
    hub.entry(11, "t::b")
    code, out, _ = run(capsys)
    assert code == 1 and "rejected 2 of 6 entries in 7 days (33%, over 20%): #10 (t::a)" in out


def test_an_old_entry_and_a_dequeue_for_another_reason_are_no_rejection(hub, capsys) -> None:
    hub.entry(1, "t::a", ago=8 * DAY)
    hub.entry(2, code="PR_MANUALLY_UNQUEUED")
    counts = json.loads(run(capsys, "--json")[1])["o/r"]
    assert (counts["entries"], counts["rejected"], counts["flakes"]) == (1, [], {})


def test_an_unread_log_is_said_and_its_dequeue_stays_a_rejection(hub, capsys) -> None:
    hub.entry(1)
    _, out, err = run(capsys, "--json")
    assert json.loads(out)["o/r"]["rejected"] == ["1"] and "log not read: HTTP 410" in err


def test_a_repository_that_cannot_be_read_is_unknown_never_clean(hub, capsys) -> None:
    hub.down = qt.OA.Fail("HTTP 502")
    code, out, err = run(capsys)
    assert (code, out) == (2, "") and "o/r: queue not read: HTTP 502" in err


def test_the_repositories_come_from_the_values_file(hub, capsys, tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("COS_VALUES", raising=False)
    (tmp_path / "cos.yml").write_text("queue_duty: [o/r]\nhygiene:\n  repos: [x/y]\n")
    assert qt.main(["--home", str(tmp_path)]) == 0
    assert capsys.readouterr().out.startswith("o/r: ")
    (tmp_path / "cos.yml").write_text("queue_duty: []\n")
    assert qt.main(["--home", str(tmp_path)]) == 2


@pytest.mark.parametrize("old_gh", [False, True])
def test_a_job_log_is_read_with_the_escapes_flag_unless_gh_lacks_it(hub, monkeypatch, old_gh):
    hub.entry(1, "t::a")
    calls: list[tuple[str, ...]] = []

    def gh(*args: str) -> str:
        calls.append(args)
        if old_gh and "--allow-escape-sequences" in args:
            raise qt.OA.Fail("unknown flag: --allow-escape-sequences")
        return hub.gh(*args)

    monkeypatch.setattr(qt.OA, "gh", gh)
    assert qt.read("o/r", NOW)["1"]["tests"] == ["t::a"]
    assert ["--allow-escape-sequences" in c for c in calls] == ([True, False] if old_gh else [True])


def test_a_job_log_that_fails_otherwise_is_not_retried(hub, monkeypatch):
    hub.entry(1, "t::a")
    calls: list[tuple[str, ...]] = []

    def gh(*args: str) -> str:
        calls.append(args)
        raise qt.OA.Fail("HTTP 403")

    monkeypatch.setattr(qt.OA, "gh", gh)
    assert qt.read("o/r", NOW)["1"]["tests"] == []
    assert len(calls) == 1
