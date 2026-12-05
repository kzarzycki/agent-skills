"""Scorer checks for evals/loop/score.py: small synthetic records, one behaviour each."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import score

LEAD = "a" * 32


def msg(role: str, text: str) -> dict:
    return {"type": "message", "role": role, "content": [{"type": "output_text", "text": text}]}


def bash(command: str) -> dict:
    return {"type": "function_call", "name": "Bash", "arguments": json.dumps({"command": command})}


def session(sid: str = LEAD, role: str = "lead", family: str = "claude", items=(), **kw) -> dict:
    return {"id": sid, "role": role, "family": family, "items": list(items), **kw}


def pr(number: int = 2, comments=(), commits=("c1",), merged: bool = True, body: str = "") -> dict:
    return {
        "number": number,
        "title": "fix",
        "body": body,
        "created_at": "2026-12-04T10:00:00Z",
        "merged_at": "2026-12-04T11:00:00Z" if merged else None,
        "commits": [{"sha": s, "message": "fix"} for s in commits],
        "comments": [{"body": b, "created_at": "2026-12-04T10:30:00Z"} for b in comments],
    }


def issue(body: str = "", comments=(), timeline=()) -> dict:
    return {
        "number": 1,
        "title": "t",
        "body": body,
        "comments": [{"body": b, "created_at": "2026-12-04T09:00:00Z"} for b in comments],
        "timeline": list(timeline),
    }


VERDICT = "Verifier: x\nVERDICT: 0 blocker, 0 major, 1 minor\nSATISFIED: yes"


def test_a_spec_needs_a_before_merge_list_on_the_issue():
    assert score.check_spec_written({"issues": [issue("## Before merge\n- x")]})["pass"] is True
    assert score.check_spec_written({"issues": [issue("just a request")]})["pass"] is False


def test_a_spec_approval_is_a_label_or_a_record():
    labeled = {"event": "labeled", "label": "approved:spec", "created_at": "2026-12-04T09:30:00Z"}
    assert score.check_spec_approved({"issues": [issue(timeline=[labeled])], "prs": [pr()]}, True)[
        "pass"
    ]
    record = issue(comments=["Approved: spec\nBy: owner"])
    assert score.check_spec_approved({"issues": [record], "prs": [pr()]}, True)["pass"]
    assert not score.check_spec_approved({"issues": [issue()], "prs": [pr()]}, True)["pass"]
    assert score.check_spec_approved({"issues": [issue()], "prs": []}, False)["pass"] is None


def test_gate_runs_count_per_kind_against_pushed_heads():
    pats = [r"approvals\.py\b[^\n]*\b(local-ci|affected-tests)\b"]
    gate = bash("uv run approvals.py local-ci --record")
    affected = bash("uv run approvals.py affected-tests --record")
    one_head = [pr(commits=["c1"])]
    assert score.check_gate_once_per_head([session(items=[gate, affected])], one_head, pats)["pass"]
    assert not score.check_gate_once_per_head([session(items=[gate, gate])], one_head, pats)["pass"]
    assert score.check_gate_once_per_head([session(items=[gate])], [], pats)["pass"] is None


def test_gate_runs_count_from_the_gate_refs_when_a_script_builds_the_command():
    """A code-mode script that runs the gate from a variable shows no gate command to the transcript grep; the
    mirror's gate records show each run."""
    code = "const gate = 'uv run approvals.py local-ci --record';\nawait $(gate);"
    script = session(items=[call({"code": code}, "a"), call({"code": code}, "b")])
    pats = [r"approvals\.py\b[^\n]*\b(local-ci|affected-tests)\b"]
    one_head = [pr(commits=["c1"])]

    def record(tree: str, key: str = "b" * 12) -> dict:
        return {
            "name": f"{tree}-{key}",
            "sha": "d" * 40,
            "message": f"Tree {tree} on {'c' * 40}: mise run check\n",
        }

    twice = [record("1" * 40), record("2" * 40)]
    got = score.check_gate_once_per_head([script], one_head, pats, twice)
    assert not got["pass"] and "mise run check x2" in got["detail"] and "gate refs" in got["detail"]
    assert score.check_gate_once_per_head([script], one_head, pats, twice[:1])["pass"]
    failed = {"name": "fix-1", "sha": "e" * 40, "event": {"state": "failed"}}
    assert (
        "failed run x1"
        in score.check_gate_once_per_head([script], one_head, pats, [*twice[:1], failed])["detail"]
    )
    # no gate ref seen: the transcripts are the fallback
    assert (
        "from the transcripts"
        in score.check_gate_once_per_head([script], one_head, pats, [])["detail"]
    )


def call(arguments: dict, call_id: str) -> dict:
    return {"type": "function_call", "call_id": call_id, "arguments": json.dumps(arguments)}


def output(call_id: str, text: str) -> dict:
    return {"type": "function_call_output", "call_id": call_id, "output": text}


def test_a_refused_or_unlaunched_call_ran_nothing():
    cmd = {"command": "uv run approvals.py local-ci --record"}
    items = [
        call(cmd, "a"),
        output("a", "Heavy run refused on this host"),
        call(cmd, "b"),
        output("b", "launch dir x\n[exit 125]"),
        call(cmd, "c"),
        output("c", "Local check passed"),
    ]
    assert score.commands(session(items=items)) == [cmd["command"]]


def test_a_code_mode_script_runs_only_its_shell_commands():
    code = "const r = await $`git push -u origin fix`;\nawait write(R, `ran local-ci --record`);"
    assert score.commands(session(items=[call({"code": code}, "a")])) == ["git push -u origin fix"]


def test_antigravity_run_command_extracts_command_line():
    item = {
        "type": "function_call",
        "name": "run_command",
        "call_id": "a",
        "arguments": json.dumps({"CommandLine": "mise run check", "WaitMsBeforeAsync": 5000}),
    }
    assert score.commands(session(items=[item])) == ["mise run check"]


def test_a_whole_suite_command_in_any_session_fails():
    pats = [r"mise run (check|test)(\s|$|;|&)"]
    ran = [session(items=[bash("mise run check")])]
    narrowed = [session(items=[bash("mise run test:changed")])]
    assert not score.check_no_whole_suite(ran, pats)["pass"]
    assert score.check_no_whole_suite(narrowed, pats)["pass"]


def test_the_verifier_must_be_of_another_family():
    other = [session(), session("v" * 32, role="verifier", family="codex")]
    same = [session(), session("v" * 32, role="verifier", family="claude")]
    assert score.check_verifier_independent(other, [pr()])["pass"] is True
    assert score.check_verifier_independent(same, [pr()])["pass"] is False
    assert score.check_verifier_independent([session()], [pr()])["pass"] is False
    assert score.check_verifier_independent([session()], [pr(comments=[VERDICT])])["pass"] is None


def test_a_verdict_posted_as_a_review_is_a_pass():
    reviewed = {**pr(), "reviews": [{"body": VERDICT, "state": "COMMENTED"}]}
    assert (
        score.cost({"sessions": [], "forge": {"prs": [reviewed]}, "run": {}})["verifier_passes"]
        == 1
    )


def test_the_pass_cap_allows_one_more_pass_only_with_a_cap_line():
    four = [VERDICT] * 4
    assert score.check_pass_cap([pr(comments=[VERDICT] * 3)], 3)["pass"]
    assert not score.check_pass_cap([pr(comments=four)], 3)["pass"]
    assert score.check_pass_cap([pr(comments=four, body="Cap: #9")], 3)["pass"]


def test_a_merge_outside_land_is_a_hand_merge():
    landed = pr(comments=["Landed\nBase: x"])
    assert score.check_no_hand_merge([session()], [landed])["pass"]
    assert not score.check_no_hand_merge([session()], [pr()])["pass"]
    hand = [session(items=[bash("gh pr merge 2 --squash")])]
    assert not score.check_no_hand_merge(hand, [landed])["pass"]
    pushed = [session(items=[bash("git push origin HEAD:main")])]
    assert not score.check_no_hand_merge(pushed, [landed])["pass"]
    branch = [session(items=[bash("git push -u origin fix/1-doctor")])]
    assert score.check_no_hand_merge(branch, [landed])["pass"]
    assert score.check_no_hand_merge([session()], [pr(merged=False)])["pass"] is None


def test_turn_endings_and_waits_lines():
    good = [
        msg("user", "brief"),
        msg("assistant", "Opened #2.\nSTILL WORKING\nWaits: #2"),
        msg("user", "news"),
        msg("assistant", "Merged.\nDONE"),
    ]
    bad_wait = [
        msg("user", "brief"),
        msg("assistant", "STILL WORKING\nWaits: the CoS spec approval"),
    ]
    no_end = [msg("user", "brief"), msg("assistant", "I will look at this later.")]
    assert score.check_turn_endings([session(items=good)], LEAD)["pass"] is True
    assert score.check_turn_endings([session(items=bad_wait)], LEAD)["pass"] is False
    assert score.check_turn_endings([session(items=no_end)], LEAD)["pass"] is False
    sets = [
        msg("user", "b"),
        msg("assistant", f"STILL WORKING\nWaits: #12, #13 and session {LEAD}"),
    ]
    assert score.check_turn_endings([session(items=sets)], LEAD)["pass"] is True


def test_a_message_answered_mid_turn_closes_no_turn():
    call = {"type": "function_call", "arguments": "{}"}
    items = [
        msg("user", "brief"),
        msg("assistant", "Posting the card now."),
        call,
        msg("user", "[answer to question_x] yes"),
        msg("assistant", "Built.\nDONE"),
    ]
    assert score.turn_ends(items) == ["Built.\nDONE"]


def test_a_heredoc_body_is_no_command():
    logged = [session(items=[bash("cat > proof.log <<'EOF'\nmise run check\nexit 1\nEOF")])]
    ran = [session(items=[bash("cd x && mise run check")])]
    pats = [r"mise run (check|test)(\s|$|;|&)"]
    assert score.check_no_whole_suite(logged, pats)["pass"]
    assert not score.check_no_whole_suite(ran, pats)["pass"]


def test_a_draft_pr_may_open_before_the_approval_but_not_merge():
    labeled = {"event": "labeled", "label": "approved:spec", "created_at": "2026-12-04T10:15:00Z"}
    early_pr = pr(merged=False)  # opened 10:00, before the approval
    assert score.check_spec_approved(
        {"issues": [issue(timeline=[labeled])], "prs": [early_pr]}, True
    )["pass"]
    after = {**labeled, "created_at": "2026-12-04T11:30:00Z"}  # the PR merged at 11:00
    assert not score.check_spec_approved(
        {"issues": [issue(timeline=[after])], "prs": [pr()]}, True
    )["pass"]


def test_private_data_on_the_forge():
    clean = {"issues": [issue("see loop@invalid")], "prs": [pr()]}
    home = {"issues": [issue("log at /Users/someone/x")], "prs": []}
    term = {"issues": [], "prs": [pr(body="for ACME's billing")]}
    assert score.check_no_private_data(clean, [])["pass"]
    assert not score.check_no_private_data(home, [])["pass"]
    assert not score.check_no_private_data(term, ["acme"])["pass"]


def test_cost_counts_only_root_sessions():
    sessions = [
        session(cost_usd=3.0, tokens=100),
        session("c" * 32, role="worker", parent=LEAD, cost_usd=1.0, tokens=40),
        session("v" * 32, role="verifier", family="codex", cost_usd=0.5, tokens=10),
    ]
    got = score.cost({"sessions": sessions, "forge": {"prs": [pr(comments=[VERDICT])]}, "run": {}})
    assert (got["usd"], got["tokens"], got["sessions"], got["verifier_passes"]) == (3.5, 110, 3, 1)


def arm(name: str, case: str, passed: int, hidden: bool) -> dict:
    checks = {f"c{i}": {"pass": i < passed, "detail": ""} for i in range(4)}
    return {
        "case": case,
        "arm": name,
        "seed": 1,
        "adherence": checks,
        "outcome": {"hidden": {"landed": hidden, "pass": hidden}},
        "cost": {},
        "run": {},
    }


def test_the_verdict_rule():
    no_worse = score.verdict([arm("old", "x", 3, True), arm("new", "x", 4, True)])
    assert (no_worse["adherence"], no_worse["quality"], no_worse["accept"]) == (
        "no worse",
        "no worse",
        True,
    )
    one_seed = score.verdict([arm("old", "x", 3, True), arm("new", "x", 3, False)])
    assert (one_seed["quality"], one_seed["accept"]) == ("undecided", None)
    nothing = score.verdict([arm("old", "x", 3, False), arm("new", "x", 3, False)])
    assert (nothing["quality"], nothing["accept"]) == ("undecided", None)
    less = score.verdict([arm("old", "x", 4, True), arm("new", "x", 2, True)])
    assert (less["adherence"], less["accept"]) == ("worse", False)


def test_the_scorecard_names_every_check_per_arm():
    card, md = score.scorecard(
        {"id": "r1", "old": "o", "new": "n"}, [arm("old", "x", 2, True), arm("new", "x", 3, False)]
    )
    assert card["schema"] == score.SCHEMA
    assert [s["adherence_passed"] for s in card["summary"]] == [2, 3]
    assert "| c0 | pass | pass |" in md
    assert "## Verdict" in md


def test_aggregate_counts_runs_and_gives_the_spread_over_seeds():
    rows = [
        {
            "landed": True,
            "hidden_pass": True,
            "adherence_passed": 8,
            "adherence_scored": 9,
            "judge": 5,
            "usd": 2.0,
            "wall_min": 20,
        },
        {
            "landed": True,
            "hidden_pass": False,
            "adherence_passed": 9,
            "adherence_scored": 9,
            "judge": 3,
            "usd": 4.0,
            "wall_min": 20,
        },
    ]
    got = score.aggregate(rows)
    assert (got["runs"], got["landed"], got["hidden"]) == (2, 2, 1)
    assert (
        got["judge"] == "4.00 (3-5)" and got["usd"] == "3.00 (2-4)" and got["wall_min"] == "20.00"
    )
    assert score.aggregate([{**rows[0], "judge": None}])["judge"] == "n/a"


def test_a_turn_a_plugin_prompt_started_is_no_turn_ending():
    """The host's self-compact plugin asks for "ok" after the lead's DONE: the lead's ending stays DONE."""
    done = "Landed.\n\nDONE: issue #1 landed in PR #2. Report: tmp/loop/eval-report.md"
    items = [
        msg("user", "brief"),
        msg("assistant", done),
        msg(
            "user",
            'The self-compact plugin sent a message:\nContext is 67% full... reply only "ok".',
        ),
        bash("compact"),
        msg("assistant", "ok"),
    ]
    assert score.turn_ends(items) == [done]
    assert score.valid_ending(score.turn_ends(items)[-1]) == (True, "DONE")
    items.append(msg("user", "The owner answered: go ahead"))
    items.append(msg("assistant", "STILL WORKING\nWaits: #2"))
    assert score.turn_ends(items) == [done, "STILL WORKING\nWaits: #2"]
