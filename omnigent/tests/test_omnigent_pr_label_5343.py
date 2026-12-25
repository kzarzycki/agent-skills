"""omnigent_agent.py: a helper's `omni.pr` label is reliable (#5343): a verifier for a PR needs `--pr`, `send --pr` labels
a helper started before its PR, and a label of several PRs is kept and read whole."""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent
WRITES_HOME = True  # writes under HOME: gets a copy of the seed home per test (conftest.py)
BUDGET = "- Budget: 40 tool calls\n"


@pytest.fixture
def start(
    tmp_path: Path, role_file: Callable[[str], str], monkeypatch: pytest.MonkeyPatch
) -> Callable[..., tuple[int, base.FakeOmnigent]]:
    def run(
        *extra: str, title: str = "t", report: str = "r.md", brief: str = "review", cmd="start"
    ) -> tuple[int, base.FakeOmnigent]:
        og = base.FakeOmnigent()
        monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
        monkeypatch.setattr(omnigent_agent, "check_out_head", lambda *_: None)
        monkeypatch.chdir(tmp_path)
        (tmp_path / "b.md").write_text(f"{brief}\n{BUDGET}")
        argv = [cmd, "codex", title, "b.md", str(tmp_path / report), "--confirm-seconds", "0"]
        argv += ["--role", role_file("verifier.md"), "--harness", "claude", *extra]
        return omnigent_agent.main(argv), og

    return run


@pytest.mark.parametrize("cmd", ["start", "run"])
@pytest.mark.parametrize(
    "named",
    [
        {"title": "verify PR #12"},
        {"title": "verify pr 12"},
        {"report": "pr-12-v1.md"},
        {"brief": "Review PR #12 as the verifier, pass 1, following verifier.md."},
        {"brief": "Verify https://github.com/o/r/pull/12"},
        {"brief": "Please re-review PR o/r#12"},
    ],
)
def test_a_verifier_of_a_pr_without_pr_is_refused_before_a_session_exists(
    start: Callable, named: dict[str, str], cmd: str, capsys: pytest.CaptureFixture[str]
) -> None:
    code, og = start(cmd=cmd, **named)
    err = capsys.readouterr().err
    assert code == 1 and og.sessions == {}
    assert "--pr 12" in err and "owner/repo#12" in err and "omni.pr" in err


@pytest.mark.parametrize(
    "other",
    [
        {},
        {"title": "verify the spec of #12"},
        {"title": "expr 12", "report": "spec-12.md"},
        {"brief": "Review the local diff. Background: PR #12 did the first half."},
        {"brief": "Review the parser\nPR #12 is unrelated"},
    ],
)
def test_a_verifier_of_something_else_starts_without_pr(
    start: Callable, other: dict[str, str]
) -> None:
    code, og = start(**other)
    assert code == 0 and len(og.sessions) == 1


def test_the_same_verifier_with_pr_starts_and_records_it(start: Callable) -> None:
    code, og = start("--pr", "o/r#12", title="verify PR #12", brief="Review PR #12")
    assert code == 0 and og.prs[-1] == "o/r#12"


def test_a_worker_whose_title_names_a_pr_is_not_held_to_the_verifiers_rule(
    start: Callable, role_file: Callable[[str], str]
) -> None:
    code, og = start("--role", role_file("worker.md"), title="fix PR #12")
    assert code == 0 and len(og.sessions) == 1


def test_a_start_adds_its_pr_to_the_label_the_session_already_has(tmp_path: Path) -> None:
    class Labelled(base.Posting):
        def info(self, sid: str, *args: object, **kw: object) -> dict:
            return {**super().info(sid, *args, **kw), "labels": {"omni.pr": "o/r#3"}}

    og = Labelled()
    ref = omnigent_agent.pr_ref("o/r#7")
    role = "/x/engineering-loop/worker.md"
    sid, _ = omnigent_agent.start(
        og, "claude-cloud", "t", "do X", tmp_path / "r.md", role, 0, pr=ref
    )
    assert og.labels[sid] == {"omni.pr": "o/r#3,o/r#7"}


def test_with_refs_adds_each_once_after_those_held() -> None:
    assert omnigent_agent.with_refs("", ["o/r#1"]) == "o/r#1"
    assert omnigent_agent.with_refs("o/r#1, o/r#2", ["o/r#2", "a/b#1"]) == "o/r#1,o/r#2,a/b#1"


def sent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, labels: dict, fails: bool = False
) -> tuple[int, base.FakeOmnigent]:
    og = base.FakeOmnigent()
    og.sessions["s1"], og.labels["s1"] = [], dict(labels)
    row = {"id": "s1", "workspace": str(tmp_path), "host_id": og.host_id, "status": "idle"}
    og.info = lambda sid, *_, **__: {**row, "labels": dict(og.labels["s1"])}  # type: ignore[method-assign]
    if fails:

        def refuse(*_: object) -> None:
            raise omnigent_agent.Fail("HTTP 500")

        og.label = refuse  # type: ignore[method-assign]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "send", lambda *_, **__: ("delivered", None))
    monkeypatch.setattr(omnigent_agent, "still_open", lambda *_: "")
    monkeypatch.chdir(tmp_path)
    argv = ["send", "s1", "go on", str(tmp_path / "r.md"), "--pr", "o/r#7"]
    return omnigent_agent.main(argv), og


@pytest.mark.parametrize("role", ["worker", "verifier"])
@pytest.mark.parametrize(
    ("held", "after"), [("", "o/r#7"), ("o/r#3", "o/r#3,o/r#7"), ("o/r#7", "o/r#7")]
)
def test_send_pr_labels_a_helper_started_before_its_pr(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, role: str, held: str, after: str
) -> None:
    labels = {"omni.role": role, **({"omni.pr": held} if held else {})}
    code, og = sent(monkeypatch, tmp_path, labels)
    assert code == 0 and og.labels["s1"]["omni.pr"] == after


def test_send_pr_leaves_a_lead_and_a_failed_label_only_warns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, og = sent(monkeypatch, tmp_path, {"omni.role": "lead"})
    assert code == 0 and "omni.pr" not in og.labels["s1"]
    code, _ = sent(monkeypatch, tmp_path, {"omni.role": "worker"}, fails=True)
    assert code == 0 and "not labelled with o/r#7: HTTP 500" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("held", "newer", "gone"),
    [
        ("o/r#7", ["o/r#7"], True),
        ("o/r#7", ["o/r#6,o/r#7"], True),
        ("o/r#7,o/r#8", ["o/r#7"], False),  # its other PR has no one else
        ("o/r#7,o/r#8", ["o/r#8", "o/r#7"], True),
        ("o/r#7", ["o/r#8"], False),
    ],
)
def test_a_worker_of_several_prs_is_replaced_once_all_are_taken(
    held: str, newer: list[str], gone: bool
) -> None:
    def row(sid: str, pr: str, made: int) -> dict:
        labels = {"omni.role": "worker", "omni.pr": pr}
        return {"id": sid, "created_at": made, "labels": labels}

    og = base.FakeOmnigent()
    rows = [row("w", held, 1), *(row(f"n{i}", pr, 2) for i, pr in enumerate(newer))]
    og.call = lambda *_, **__: {"data": rows}  # type: ignore[method-assign]
    assert omnigent_agent.replaced(og, "w", rows[0]) is gone


@pytest.mark.parametrize(
    "other", [{"created_at": 1}, {"labels": {"omni.role": "proof", "omni.pr": "o/r#7"}}]
)
def test_an_older_worker_or_another_role_on_the_pr_replaces_nobody(other: dict) -> None:
    labels = {"omni.role": "worker", "omni.pr": "o/r#7"}
    mine = {"id": "w", "created_at": 2, "labels": labels}
    og = base.FakeOmnigent()
    rows = [mine, {"id": "n", "created_at": 3, "labels": labels, **other}]
    og.call = lambda *_, **__: {"data": rows}  # type: ignore[method-assign]
    assert omnigent_agent.replaced(og, "w", mine) is False


def test_a_cloud_session_is_told_to_link_the_pr_it_opens() -> None:
    assert "sys_session_link_pr" in omnigent_agent.CLOUD_NOTE


@pytest.mark.parametrize(
    ("label", "matches"),
    [
        ("7", True),
        ("#7", True),
        ("o/r#7", True),
        ("o/r#3, o/r#7", True),
        ("o/r#7,o/r#3", True),
        ("o/r#17,o/r#3", False),
    ],
)
def test_the_activity_telemetry_finds_a_pr_among_several(label: str, matches: bool) -> None:
    scripts = Path(omnigent_agent.__file__).parents[2] / "omnigent-telemetry" / "scripts"
    spec = importlib.util.spec_from_file_location("at_5343", scripts / "activity_telemetry.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.matches_pr({"title": "x", "labels": {"omni.pr": label}}, 7) is matches
