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
