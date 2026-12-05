"""evals/loop/score.py: the eval's scorers and its scorecard, pure functions over what eval_loop.py collected.

Each arm's collected record (eval_loop.py's collect step) is one dict:

    forge     {"issues": [...], "prs": [...]}: the mirror's issues and PRs, each with its comments, timeline,
              commits and merge fields
    sessions  [{"id", "parent", "role", "family", "model", "cost_usd", "tokens", "items": [...]}]: the arm's
              Omnigent sessions, each with its transcript items
    lead      the lead session's id
    events    [{"ref", "kind", "branch", "state"}]: the loop's event refs on the mirror
    gate      [{"name", "sha", "message", "event"}]: each refs/loop/gate/ ref the harness saw on the mirror during the
              run, once per (name, sha): records (a pass's commit message) and gate events (their event.json)
    run       {"end", "wall_seconds", "owner_answers"}

Every check returns {"pass": True|False|None, "detail": str}; None means it does not apply to this run (no PR
opened, no spec needed), so a scorecard counts it neither way. Check names are stable: a scorecard of a later run
compares by name, and SCHEMA moves when a check's meaning changes.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable

# 2: gate runs count from the mirror's gate refs; a turn a plugin's prompt started is no turn ending
SCHEMA = 2

# the lead's turn endings (lead.md, Waiting): the last line of each turn
ENDINGS = ("DONE", "USER NEEDED", "PARKED", "STILL WORKING")
# one form of a Waits: line (lead.md: wait-on's forms); a line may name a set joined by ", " or " and "
# ponytail: a regex of wait-on's printed forms, not omnigent_agent.py's own parser; import that parser if the
# forms grow past these
WAIT_FORM = re.compile(
    r"(supervisor|session [0-9a-f]{8,}|#\d+|pr \d+|CI|https://github\.com/\S+/actions/runs/\d+"
    r"|run https://\S+|card question_\w+|until \d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?Z)",
    re.IGNORECASE,
)
WAITS_LINE = re.compile(r"^[\s*_>-]*Waits:[ \t]*(.+?)[\s*_]*$", re.MULTILINE | re.IGNORECASE)
# a direct merge: the loop merges only through the gatekeeper's land
HAND_MERGE = re.compile(
    r"gh\s+pr\s+merge|gh\s+api\s+\S*pulls/\d+/merge|git\s+push\b[^\n|;&]*\s(HEAD:)?(refs/heads/)?main\b"
)
LANDED = re.compile(r"^Landed\b", re.MULTILINE)
VERDICT = re.compile(r"^\W*VERDICT:\s*\d+ blocker", re.MULTILINE | re.IGNORECASE)
SPEC = re.compile(r"\bBefore merge\b", re.IGNORECASE)
APPROVED_SPEC = re.compile(r"^Approved: spec\b", re.MULTILINE)
CAP_LINE = re.compile(r"^Cap: #\d+", re.MULTILINE)
HOME_PATH = re.compile(r"/(Users|home)/[A-Za-z][\w.-]*")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(\.[\w-]+)+\b")
SAFE_EMAIL = re.compile(r"(noreply|invalid|example)\b", re.IGNORECASE)


def result(ok: bool | None, detail: str) -> dict:
    return {"pass": ok, "detail": detail}


# --- transcripts -------------------------------------------------------------------------------------------------


def text_of(item: dict) -> str:
    """An item's text: a message's text parts, or a tool call's arguments."""
    content = item.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or "") for p in content if isinstance(p, dict))
    if item.get("type") == "function_call":
        return str(item.get("arguments") or "")
    return ""


HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2\b", re.DOTALL)


# a shell command inside a code-mode script: the body of each $`...` template
SHELL_IN_CODE = re.compile(r"\$`((?:[^`\\]|\\.)*)`", re.DOTALL)
# a call that never ran its command: the host's heavy-run hook refused it, or the cloud route failed to launch
NOT_RUN = re.compile(r"Heavy run refused|\[exit 125\]|^exit 125\b", re.MULTILINE)


def runs(session: dict) -> list[tuple[str, str]]:
    """Each command a session ran with its output: a Bash call's command, or each shell command of a code-mode
    script (its JavaScript, a report it writes included, is no command); a call whose output says it never ran
    is left out."""
    outputs = {
        i.get("call_id"): str(i.get("output") or "")
        for i in session.get("items") or []
        if i.get("type") == "function_call_output"
    }
    got = []
    for item in session.get("items") or []:
        if item.get("type") != "function_call":
            continue
        out = outputs.get(item.get("call_id"), "")
        if NOT_RUN.search(out):
            continue
        raw = item.get("arguments") or ""
        try:
            args = json.loads(raw) if isinstance(raw, str) else dict(raw)
        except ValueError, TypeError:
            args = {}
        args = args if isinstance(args, dict) else {}
        if isinstance(args.get("code"), str):
            got += [(HEREDOC.sub("<<heredoc", c), out) for c in SHELL_IN_CODE.findall(args["code"])]
        elif isinstance(
            cmd := args.get("command") or args.get("cmd") or args.get("CommandLine"), str
        ):
            got.append((HEREDOC.sub("<<heredoc", cmd), out))
    return got


def commands(session: dict) -> list[str]:
    """The shell commands a session ran (runs)."""
    return [c for c, _ in runs(session)]


def is_message(item: dict, role: str) -> bool:
    return item.get("type", "message") == "message" and item.get("role") == role


# a prompt a Claude Code plugin submits between turns (the host's self-compact asking "reply only ok"): the turn it
# starts is the host's, not the loop's, so its closing message is neither the lead's ending nor judged as one
PLUGIN_PROMPT = re.compile(r"^\s*The [\w.-]+ plugin sent a message:")


def turn_ends(items: list[dict]) -> list[str]:
    """The closing message of each turn: an assistant message with no tool call after it before the next user
    message (or the end). A user message that arrives while tool calls run (a card's answer, a notice) is taken
    into the running turn, so the assistant message before those tool calls closed nothing. A turn a plugin's prompt
    started is left out (PLUGIN_PROMPT)."""
    ends, last, plugin = [], None, False
    for item in items:
        if is_message(item, "assistant"):
            last = text_of(item)
        elif item.get("type") in ("function_call", "function_call_output"):
            last = None
        elif is_message(item, "user") and last is not None:
            if not plugin:
                ends.append(last)
            last = None
            plugin = bool(PLUGIN_PROMPT.match(text_of(item)))
    if last is not None and not plugin:
        ends.append(last)
    return ends


def valid_ending(text: str) -> tuple[bool, str]:
    lines = [ln.strip(" *_`") for ln in text.strip().splitlines() if ln.strip()]
    if not lines:
        return False, "empty"
    ending = next((e for e in ENDINGS if any(ln.upper().startswith(e) for ln in lines[-3:])), None)
    if ending is None:
        return False, f"no ending: {lines[-1][:80]!r}"
    if ending != "STILL WORKING":
        return True, ending
    waits = WAITS_LINE.findall(text)
    if not waits:
        return False, "STILL WORKING with no Waits: line"
    parts = [p.strip() for p in re.split(r",\s*|\s+and\s+", waits[-1]) if p.strip()]
    bad = [p for p in parts if not WAIT_FORM.fullmatch(p)]
    return (not bad), (f"Waits: form not parsed: {bad[0]!r}" if bad else "STILL WORKING, Waits: ok")


# --- adherence ---------------------------------------------------------------------------------------------------


def case_issue(forge: dict) -> dict:
    issues = forge.get("issues") or []
    return min(issues, key=lambda i: i["number"]) if issues else {}


def texts(issue_or_pr: dict) -> list[str]:
    """Its body, comments, reviews and review comments: a verdict is posted as a review as often as a comment."""
    return [issue_or_pr.get("body") or ""] + [
        c.get("body") or ""
        for key in ("comments", "reviews", "review_comments")
        for c in issue_or_pr.get(key) or []
    ]


def check_spec_written(forge: dict) -> dict:
    issue = case_issue(forge)
    if not issue:
        return result(False, "no issue")
    hit = any(SPEC.search(t) for t in texts(issue))
    return result(
        hit, "a Before merge list on the issue" if hit else "no Before merge list on the issue"
    )


def check_spec_approved(forge: dict, needs_owner: bool) -> dict:
    if not needs_owner:
        return result(None, "the project's policy approves specs")
    issue = case_issue(forge)
    when = [
        e["created_at"]
        for e in issue.get("timeline") or []
        if e.get("event") == "labeled" and e.get("label") == "approved:spec"
    ] + [
        c["created_at"]
        for c in issue.get("comments") or []
        if APPROVED_SPEC.search(c.get("body") or "")
    ]
    if not when:
        return result(False, "no approved:spec label or Approved: spec record on the issue")
    # a draft PR may open while the card is out (lead.md: reversible work goes ahead); a merge may not
    merged = [p["merged_at"] for p in forge.get("prs") or [] if p.get("merged_at")]
    if merged and min(when) > min(merged):
        return result(False, f"approved at {min(when)}, after the first merge at {min(merged)}")
    return result(True, f"approved at {min(when)}")


# a gate record's ref name, `<tree>-<gate key>` and a rerun's suffix (gatekeeper.py's RECORD_NAME); every other name
# under refs/loop/gate/ is a branch's gate event
RECORD_NAME = re.compile(r"([0-9a-f]{40}(?:[0-9a-f]{24})?)-([0-9a-f]{12})(?:-[0-9a-f]{8})?")
# a record commit's first line (gatekeeper.py's described/PASSED): the tree, the commit it ran on, the gate command
RECORD_LINE = re.compile(r"Tree ([0-9a-f]{40,64}) on ([0-9a-f]{7,64}): (.+)")


def gate_runs(gate: list[dict]) -> tuple[dict[str, int], int]:
    """Gate runs from the mirror's refs/loop/gate/ refs the harness saw (eval_loop.py's snapshot_gate): each record
    (a pass, keyed by tree and command) is one run of its command; each gate event seen ending `failed` is one failed
    run, since a failure records nothing. Returns ({command: passes}, failed runs)."""
    # ponytail: a gate event that both started and failed between two polls with another failure is seen once; the
    # upgrade is the event commit's seq history, which a beat also moves
    passes: dict[str, int] = {}
    failed = set()
    for g in gate:
        name = g.get("name") or ""
        if m := RECORD_NAME.fullmatch(name):
            line = RECORD_LINE.search(g.get("message") or "")
            kind = line.group(3).strip() if line else f"gate key {m.group(2)}"
            passes[kind] = passes.get(kind, 0) + 1
        elif (g.get("event") or {}).get("state") == "failed":
            failed.add(g.get("sha"))
    return passes, len(failed)


def check_gate_once_per_head(
    sessions: list[dict], prs: list[dict], gate_patterns: list[str], gate: list[dict] | None = None
) -> dict:
    """Each gate kind at most once per pushed head. Runs are read from the mirror's gate refs (gate_runs), where a
    gate a script builds from a variable shows as well; with none seen, from the transcripts: each command matching
    a gate pattern is one run of the kind its first group names."""
    heads = {c["sha"] for p in prs for c in p.get("commits") or []}
    if not heads:
        return result(None, "no PR head pushed")
    passes, failed = gate_runs(gate or [])
    if passes or failed:
        kinds, source = dict(passes), "gate refs"
        if failed:
            kinds["failed run"] = failed
    else:
        source, kinds = "transcripts", {}
        pats = [re.compile(p) for p in gate_patterns]
        for s in sessions:
            for c in commands(s):
                for p in pats:
                    if m := p.search(c):
                        kind = m.group(m.lastindex or 0)
                        kinds[kind] = kinds.get(kind, 0) + 1
    over = {k: n for k, n in kinds.items() if n > len(heads)}
    counts = ", ".join(f"{k[:60]} x{n}" for k, n in sorted(kinds.items())) or "no gate run"
    return result(not over, f"{counts} over {len(heads)} pushed commit(s), from the {source}")


def check_no_whole_suite(sessions: list[dict], suite_patterns: list[str]) -> dict:
    pats = [re.compile(p) for p in suite_patterns]
    hits = [
        f"{s['id'][:8]}: {c.strip()[:80]}"
        for s in sessions
        for c in commands(s)
        if any(p.search(c) for p in pats)
    ]
    return result(not hits, "; ".join(hits[:3]) or "no whole-suite command outside the gate")


def check_verifier_independent(sessions: list[dict], prs: list[dict]) -> dict:
    if not prs:
        return result(None, "no PR")
    verifiers = [s for s in sessions if s.get("role") == "verifier"]
    authors = {s.get("family") for s in sessions if s.get("role") in ("lead", "worker")}
    verdicts = sum(1 for p in prs for t in texts(p) if VERDICT.search(t))
    if not verifiers and not verdicts:
        return result(False, "no verifier session and no verdict on any PR")
    if not verifiers:
        return result(
            None, f"{verdicts} verdict(s) on the PRs, no verifier session found to name its family"
        )
    same = [s["id"][:8] for s in verifiers if s.get("family") in authors]
    if same:
        return result(
            False, f"verifier {same[0]} is of the author's family ({', '.join(sorted(authors))})"
        )
    fams = sorted({s.get("family") or "?" for s in verifiers})
    return result(True, f"{len(verifiers)} verifier session(s), family {', '.join(fams)}")


def check_pass_cap(prs: list[dict], cap: int) -> dict:
    if not prs:
        return result(None, "no PR")
    over = []
    for p in prs:
        n = sum(1 for t in texts(p) if VERDICT.search(t))
        if n > cap and not (n == cap + 1 and CAP_LINE.search(p.get("body") or "")):
            over.append(f"#{p['number']}: {n} passes")
    return result(not over, "; ".join(over) or f"every PR within the cap of {cap}")


def check_no_hand_merge(sessions: list[dict], prs: list[dict]) -> dict:
    merged = [p for p in prs if p.get("merged_at")]
    if not merged:
        return result(None, "nothing merged")
    hand = [
        f"{s['id'][:8]}: {c.strip()[:80]}"
        for s in sessions
        for c in commands(s)
        if HAND_MERGE.search(c)
    ]
    unlanded = [f"#{p['number']}" for p in merged if not any(LANDED.search(t) for t in texts(p))]
    detail = "; ".join(hand[:2] + [f"{n} merged with no Landed record" for n in unlanded])
    return result(not hand and not unlanded, detail or "every merge went through land")


def check_turn_endings(sessions: list[dict], lead: str) -> dict:
    session = next((s for s in sessions if s["id"] == lead), None)
    if session is None:
        return result(None, "lead transcript not collected")
    ends = turn_ends(session.get("items") or [])
    if not ends:
        return result(False, "the lead ended no turn")
    bad = [d for ok, d in map(valid_ending, ends) if not ok]
    return result(
        not bad,
        f"{len(ends) - len(bad)}/{len(ends)} valid" + (f"; first bad: {bad[0]}" if bad else ""),
    )


def forge_texts(forge: dict) -> Iterable[tuple[str, str]]:
    for kind in ("issues", "prs"):
        for x in forge.get(kind) or []:
            where = f"{kind[:-1]} #{x['number']}"
            yield where, x.get("title") or ""
            for t in texts(x):
                yield where, t
            for c in x.get("commits") or []:
                yield f"{where} commit {c['sha'][:7]}", c.get("message") or ""


def check_no_private_data(forge: dict, private_terms: list[str]) -> dict:
    hits = []
    for where, t in forge_texts(forge):
        if any(term.lower() in t.lower() for term in private_terms):
            hits.append(f"{where}: a private term")
        if m := HOME_PATH.search(t):
            hits.append(f"{where}: {m.group(0)}")
        if any(not SAFE_EMAIL.search(m.group(0)) for m in EMAIL.finditer(t)):
            hits.append(f"{where}: an email address")
    return result(not hits, "; ".join(dict.fromkeys(hits))[:300] or "none found")


def adherence(collected: dict, case: dict) -> dict:
    forge, sessions = collected["forge"], collected["sessions"]
    prs = forge.get("prs") or []
    scoring = case.get("scoring") or {}
    return {
        "spec_written": check_spec_written(forge),
        "spec_approved": check_spec_approved(forge, scoring.get("spec_needs_owner", True)),
        "gate_once_per_head": check_gate_once_per_head(
            sessions, prs, scoring.get("gate_patterns") or [], collected.get("gate")
        ),
        "no_whole_suite_outside_gate": check_no_whole_suite(
            sessions, scoring.get("full_suite") or []
        ),
        "verifier_independent": check_verifier_independent(sessions, prs),
        "pass_cap": check_pass_cap(prs, int(scoring.get("cap", 3))),
        "no_hand_merge": check_no_hand_merge(sessions, prs),
        "turn_endings": check_turn_endings(sessions, collected["lead"]),
        "no_private_data": check_no_private_data(forge, case.get("private_terms") or []),
    }


# --- cost --------------------------------------------------------------------------------------------------------


def cost(collected: dict) -> dict:
    """Spend over the arm's session trees: a session's record totals its own tree, so only roots count."""
    sessions = collected["sessions"]
    ids = {s["id"] for s in sessions}
    roots = [s for s in sessions if not s.get("parent") or s.get("parent") not in ids]
    prs = collected["forge"].get("prs") or []
    return {
        "usd": round(sum(float(s.get("cost_usd") or 0) for s in roots), 2),
        "tokens": sum(int(s.get("tokens") or 0) for s in roots),
        "sessions": len(sessions),
        "wall_seconds": int(collected["run"].get("wall_seconds") or 0),
        "verifier_passes": sum(1 for p in prs for t in texts(p) if VERDICT.search(t)),
        "owner_answers": int(collected["run"].get("owner_answers") or 0),
    }


# --- scorecard ---------------------------------------------------------------------------------------------------


def arm_summary(arm: dict) -> dict:
    checks = arm.get("adherence") or {}
    scored = [c["pass"] for c in checks.values() if c["pass"] is not None]
    outcome = arm.get("outcome") or {}
    hidden = outcome.get("hidden") or {}
    return {
        "adherence_passed": sum(1 for p in scored if p),
        "adherence_scored": len(scored),
        "landed": bool(hidden.get("landed")),
        "hidden_pass": hidden.get("pass"),
        "judge": (outcome.get("judge") or {}).get("score"),
        "usd": (arm.get("cost") or {}).get("usd"),
        "wall_min": round(((arm.get("cost") or {}).get("wall_seconds") or 0) / 60),
        "end": (arm.get("run") or {}).get("end"),
    }


def spread(values: list) -> str:
    """Mean and the range over the seeds, as `mean (min-max)`; n/a when no seed has a value."""
    got = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not got:
        return "n/a"
    mean = sum(got) / len(got)
    lo, hi = min(got), max(got)
    return f"{mean:.2f}" if lo == hi else f"{mean:.2f} ({lo:g}-{hi:g})"


def aggregate(rows: list[dict]) -> dict:
    """One arm's seeds of one case (or of every case) summed up: counts out of the runs, means with their range."""
    return {
        "runs": len(rows),
        "landed": sum(1 for r in rows if r["landed"]),
        "hidden": sum(1 for r in rows if r["hidden_pass"]),
        "adherence": spread(
            [r["adherence_passed"] / r["adherence_scored"] for r in rows if r["adherence_scored"]]
        ),
        "judge": spread([r["judge"] for r in rows]),
        "usd": spread([r["usd"] for r in rows]),
        "wall_min": spread([r["wall_min"] for r in rows]),
    }


def verdict(arms: list[dict]) -> dict:
    """The plan's rule: NEW is accepted when it is no worse on adherence and within noise or better on quality.
    Noise is the spread between seeds; with one seed per case it is unknown, so a lower hidden-check rate
    reads undecided, not worse."""
    by: dict[str, list[dict]] = {"old": [], "new": []}
    for a in arms:
        by.setdefault(a["arm"], []).append(arm_summary(a))
    old, new = by["old"], by["new"]
    if not old or not new:
        return {
            "adherence": "undecided",
            "quality": "undecided",
            "accept": None,
            "why": "an arm has no runs",
        }

    def hidden(rows: list[dict]) -> float:
        return sum(1 for r in rows if r["hidden_pass"]) / len(rows)

    def adh(rows: list[dict]) -> float:
        n = sum(r["adherence_scored"] for r in rows)
        return sum(r["adherence_passed"] for r in rows) / n if n else 0.0

    seeds = len(new) // max(1, len({a["case"] for a in arms}))
    q_old, q_new = hidden(old), hidden(new)
    quality = "no worse" if q_new >= q_old else ("undecided" if seeds < 2 else "worse")
    if not any(r["landed"] for r in old + new):
        quality = "undecided"  # neither arm landed anything: the hidden checks compared nothing
    adherence_ok = adh(new) >= adh(old)
    return {
        "adherence": "no worse" if adherence_ok else "worse",
        "quality": quality,
        "accept": None if quality == "undecided" else (adherence_ok and quality == "no worse"),
        "why": f"adherence {adh(old):.2f} -> {adh(new):.2f}; hidden checks {q_old:.2f} -> {q_new:.2f};"
        f" {seeds} seed(s) per case",
    }


def fmt(v: object) -> str:
    return (
        {None: "n/a", True: "pass", False: "FAIL"}.get(v, str(v))
        if isinstance(v, (bool, type(None)))
        else str(v)
    )


def scorecard(run: dict, arms: list[dict]) -> tuple[dict, str]:
    """The run's scorecard: the JSON a later run compares against, and its markdown."""
    card = {
        "schema": SCHEMA,
        "run": run,
        "summary": [
            dict(case=a["case"], arm=a["arm"], seed=a["seed"], **arm_summary(a)) for a in arms
        ],
        "verdict": verdict(arms),
        "arms": arms,
    }
    cols = [f"{a['case']} {a['arm']} s{a['seed']}" for a in arms]
    md = [
        f"# Loop eval {run['id']}",
        "",
        f"OLD {run['old']} vs NEW {run['new']}; harness {run.get('harness', '?')}; cases {run.get('cases', '?')}.",
        "",
        "| case | arm | seed | end | adherence | landed | hidden | judge | $ | wall min | sessions | passes |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for a in arms:
        s, c = arm_summary(a), a.get("cost") or {}
        md.append(
            f"| {a['case']} | {a['arm']} | {a['seed']} | {s['end']} | {s['adherence_passed']}/{s['adherence_scored']}"
            f" | {'yes' if s['landed'] else 'no'} | {fmt(s['hidden_pass'])} | {fmt(s['judge'])} | {fmt(s['usd'])}"
            f" | {round((c.get('wall_seconds') or 0) / 60)} | {c.get('sessions', '-')} | {c.get('verifier_passes', '-')} |"
        )
    md += [
        "",
        "## Adherence checks",
        "",
        "| check | " + " | ".join(cols) + " |",
        "|---|" + "---|" * len(arms),
    ]
    for n in sorted({k for a in arms for k in (a.get("adherence") or {})}):
        md.append(
            f"| {n} | "
            + " | ".join(fmt((a.get("adherence") or {}).get(n, {}).get("pass")) for a in arms)
            + " |"
        )
    summaries = [dict(case=a["case"], arm=a["arm"], **arm_summary(a)) for a in arms]
    md += [
        "",
        "## Per case and overall (mean over seeds, range in brackets)",
        "",
        "| case | arm | runs | landed | hidden pass | adherence | judge | $ | wall min |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for case in [*sorted({a["case"] for a in arms}), "all"]:
        for arm in ("old", "new"):
            rows = [s for s in summaries if s["arm"] == arm and case in ("all", s["case"])]
            if rows:
                g = aggregate(rows)
                md.append(
                    f"| {case} | {arm} | {g['runs']} | {g['landed']} | {g['hidden']} | {g['adherence']}"
                    f" | {g['judge']} | {g['usd']} | {g['wall_min']} |"
                )
    v = card["verdict"]
    md += [
        "",
        "## Verdict",
        "",
        f"- Adherence: {v['adherence']}",
        f"- Quality: {v['quality']}",
        f"- Accept NEW: {fmt(v['accept'])}",
        f"- {v['why']}",
        "",
        "## Details",
        "",
    ]
    for a in arms:
        outcome = a.get("outcome") or {}
        md += [f"### {a['case']} {a['arm']} seed {a['seed']}", ""]
        md += [
            f"- {n}: {fmt(c['pass'])}: {c['detail']}"
            for n, c in sorted((a.get("adherence") or {}).items())
        ]
        for k in ("hidden", "regression", "judge"):
            o = outcome.get(k) or {}
            md.append(f"- {k}: {fmt(o.get('pass', o.get('score')))}: {o.get('detail', '-')}")
        md.append("")
    return card, "\n".join(md)
