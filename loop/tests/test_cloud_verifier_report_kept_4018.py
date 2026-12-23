"""A pass never overwrites an earlier pass's report left at the brief's path (#4018)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from test_cloud_verifier import cv


def brief(path: str) -> str:
    return f"# brief\n- Report: {path}\n"


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tmp/loop").mkdir(parents=True)
    return tmp_path


def test_an_unposted_earlier_report_moves_aside_and_each_keeps_its_own_name(repo: Path) -> None:
    report = repo / "tmp/loop/pr7-v1.md"
    assert cv.report_path(brief("tmp/loop/pr7-v1.md")) == Path(
        "tmp/loop/pr7-v1.md"
    )  # none there: as before
    report.write_text("pass 1\nSATISFIED: no\n")
    assert cv.report_path(brief("tmp/loop/pr7-v1.md")) == Path("tmp/loop/pr7-v1.md")
    assert not report.exists()
    assert (repo / "tmp/loop/pr7-v1.earlier1.md").read_text() == "pass 1\nSATISFIED: no\n"
    report.write_text("pass 2\n")
    cv.report_path(brief("tmp/loop/pr7-v1.md"))
    assert (repo / "tmp/loop/pr7-v1.earlier1.md").read_text() == "pass 1\nSATISFIED: no\n"
    assert (repo / "tmp/loop/pr7-v1.earlier2.md").read_text() == "pass 2\n"


def test_a_tracked_report_is_the_heads_and_stays_where_it_is(repo: Path) -> None:
    report = repo / "tmp/loop/pr7-v1.md"
    report.write_text("committed\n")
    subprocess.run(["git", "add", "tmp/loop/pr7-v1.md"], check=True)
    cv.report_path(brief("tmp/loop/pr7-v1.md"))
    assert report.read_text() == "committed\n"
    assert not (repo / "tmp/loop/pr7-v1.earlier1.md").exists()


def test_a_brief_with_no_report_line_names_none(repo: Path) -> None:
    assert cv.report_path("# brief\n") is None


def test_an_earlier_question_moves_with_its_report_under_one_number(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    loop = repo / "tmp/loop"
    (loop / "pr7-v1.md.question").write_text("which gate?\n")
    cv.report_path(brief("tmp/loop/pr7-v1.md"))
    assert (loop / "pr7-v1.earlier1.md.question").read_text() == "which gate?\n"
    assert "tmp/loop/pr7-v1.md.question was an earlier pass's" in capsys.readouterr().err
    (loop / "pr7-v1.md").write_text("report\n")
    (loop / "pr7-v1.md.question").write_text("again?\n")
    cv.report_path(brief("tmp/loop/pr7-v1.md"))
    err = capsys.readouterr().err
    assert (loop / "pr7-v1.earlier2.md").read_text() == "report\n"
    assert (loop / "pr7-v1.earlier2.md.question").read_text() == "again?\n"
    assert (
        "tmp/loop/pr7-v1.md was an earlier pass's, not yet posted: kept at tmp/loop/pr7-v1.earlier2.md"
        in err
    )
    assert sorted(p.name for p in loop.iterdir()) == [
        "pr7-v1.earlier1.md.question",
        "pr7-v1.earlier2.md",
        "pr7-v1.earlier2.md.question",
    ]


def test_a_kept_report_at_the_top_of_the_checkout_is_the_passs_own_not_a_change(repo: Path) -> None:
    (repo / "root.md").write_text("pass 1\n")
    cv.report_path(brief("root.md"))
    (repo / "root.earlier7.md.question").write_text("?\n")
    assert cv.changes(Path("root.md")) == []
    (repo / "root.earlierx.md").write_text("not kept\n")
    (repo / "rootxmd").write_text("not the report\n")
    assert sorted(p for _, p in cv.changes(Path("root.md"))) == ["root.earlierx.md", "rootxmd"]


def test_a_thread_checkout_sets_its_earlier_report_and_question_aside(tmp_path: Path) -> None:
    stale = tmp_path / "out.md"
    command = cv.set_aside(cv.shlex.quote(str(stale)))
    assert subprocess.run(["bash", "-c", command], check=False).returncode == 0  # nothing there
    stale.write_text("report\n")
    Path(f"{stale}.question").write_text("ask\n")
    assert subprocess.run(["bash", "-c", command], check=False).returncode == 0
    left = {p.name.split("-")[0]: p.read_text() for p in tmp_path.iterdir()}
    assert left == {"out.md.earlier": "report\n", "out.md.question.earlier": "ask\n"}


@pytest.mark.parametrize("asks", [False, True], ids=["report", "question"])
def test_a_thread_pass_writes_beside_a_committed_report_and_leaves_the_tree_clean(
    repo: Path, monkeypatch: pytest.MonkeyPatch, asks: bool
) -> None:
    committed = repo / ("tmp/loop/pr7-v1.md.question" if asks else "tmp/loop/pr7-v1.md")
    committed.write_text("committed\n")
    subprocess.run(["git", "add", "-f", "tmp/loop"], check=True)
    subprocess.run(
        ["git", "-c", "user.email=w@example.com", "-c", "user.name=w", "commit", "-qm", "r"],
        check=True,
    )
    vm = {"cat": "Which gate?\n" if asks else "# R\nSATISFIED: yes\n"}

    def exec_(rpc: object, thread: str, env: str, command: str) -> tuple[int, str]:
        if not command.startswith("cat "):
            return 0, "/vm/pr7\n"
        return (0, vm["cat"]) if asks == command.rstrip("'").endswith(".question") else (1, "")

    real = cv.run
    for name, fake in {
        "EVENTS": None,
        "host_token": lambda: "t",
        "quota": lambda token: "ok",
        "Rpc": lambda token: object(),
        "thread_start": lambda rpc, model, effort: ("th", "env"),
        "thread_exec": exec_,
        "thread_turn": lambda *a: "final message",
        "run": lambda *cmd, **kw: (
            cv.subprocess.CompletedProcess(cmd, 0, "abc123 o/r feat/pr\n", "")
            if cmd[:3] == ("gh", "pr", "view")
            else cv.subprocess.CompletedProcess(cmd, 0, "[]", "")
            if cmd[:3] == ("gh", "api", "--paginate")
            else real(*cmd, **kw)
        ),
    }.items():
        monkeypatch.setattr(cv, name, fake)
    (repo / "brief.md").write_text(
        "Review.\n- Budget: 40 tool calls\n- Report: tmp/loop/pr7-v1.md\n"
    )
    subprocess.run(["git", "add", "brief.md"], check=True)
    assert cv.thread_verify(7, repo / "brief.md", None, None, None, "env") == (3 if asks else 0)
    assert committed.read_text() == "committed\n"
    wrote = repo / ("tmp/loop/pr7-thread.md.question" if asks else "tmp/loop/pr7-thread.md")
    assert vm["cat"] in wrote.read_text()
    status = subprocess.run(
        ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
    ).stdout
    assert all(line.startswith(("??", "A ")) for line in status.splitlines())


@pytest.mark.parametrize(
    ("track_report", "track_question"),
    [(True, False), (False, True), (True, True)],
    ids=["tracked-report", "tracked-question", "both-tracked"],
)
def test_remote_set_aside_leaves_tracked_files_in_place_and_moves_untracked_ones(
    repo: Path, track_report: bool, track_question: bool
) -> None:
    report = repo / "tmp/loop/pr7-v1.md"
    question = repo / "tmp/loop/pr7-v1.md.question"
    report.write_text("report-body\n")
    question.write_text("question-body\n")
    tracked_files = [
        p for p, is_tracked in ((report, track_report), (question, track_question)) if is_tracked
    ]
    subprocess.run(
        ["git", "add", "-f", *[str(p.relative_to(repo)) for p in tracked_files]], check=True
    )
    subprocess.run(
        ["git", "-c", "user.email=w@example.com", "-c", "user.name=w", "commit", "-qm", "track"],
        check=True,
    )

    command = cv.set_aside(cv.shlex.quote(str(report)))
    done = subprocess.run(["bash", "-c", command], capture_output=True, text=True, check=False)
    assert done.returncode == 0
    reported = {
        line.removeprefix("tracked:")
        for line in done.stdout.splitlines()
        if line.startswith("tracked:")
    }
    assert reported == {str(p) for p in tracked_files}

    for path, is_tracked, body in (
        (report, track_report, "report-body\n"),
        (question, track_question, "question-body\n"),
    ):
        if is_tracked:
            assert path.read_text() == body
            assert not list(path.parent.glob(f"{path.name}.earlier-*"))
        else:
            assert not path.exists()
            moved = list(path.parent.glob(f"{path.name}.earlier-*"))
            assert len(moved) == 1 and moved[0].read_text() == body

    status = subprocess.run(
        ["git", "status", "--porcelain"], capture_output=True, text=True, check=True
    ).stdout
    assert all(line.startswith("??") for line in status.splitlines())


@pytest.mark.parametrize("asks", [False, True], ids=["tracked-report", "tracked-question"])
def test_thread_review_keeps_remote_tracked_file_clean_and_ignores_committed_contents(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asks: bool
) -> None:
    remote = tmp_path / "remote-vm"
    subprocess.run(["git", "init", "-q", str(remote)], check=True)
    (remote / "tmp/loop").mkdir(parents=True)
    tracked_path = remote / ("tmp/loop/pr7-v1.md.question" if asks else "tmp/loop/pr7-v1.md")
    tracked_path.write_text("old committed question\n" if asks else "committed\nSATISFIED: no\n")
    subprocess.run(["git", "-C", str(remote), "add", "-f", "tmp/loop"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(remote),
            "-c",
            "user.email=w@example.com",
            "-c",
            "user.name=w",
            "commit",
            "-qm",
            "committed",
        ],
        check=True,
    )
    if asks:
        (remote / "tmp/loop/linked.md").write_text("# Linked\nSATISFIED: yes\n")

    def exec_(rpc: object, thread: str, env: str, command: str) -> tuple[int, str]:
        if command.startswith(("for f in ", "cat ", f"cd {cv.shlex.quote(str(remote))}")):
            done = subprocess.run(
                ["bash", "-c", command], capture_output=True, text=True, check=False
            )
            return done.returncode, done.stdout + done.stderr
        return 0, f"{remote}\n"

    real = cv.run
    for name, fake in {
        "EVENTS": None,
        "host_token": lambda: "t",
        "quota": lambda token: "ok",
        "Rpc": lambda token: object(),
        "thread_start": lambda rpc, model, effort: ("th", "env"),
        "thread_exec": exec_,
        "thread_turn": lambda *a: (
            "Report at tmp/loop/linked.md" if asks else "# Fresh\nSATISFIED: yes\n"
        ),
        "run": lambda *cmd, **kw: (
            cv.subprocess.CompletedProcess(cmd, 0, "abc123 o/r feat/pr\n", "")
            if cmd[:3] == ("gh", "pr", "view")
            else cv.subprocess.CompletedProcess(cmd, 0, "[]", "")
            if cmd[:3] == ("gh", "api", "--paginate")
            else real(*cmd, **kw)
        ),
    }.items():
        monkeypatch.setattr(cv, name, fake)

    (repo / "brief.md").write_text(
        "Review.\n- Budget: 40 tool calls\n- Report: tmp/loop/pr7-v1.md\n"
    )
    assert cv.thread_verify(7, repo / "brief.md", None, None, None, "env") == 0
    assert tracked_path.exists()
    remote_status = subprocess.run(
        ["git", "-C", str(remote), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert all(line.startswith("??") for line in remote_status.splitlines())
    out = (repo / "tmp/loop/pr7-v1.md").read_text()
    assert "SATISFIED: yes" in out
    assert "SATISFIED: no" not in out
    assert not (repo / "tmp/loop/pr7-v1.md.question").exists()
