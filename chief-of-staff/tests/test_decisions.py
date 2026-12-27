from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts" / "decisions.py"
)


def _load_decisions_module():
    spec = importlib.util.spec_from_file_location("decisions_mod", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPT.parent))
    sys.modules["decisions_mod"] = mod
    spec.loader.exec_module(mod)
    return mod


def run(home: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), "--home", str(home), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin"},
    )


def log(home, n=1, *, now=None, **kw):
    a = {"what": f"decided {n}", "why": "reason", "undo": f"revert {n}", **kw}
    args: list[str] = []
    for k, v in a.items():
        if isinstance(v, list):
            for item in v:
                args.extend([f"--{k}", item])
        else:
            args.extend([f"--{k}", v])
    ts = now or f"2026-11-25T0{n}:00Z"
    return run(home, "--now", ts, "log", *args)


@pytest.fixture
def home(tmp_path):
    (tmp_path / "tmp" / "loop").mkdir(parents=True)
    (tmp_path / "tmp" / "loop" / "chief-of-staff.md").write_text(
        "# Board\n\n## Needs the owner\n- Approve spec 12\n  - detail\n- Pick a date\n\n## Closed\n- x\n"
    )
    return tmp_path


def test_log_appends_structured_monthly_jsonl_with_defaults(home):
    r = log(home)
    assert r.returncode == 0, r.stderr
    jsonl_path = home / "tmp" / "loop" / "decisions-2026-11.jsonl"
    assert jsonl_path.exists()
    assert not (home / "tmp" / "loop" / "decisions.md").exists()
    lines = jsonl_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec == {
        "ts": "2026-11-25T01:00Z",
        "actor": "cos",
        "scope": "global",
        "kind": "ops",
        "summary": "decided 1",
        "why": "reason",
        "undo": "revert 1",
        "refs": [],
    }


def test_log_supports_structured_flags_and_repeatable_refs(home):
    r = log(
        home,
        1,
        actor="pm",
        scope="alpha-repo",
        kind="delegated_go",
        ref=["https://example.test/pr/10", "alpha/repo#10"],
    )
    assert r.returncode == 0, r.stderr
    jsonl_path = home / "tmp" / "loop" / "decisions-2026-11.jsonl"
    rec = json.loads(jsonl_path.read_text(encoding="utf-8").strip())
    assert rec["actor"] == "pm"
    assert rec["scope"] == "alpha-repo"
    assert rec["kind"] == "delegated_go"
    assert rec["refs"] == ["https://example.test/pr/10", "alpha/repo#10"]


@pytest.mark.parametrize("missing", ["undo", "why", "what"])
def test_entry_without_undo_why_or_what_is_refused(home, missing):
    r = log(home, **{missing: "  "})
    assert r.returncode == 1 and f"--{missing}" in r.stderr
    assert not list((home / "tmp" / "loop").glob("decisions-*.jsonl"))
    assert not (home / "tmp" / "loop" / "decisions.md").exists()


@pytest.mark.parametrize(
    ("flag", "bad_val", "err_fragment"),
    [
        ("actor", "bot", "--actor"),
        ("by", "stranger", "--actor"),
        ("kind", "merge", "--kind"),
        ("scope", "../escape", "--scope"),
        ("scope", "bad/scope", "--scope"),
        ("what", "line1\nline2", "control characters"),
        ("why", "bad\x07bell", "control characters"),
        ("undo", "ansi\x1b[31m", "control characters"),
        ("ref", "https://example.test/\r\nfoo", "control characters"),
    ],
)
def test_validation_rejects_bad_actor_kind_scope_and_control_chars(
    home, flag, bad_val, err_fragment
):
    r = log(home, 1, **{flag: bad_val})
    assert r.returncode == 1
    assert err_fragment in r.stderr
    assert not list((home / "tmp" / "loop").glob("decisions-*.jsonl"))


def test_python_api_rejects_nul_byte_control_char(home):
    mod = _load_decisions_module()
    with pytest.raises(mod.LogError, match="control characters"):
        mod.append(home / "tmp" / "loop" / "decisions.md", "w", "bad\x00null", "u")


def test_conflicting_actor_and_by_is_refused(home):
    r = log(home, 1, actor="pm", by="lead")
    assert r.returncode == 1
    assert "conflicting" in r.stderr


def test_monthly_rotation_and_multi_month_digest(home):
    assert log(home, 1, now="2026-11-30T23:30Z", kind="policy", scope="global").returncode == 0
    assert log(home, 2, now="2026-12-01T01:15Z", kind="ops", scope="beta").returncode == 0
    assert log(home, 3, now="2027-01-02T04:00Z", kind="exception", scope="alpha").returncode == 0

    assert (home / "tmp" / "loop" / "decisions-2026-11.jsonl").is_file()
    assert (home / "tmp" / "loop" / "decisions-2026-12.jsonl").is_file()
    assert (home / "tmp" / "loop" / "decisions-2027-01.jsonl").is_file()

    out = run(home, "digest").stdout
    assert "decided 1" in out and "decided 2" in out and "decided 3" in out
    # Canonical kind order: Policy -> Exceptions -> Ops
    assert out.index("### Policy") < out.index("### Exceptions") < out.index("### Ops")
    assert "#### global" in out and "#### alpha" in out and "#### beta" in out


def test_newline_safe_append_recovers_missing_trailing_newline(home):
    jsonl_path = home / "tmp" / "loop" / "decisions-2026-11.jsonl"
    first = json.dumps(
        {
            "ts": "2026-11-25T00:30Z",
            "actor": "cos",
            "scope": "global",
            "kind": "ops",
            "summary": "preexisting without newline",
            "why": "y",
            "undo": "u",
            "refs": [],
        }
    )
    jsonl_path.write_text(first, encoding="utf-8")  # intentionally no trailing newline
    assert log(home, 1).returncode == 0
    lines = jsonl_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["summary"] == "preexisting without newline"
    assert json.loads(lines[1])["summary"] == "decided 1"


def test_digest_lists_entries_with_undo_and_the_boards_asks(home):
    log(home, 1, by="cos", ref="https://example.test/1")
    log(home, 2)
    out = run(home, "digest").stdout
    assert "- Approve spec 12" in out and "- Pick a date" in out and "detail" not in out
    assert "decided 1" in out and "Undo: revert 1" in out and "Undo: revert 2" in out
    assert "https://example.test/1" in out
    assert "Not sent" in out


def test_digest_groups_by_kind_and_scope_markdown_and_html(home):
    assert (
        log(
            home,
            1,
            kind="ops",
            scope="zeta",
            actor="lead",
            ref=["https://example.test/ops/1", "https://example.test/ops/2"],
        ).returncode
        == 0
    )
    assert (
        log(
            home,
            2,
            kind="policy",
            scope="global",
            actor="owner",
            what="Policy <script>x</script>",
        ).returncode
        == 0
    )
    assert log(home, 3, kind="delegated_go", scope="alpha", actor="pm").returncode == 0
    assert log(home, 4, kind="policy", scope="alpha", actor="cos").returncode == 0

    md = run(home, "digest").stdout
    assert md.index("### Policy") < md.index("### Delegated Go") < md.index("### Ops")
    # Within Policy, global comes before alpha
    policy_slice = md[md.index("### Policy") : md.index("### Delegated Go")]
    assert policy_slice.index("#### global") < policy_slice.index("#### alpha")
    assert "Refs: https://example.test/ops/1, https://example.test/ops/2" in md

    html_res = run(home, "digest", "--html")
    assert html_res.returncode == 0, html_res.stderr
    html_out = html_res.stdout
    assert 'data-kind="policy"' in html_out
    assert 'data-kind="delegated_go"' in html_out
    assert 'data-kind="ops"' in html_out
    assert 'data-scope="global"' in html_out
    assert 'data-scope="alpha"' in html_out
    assert 'data-scope="zeta"' in html_out
    assert html_out.index('data-kind="policy"') < html_out.index('data-kind="delegated_go"')
    assert html_out.index('data-kind="delegated_go"') < html_out.index('data-kind="ops"')
    assert "<script>x</script>" not in html_out
    assert "&lt;script&gt;x&lt;/script&gt;" in html_out
    assert "https://example.test/ops/1" in html_out
    assert "https://example.test/ops/2" in html_out


def test_digest_flags_a_hand_edited_entry_with_no_undo(home):
    (home / "tmp" / "loop" / "decisions.md").write_text("## 2026-11-25T01:00Z bare\n- Why: x\n")
    assert "NO UNDO LINE" in run(home, "digest").stdout


def test_legacy_markdown_read_only_fallback_and_cutover_dedup(home):
    legacy = home / "tmp" / "loop" / "decisions.md"
    legacy_text = (
        "# Decision log\n\n"
        "## 2026-10-15T01:00Z legacy pre-cutover\n"
        "- Why: old reason\n"
        "- Undo: old undo\n"
        "- By: cos\n\n"
        "## 2026-11-25T01:00Z duplicate date legacy\n"
        "- Why: covered by jsonl\n"
        "- Undo: u\n"
    )
    legacy.write_text(legacy_text, encoding="utf-8")

    # Write a JSONL entry on 2026-11-25; legacy 2026-10-15 stays visible, 2026-11-25 is covered by JSONL.
    assert log(home, 1, now="2026-11-25T02:00Z", kind="policy").returncode == 0
    out = run(home, "digest").stdout
    assert "legacy pre-cutover" in out
    assert "decided 1" in out
    assert "duplicate date legacy" not in out

    # Marking sent writes to JSONL and never modifies legacy decisions.md
    assert run(home, "--now", "2026-11-26T07:00Z", "sent", "--via", "chat").returncode == 0
    assert legacy.read_text(encoding="utf-8") == legacy_text

    # After sent, neither pre-cutover nor decided 1 appears in new digest, both appear with --all
    after_sent = run(home, "digest").stdout
    assert "legacy pre-cutover" not in after_sent
    assert "decided 1" not in after_sent
    all_out = run(home, "digest", "--all").stdout
    assert "legacy pre-cutover" in all_out
    assert "decided 1" in all_out


def test_digest_names_the_cos_session_from_cos_session_only(home):
    (home / "cos.yml").write_text("cos_session: sess-1\n")
    assert "Reply in session sess-1." in run(home, "digest").stdout
    (home / "cos.yml").write_text("cos_session: sess-1\ndecisions:\n  cos_line: x\n")
    bad = run(home, "digest")
    assert bad.returncode != 0 and "decisions.cos_line: unknown key" in bad.stderr


def test_decisions_file_comes_from_the_values(home):
    (home / "cos.yml").write_text("decisions:\n  file: other.md\n")
    assert log(home).returncode == 0
    assert (home / "tmp" / "loop" / "other-2026-11.jsonl").exists()


def test_sent_marks_the_log_and_the_next_digest_skips_what_went_out(home):
    log(home, 1)
    assert run(home, "--now", "2026-11-25T07:00Z", "sent", "--via", "chat").returncode == 0
    log(home, 2, now="2026-12-01T02:00Z")
    out = run(home, "digest").stdout
    assert "decided 2" in out and "decided 1" not in out and "Since the digest sent" in out
    assert "decided 1" in run(home, "digest", "--all").stdout


def test_sent_needs_a_log_and_a_way_it_was_sent(home):
    assert run(home, "sent", "--via", "chat").returncode == 1
    log(home)
    assert run(home, "sent", "--via", " ").returncode == 1


def test_digest_changes_nothing_and_the_script_cannot_send():
    tree = ast.parse(SCRIPT.read_text())
    imported = {
        a.name.split(".")[0]
        for n in ast.walk(tree)
        if isinstance(n, ast.Import | ast.ImportFrom)
        for a in (n.names if isinstance(n, ast.Import) else [ast.alias(n.module or "")])
    }
    assert not imported & {"socket", "smtplib", "subprocess", "urllib", "http", "requests"}


def test_digest_writes_nothing(home):
    log(home)
    p = home / "tmp" / "loop" / "decisions-2026-11.jsonl"
    before = p.read_text(encoding="utf-8")
    run(home, "digest")
    assert p.read_text(encoding="utf-8") == before


def test_malformed_jsonl_line_fails_closed(home):
    (home / "tmp" / "loop" / "decisions-2026-11.jsonl").write_text("{not-json\n", encoding="utf-8")
    r = run(home, "digest")
    assert r.returncode == 1
    assert "malformed JSONL record" in r.stderr


def make_diff(n: int) -> str:
    body = [f"+line {i}" for i in range(n - 3)]
    return "\n".join(["--- a/s.md", "+++ b/s.md", "@@ -0,0 +1 @@", *body]) + "\n"


def test_diff_is_stored_digested_cut_at_80_lines_and_round_trips(home):
    def add(n, what, diff):
        args = ["--now", f"2026-11-25T0{n}:00Z", "log", "--what", what, "--why", "y", "--undo", "u"]
        return run(home, *args, "--diff", "-", stdin=diff)

    log_file = home / "tmp" / "loop" / "decisions.md"
    jsonl_file = home / "tmp" / "loop" / "decisions-2026-11.jsonl"
    small, big = make_diff(5), make_diff(200)
    assert add(1, "small", small).returncode == 0
    assert add(2, "big", big).returncode == 0
    records = [json.loads(ln) for ln in jsonl_file.read_text(encoding="utf-8").splitlines()]
    assert records[0]["diff"] == "```diff\n" + small + "```"

    out = run(home, "digest").stdout
    assert "  ```diff\n  --- a/s.md" in out and "  +line 1" in out

    shown = records[1]["diff"].split("```diff\n", 1)[1].rsplit("\n```", 1)[0].splitlines()
    assert shown[:80] == big.splitlines()[:80] and len(shown) == 81
    assert shown[80].startswith("… 120 more lines (full diff: ")
    kept = log_file.parent / shown[80].split("full diff: ")[1].rstrip(")")
    assert kept.read_text() == big

    mod = _load_decisions_module()
    entries, _, _ = mod.read(log_file)
    assert [e.what for e in entries] == ["small", "big"]
    assert entries[0].diff == "```diff\n" + small + "```"
    assert entries[1].diff == "```diff\n" + "\n".join(shown) + "\n```"


def test_diff_fence_outgrows_indented_backticks_and_an_empty_diff_is_refused(home):
    md = "--- a/s.md\n+++ b/s.md\n@@ -1 +1 @@\n ```\n-old\n+new\n"
    args = ("--now", "2026-11-25T01:00Z", "log", "--what", "w", "--why", "y", "--undo", "u")
    assert run(home, *args, "--diff", "-", stdin=md).returncode == 0
    rec = json.loads((home / "tmp" / "loop" / "decisions-2026-11.jsonl").read_text().strip())
    assert rec["diff"] == "````diff\n" + md + "````"
    assert run(home, *args, "--diff", "").returncode == 1


def test_append_jsonl_record_loops_on_short_os_write(home, monkeypatch):
    """F3: _append_jsonl_record loops os.write until the full record is written."""
    import os

    mod = _load_decisions_module()
    real_write = os.write
    calls = 0

    def short_write(fd: int, data) -> int:
        nonlocal calls
        calls += 1
        chunk = bytes(data)[:7]
        return real_write(fd, chunk)

    monkeypatch.setattr(os, "write", short_write)
    log_file = home / "tmp" / "loop" / "decisions.md"
    mod.append(
        log_file,
        what="short-write test entry",
        why="verify loop handles partial os.write calls",
        undo="delete record",
        now="2026-11-25T10:00:00Z",
    )
    assert calls > 1
    jsonl_file = home / "tmp" / "loop" / "decisions-2026-11.jsonl"
    rec = json.loads(jsonl_file.read_text(encoding="utf-8").strip())
    assert rec["summary"] == "short-write test entry"
    assert rec["why"] == "verify loop handles partial os.write calls"
