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
