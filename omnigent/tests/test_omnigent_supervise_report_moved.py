"""#3980: a followed lead whose ending names another existing report has its registry line follow it (report and
`.brief`, a missing brief copied), with one fyi to its coordinator; any other ending changes nothing. Session ids
are fake."""

from pathlib import Path

import pytest
from test_omnigent_agent import ending, no_model, no_sleep, told  # noqa: F401
from test_omnigent_queue_rejects import Fleet, acts, omnigent_agent, run
from test_omnigent_supervise_3195 import RepoGitHub, _issue

LEAD, OTHER = "a" * 32, "b" * 32


def fleet(tmp_path: Path, says: str) -> tuple[Path, Fleet, str]:
    """``LEAD`` followed with its report and brief under ``old/``, ``OTHER`` a second line with more fields; ``LEAD``'s
    last turn ends with ``says``. Returns the registry, the fleet and the registry's text before any poll."""
    (tmp_path / "old").mkdir(exist_ok=True)
    (tmp_path / "new").mkdir(exist_ok=True)
    old = tmp_path / "old" / "lead.md"
    old.write_text("old report\n")
    Path(f"{old}.brief").write_text("the brief\n")
    registry = tmp_path / "registry"
    text = (
        "# leads\n"
        f"{LEAD}={old}\t{old}.brief\tfollow\n"
        f"{OTHER}={tmp_path / 'other.md'}\t{tmp_path / 'other.md'}.brief\tfollow\tafter={LEAD}\n"
    )
    registry.write_text(text)
    quiet = [told("brief", 9000), ending(says, 8000)]
    og = Fleet(
        **{
            LEAD: quiet,
            OTHER: [told("brief", 9000), ending("STILL WORKING: waiting on CI\nWaits: CI", 8000)],
        }
    )
    return registry, og, text


def moved(og: Fleet) -> list[str]:
    return acts(og, "report moved")


def test_an_ending_naming_another_report_moves_the_line_and_copies_the_brief(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = tmp_path / "new" / "lead.md"
    new.parent.mkdir()
    new.write_text("new report\n")
    registry, og, before = fleet(
        tmp_path, f"STILL WORKING: waiting on CI.\n\nReport: {new}\nWaits: CI"
    )
    RepoGitHub(monkeypatch)
    run(og, registry, monkeypatch, 3)
    old = tmp_path / "old" / "lead.md"
    lines = before.splitlines()
    lines[1] = f"{LEAD}={new}\t{new}.brief\tfollow"
    assert registry.read_text() == "\n".join(lines) + "\n"  # every other byte kept
    assert Path(f"{new}.brief").read_text() == "the brief\n"
    assert [str(new) in t and str(old) in t for t in moved(og)] == [
        True
    ]  # one fyi over three polls


def test_a_brief_already_at_the_new_report_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = tmp_path / "new" / "lead.md"
    new.parent.mkdir()
    new.write_text("new report\n")
    Path(f"{new}.brief").write_text("its own brief\n")
    registry, og, _ = fleet(tmp_path, f"DONE: landed. Report: `{new}`.")
    RepoGitHub(monkeypatch)
    run(og, registry, monkeypatch, 2)
    assert f"{LEAD}={new}\t{new}.brief\tfollow" in registry.read_text().splitlines()
    assert Path(f"{new}.brief").read_text() == "its own brief\n"
    assert len(moved(og)) == 1


@pytest.mark.parametrize(
    "names",
    ["old/lead.md", "new/missing.md", None],
    ids=["the registry's own report", "a path this host lacks", "no report"],
)
def test_an_ending_naming_no_other_existing_report_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, names: str | None
) -> None:
    says = "STILL WORKING: waiting on CI\nWaits: CI" + (
        f"\nReport: {tmp_path / names}" if names else ""
    )
    registry, og, before = fleet(tmp_path, says)
    RepoGitHub(monkeypatch)
    run(og, registry, monkeypatch, 2)
    assert registry.read_text() == before
    assert not (tmp_path / "new" / "missing.md.brief").exists()
    assert moved(og) == []


def test_a_later_move_moves_the_line_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    new, newer = tmp_path / "new" / "lead.md", tmp_path / "new" / "later.md"
    new.parent.mkdir()
    new.write_text("new report\n")
    newer.write_text("newer report\n")
    registry, og, _ = fleet(tmp_path, f"STILL WORKING: waiting on CI\nReport: {new}\nWaits: CI")
    RepoGitHub(monkeypatch)
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0)  # each move's fyi posts at its own poll

    def between(poll: int) -> None:
        if poll == 1:
            og.histories[LEAD].append(
                ending(f"STILL WORKING: waiting on CI\nReport: {newer}\nWaits: CI", 10)
            )

    run(og, registry, monkeypatch, 3, between)
    assert f"{LEAD}={newer}\t{newer}.brief\tfollow" in registry.read_text().splitlines()
    assert Path(f"{newer}.brief").read_text() == "the brief\n"
    assert [str(newer) in t for t in moved(og)] == [False, True]


@pytest.mark.parametrize(
    "says",
    [
        "STILL WORKING: waiting on CI\nThe other lead said:\n> DONE. Report: {peer}\nWaits: CI",
        "STILL WORKING: waiting on CI\n```\nReport: {peer}\n```\nWaits: CI",
        "STILL WORKING: waiting on CI\n~~~text\nReport: {peer}\n~~~\nWaits: CI",
        "STILL WORKING: waiting on CI\n````\n```\nReport: {peer}\n```\n````\nWaits: CI",
        "STILL WORKING: waiting on CI\nThe other lead keeps its queue in Report: {peer} now.\nWaits: CI",
    ],
    ids=[
        "a quoted peer's ending",
        "a fenced example",
        "a tilde fence",
        "a longer fence around a shorter one",
        "a path mid-prose",
    ],
)
def test_a_report_outside_the_leads_own_ending_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, says: str
) -> None:
    peer = tmp_path / "new" / "peer.md"
    registry, og, before = fleet(tmp_path, says.format(peer=peer))
    peer.write_text("the peer's report\n")
    RepoGitHub(monkeypatch)
    run(og, registry, monkeypatch, 2)
    assert registry.read_text() == before
    assert not Path(f"{peer}.brief").exists()
    assert moved(og) == []


def test_a_move_back_to_an_earlier_report_is_told_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old, new = tmp_path / "old" / "lead.md", tmp_path / "new" / "lead.md"
    registry, og, _ = fleet(tmp_path, f"STILL WORKING: waiting on CI\nReport: {new}\nWaits: CI")
    new.write_text("new report\n")
    RepoGitHub(monkeypatch)
    monkeypatch.setattr(omnigent_agent, "POST_SECONDS", 0)

    def between(poll: int) -> None:
        back = {1: old, 2: new}.get(poll)
        if back:
            og.histories[LEAD].append(
                ending(f"STILL WORKING: waiting on CI\nReport: {back}\nWaits: CI", 10 - poll)
            )

    run(og, registry, monkeypatch, 4, between)
    assert f"{LEAD}={new}\t{new}.brief\tfollow" in registry.read_text().splitlines()
    assert len(moved(og)) == 3  # old to new, back to old, to new again


def test_a_malformed_line_or_comment_is_kept_and_the_move_still_lands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    new = tmp_path / "new" / "lead.md"
    registry, og, before = fleet(
        tmp_path, f"STILL WORKING: waiting on CI\nReport: {new}\nWaits: CI"
    )
    new.write_text("new report\n")
    registry.write_text(f"# note=\njunk=\n{before}")
    RepoGitHub(monkeypatch)
    run(og, registry, monkeypatch, 2)
    lines = registry.read_text().splitlines()
    assert lines[:3] == ["# note=", "junk=", "# leads"]
    assert lines[3] == f"{LEAD}={new}\t{new}.brief\tfollow"
    assert len(moved(og)) == 1


def test_the_repo_watches_read_the_moved_report_on_the_same_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new report queues o/r#201, which has approved:spec: the build watch counts it as the lead's from the move's
    own poll, so it never asks for a build the lead already queued."""
    new = tmp_path / "new" / "lead.md"
    registry, og, _ = fleet(tmp_path, f"STILL WORKING: waiting on CI\nReport: {new}\nWaits: CI")
    new.write_text("## Queue\n- o/r#201: next\n")
    gh = RepoGitHub(monkeypatch)
    gh.issues = [_issue(201, "Spec", labels=("approved:spec",))]
    run(og, registry, monkeypatch, 1)
    assert len(moved(og)) == 1
    assert acts(og, "approved:spec") == []


def test_of_two_reports_on_the_ending_line_the_last_is_the_leads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    peer, new = tmp_path / "new" / "peer.md", tmp_path / "new" / "lead.md"
    registry, og, _ = fleet(
        tmp_path, f"STILL WORKING: waiting on the peer's Report: {peer}. Report: {new}\nWaits: CI"
    )
    peer.write_text("the peer's report\n")
    new.write_text("new report\n")
    RepoGitHub(monkeypatch)
    run(og, registry, monkeypatch, 2)
    assert f"{LEAD}={new}\t{new}.brief\tfollow" in registry.read_text().splitlines()
