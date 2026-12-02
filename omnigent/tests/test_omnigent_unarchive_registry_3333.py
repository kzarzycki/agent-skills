"""omnigent_agent.py: an archive keeps a registered lead's line, and an unarchive restores it (#3333).

The supervisor re-followed an unarchived lead with a guessed report path; the archive now keeps the line it
dropped beside the registry, and ``relay --unarchive`` and ``send --unarchive`` put it back."""

from pathlib import Path

import pytest
import test_omnigent_agent as base

omnigent_agent = base.omnigent_agent
REPORT = "wt/tmp/loop/pt-adopt.report.md"


def archived_lead(tmp_path: Path) -> tuple[base.FakeOmnigent, str, Path]:
    og = base.FakeOmnigent()
    sid = og.create("claude", "lead")
    registry = tmp_path / "leads.registry"
    registry.write_text(f"other=o.md\n{sid}={REPORT}\tbrief.md\tfollow\n")
    line, failed = omnigent_agent.finish_delivered(og, sid, registry=registry)
    assert not failed and sid in og.archived, line
    assert sid not in omnigent_agent.registered(registry)[0]  # the archive still drops it
    return og, sid, registry


def listed(registry: Path, sid: str) -> tuple:
    return omnigent_agent.registered(registry)[0][sid]


def test_relay_unarchive_restores_the_leads_registry_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og, sid, registry = archived_lead(tmp_path)
    assert (
        base.relay(og, sid, tmp_path, monkeypatch, "go", "--unarchive", "--registry", str(registry))
        == 0
    )
    assert sid not in og.archived
    report, briefs, _, followed, *_ = listed(registry, sid)
    assert (report, briefs, followed) == (Path(REPORT), [Path("brief.md")], True)
    assert "other" in omnigent_agent.registered(registry)[0]
    assert not omnigent_agent.take_archived(registry, sid)  # the kept line went back, not stayed


def test_relay_unarchive_of_an_unregistered_session_adds_no_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = base.FakeOmnigent()
    sid = og.create("claude", "lead")
    og.archive(sid)
    registry = tmp_path / "leads.registry"
    registry.write_text("other=o.md\n")
    assert (
        base.relay(og, sid, tmp_path, monkeypatch, "go", "--unarchive", "--registry", str(registry))
        == 0
    )
    assert list(omnigent_agent.registered(registry)[0]) == ["other"]


def test_send_unarchive_restores_the_line_and_keeps_its_report_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og, sid, registry = archived_lead(tmp_path)
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    base.fake_gh(monkeypatch, {"42": base.on_pr(7, "done")})
    monkeypatch.chdir(tmp_path)
    (tmp_path / "fix.md").write_text("fix it")
    # --pr: send arms nothing itself, so the line here is the restored one
    argv = ["send", sid, "fix.md", "tmp/loop/r.md", "--pr", "7", "--registry", str(registry)]
    assert omnigent_agent.main([*argv, "--confirm-seconds", "0", "--unarchive"]) == 0
    assert sid not in og.archived
    assert listed(registry, sid)[0] == Path(REPORT)


def test_a_session_the_registry_lists_again_keeps_its_new_line(tmp_path: Path) -> None:
    _, sid, registry = archived_lead(tmp_path)
    omnigent_agent.arm(registry, sid, Path("new.md"))
    assert not omnigent_agent.restore_archived(registry, sid)
    assert listed(registry, sid)[0] == Path("new.md")


def test_the_supervisors_adopt_uses_the_kept_report_path(tmp_path: Path) -> None:
    _, sid, registry = archived_lead(tmp_path)
    kept = omnigent_agent.take_archived(registry, sid)
    assert kept and omnigent_agent.entry(kept)[1] == Path(REPORT)
