#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build Goal & Standing Promise team startup/restart briefs from the GitHub issue alone (#5781).

    uv run scripts/team_brief.py --repo owner/repo --issue <n> [--restart] [--wake-reason <text>]
    uv run scripts/team_brief.py --from-json <issue.json> [--comments-json <comments.json>] [--json]

The GitHub Goal or Standing Promise issue is the team's single charter (no second charter file).
Parses Owner team, Outcome, Measure, Limit, Near-limit, End, Autonomous scope / Decision boundary,
Ratchet state (`target` | `kept`), and the latest `## Lead state` resumption comment. See
`../references/goal-promise-teams.md` for the team lifecycle and operational mechanics.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_HEADING_LINE_RE = re.compile(r"^\s*#{1,6}\s+")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|")
_TABLE_SEP_RE = re.compile(r"^[\s:-]+$")

_OWNER_TEAM_KEYS = r"(?:owning\s+team|owner\s+team|team\s+owner|owner|team)"
_OUTCOME_KEYS = r"(?:outcome|objective)"
_MEASURE_KEYS = (
    r"(?:measurement|measure|metrics?|success\s+metrics?|measured\s+by|turns\s+red|kpis?)"
)
_END_KEYS = r"(?:end|done(?:\s+when)?|closes?\s+when|target\s+date|exit(?:\s+criteria)?)"
_LIMIT_KEYS = r"(?:limit|slo|threshold|budget|ceiling)"
_NEAR_LIMIT_KEYS = r"(?:near[- ]?limit(?:\s+threshold)?|warn(?:ing)?(?:\s+threshold)?)"
_AUTONOMOUS_SCOPE_KEYS = (
    r"(?:decision\s+boundary|autonomous\s+scope|autonomy(?:\s+boundary)?|escalation\s+boundary)"
)
_RATCHET_KEYS = r"(?:ratchet(?:\s+state)?|outcome\s+state|promise\s+state)"
_KNOWN_KEYS = (
    rf"(?:{_OWNER_TEAM_KEYS}|{_OUTCOME_KEYS}|{_MEASURE_KEYS}|{_END_KEYS}"
    rf"|{_LIMIT_KEYS}|{_NEAR_LIMIT_KEYS}|{_AUTONOMOUS_SCOPE_KEYS}|{_RATCHET_KEYS})"
)
_FIELD_LABEL_LINE_RE = re.compile(
    rf"(?i)^[ \t]*(?:[-*+][ \t]+)?(?:\*\*|__)?(?:"
    rf"{_KNOWN_KEYS}(?:\*\*|__)?[ \t]*:(?!//)"
    rf"|[A-Za-z][A-Za-z_-]{{0,24}}(?:[ \t]*\([^)\n]{{1,24}}\))?(?:\*\*|__)?[ \t]*:(?:\*\*|__)?(?:[ \t]|$)"
    rf")"
)
_PROMISE_TITLE_RE = re.compile(
    r"(?i)(?:^\s*\[(?:standing\s+)?promise\]|^\s*(?:standing\s+)?promise(?:\s*[:—–]|\s+-\s+|$)|\bstanding\s+promise\b)"
)
_STANDING_END_RE = re.compile(r"(?i)^(?:never|none|n/a|ongoing|standing|indefinite|no\s+end)\b")
_UNOWNED_VALUES = frozenset({"none", "unowned", "tbd", "n/a", "nobody", "-", "—"})
_RATCHET_STATES = frozenset({"target", "kept"})
_LEAD_STATE_HEADING_RE = re.compile(r"(?im)^\s*##\s+Lead\s+state\b")
_SESSION_ID_RE = re.compile(
    r"(?i)(?:/c/[0-9a-f]{8,64}\b|\bsession[_ -]?id\s*[:=]\s*[A-Za-z0-9_-]{6,}|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b)"
)


@dataclass(frozen=True)
class TeamCharter:
    """Single-charter fields parsed directly from a Goal or Standing Promise GitHub issue."""

    issue_number: int
    title: str
    kind: str  # "goal" or "promise"
    owner_team: str | None = None
    outcome: str | None = None
    measure: str | None = None
    end: str | None = None
    limit: str | None = None
    near_limit: str | None = None
    autonomous_scope: str | None = None
    ratchet_state: str | None = None
    url: str | None = None


def _labels_lower(issue: dict[str, Any]) -> set[str]:
    out: set[str] = set()
    for lbl in issue.get("labels") or ():
        name = lbl["name"] if isinstance(lbl, dict) else str(lbl)
        out.add(name.strip().lower())
    return out


def _extract_field(body: str, keys_pattern: str) -> str | None:
    inline_re = re.compile(
        rf"(?im)^[ \t]*(?:[-*+][ \t]+)?(?:\*\*|__)?{keys_pattern}(?:\*\*|__)?[ \t]*:(?:\*\*|__)?[ \t]*(?!(?:\*\*|__)\s*$)(\S.*)$"
    )
    match = inline_re.search(body)
    if match:
        return match.group(1).strip()

    table_re = re.compile(rf"(?im)^\s*\|\s*(?:\*\*|__)?{keys_pattern}(?:\*\*|__)?\s*\|\s*([^|]+)\|")
    for tmatch in table_re.finditer(body):
        val = tmatch.group(1).strip()
        if val and not _TABLE_SEP_RE.match(val):
            return val

    label_only_re = re.compile(
        rf"(?i)^[ \t]*(?:[-*+][ \t]+)?(?:\*\*|__)?{keys_pattern}(?:\*\*|__)?[ \t]*:(?:\*\*|__)?[ \t]*$"
    )
    heading_re = re.compile(rf"(?i)^\s*#{{1,6}}\s*{keys_pattern}\b")
    lines = body.splitlines()
    for idx, line in enumerate(lines):
        if heading_re.match(line):
            for nxt in lines[idx + 1 :]:
                if not nxt.strip():
                    continue
                if _HEADING_LINE_RE.match(nxt) or _FIELD_LABEL_LINE_RE.match(nxt):
                    break
                return nxt.strip()
        elif label_only_re.match(line):
            for nxt in lines[idx + 1 :]:
                if not nxt.strip():
                    continue
                if (
                    _HEADING_LINE_RE.match(nxt)
                    or _FIELD_LABEL_LINE_RE.match(nxt)
                    or _TABLE_ROW_RE.match(nxt)
                ):
                    break
                return nxt.strip()
    return None


def _normalize_team(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip().strip("`'\"").strip()
    if cleaned.startswith("@"):
        cleaned = cleaned[1:].strip()
    if cleaned.lower().startswith("team:"):
        cleaned = cleaned[5:].strip()
    if not cleaned or cleaned.lower() in _UNOWNED_VALUES:
        return None
    return cleaned


def detect_kind(issue: dict[str, Any]) -> str:
    """Return 'promise' or 'goal' from labels, issue type, title, or body fields."""
    labels = _labels_lower(issue)
    issue_type = (
        str(issue.get("issue_type") or (issue.get("type") or {}).get("name") or "").strip().lower()
    )
    if "kind:promise" in labels or issue_type == "promise":
        return "promise"
    if "kind:goal" in labels or issue_type == "goal":
        return "goal"
    title = str(issue.get("title") or "")
    body = str(issue.get("body") or "")
    end_val = _extract_field(body, _END_KEYS)
    has_finite_end = end_val is not None and not _STANDING_END_RE.match(end_val)
    if _PROMISE_TITLE_RE.search(title) or (
        _extract_field(body, _LIMIT_KEYS) and not has_finite_end
    ):
        return "promise"
    return "goal"


def parse_team_charter(issue: dict[str, Any]) -> TeamCharter:
    """Parse owning team and charter fields directly from a Goal or Standing Promise issue."""
    body = str(issue.get("body") or "")
    kind = detect_kind(issue)
    owner = _normalize_team(str(issue.get("owner") or ""))
    if owner is None:
        owner = _normalize_team(_extract_field(body, _OWNER_TEAM_KEYS))
    if owner is None:
        for lbl in sorted(_labels_lower(issue)):
            if lbl.startswith("team:"):
                owner = _normalize_team(lbl)
                if owner is not None:
                    break

    ratchet_raw = _extract_field(body, _RATCHET_KEYS)
    ratchet_state: str | None = None
    if ratchet_raw:
        token = ratchet_raw.strip().strip("`'\"").split()[0].lower().rstrip(".,;:")
        if token in _RATCHET_STATES:
            ratchet_state = token

    return TeamCharter(
        issue_number=int(issue["number"]),
        title=str(issue.get("title") or ""),
        kind=kind,
        owner_team=owner,
        outcome=_extract_field(body, _OUTCOME_KEYS),
        measure=_extract_field(body, _MEASURE_KEYS),
        end=_extract_field(body, _END_KEYS),
        limit=_extract_field(body, _LIMIT_KEYS),
        near_limit=_extract_field(body, _NEAR_LIMIT_KEYS),
        autonomous_scope=_extract_field(body, _AUTONOMOUS_SCOPE_KEYS),
        ratchet_state=ratchet_state,
        url=str(issue.get("html_url") or issue.get("url") or "") or None,
    )


def validate_charter(charter: TeamCharter) -> list[str]:
    """Return missing charter fields required for the issue to serve as a standalone charter."""
    missing: list[str] = []
    if not charter.outcome:
        missing.append("Outcome")
    if not charter.measure:
        missing.append("Measure")
    if charter.kind == "promise":
        if not charter.limit:
            missing.append("Limit")
    else:
        if not charter.end:
            missing.append("End")
    if not charter.autonomous_scope:
        missing.append("Decision boundary / Autonomous scope")
    return missing


def extract_lead_state(comments: Sequence[dict[str, Any]]) -> str | None:
    """Return the latest `## Lead state` comment body from an issue's comments, if any."""
    found: str | None = None
    for comment in comments:
        body = str(comment.get("body") or "")
        if _LEAD_STATE_HEADING_RE.search(body):
            found = body.strip()
    return found


def lead_state_has_session_ids(lead_state: str | None) -> bool:
    """Return True if a `## Lead state` comment contains ephemeral session IDs (disallowed)."""
    if not lead_state:
        return False
    return bool(_SESSION_ID_RE.search(lead_state))


def build_team_brief(
    charter: TeamCharter,
    *,
    repo: str | None = None,
    wake_reason: str | None = None,
    lead_state: str | None = None,
    restart: bool = False,
) -> str:
    """Render a concise startup or restart brief linking to the Goal/Promise issue as single charter."""
    issue_ref = charter.url or (
        f"https://github.com/{repo}/issues/{charter.issue_number}"
        if repo
        else f"#{charter.issue_number}"
    )
    team_label = charter.owner_team or "unowned"
    kind_label = "Standing Promise team" if charter.kind == "promise" else "Goal team"
    mode_line = (
        "Fresh session restarted from the issue alone (previous session gone)."
        if restart
        else "Long-running team session bound directly to its GitHub issue charter."
    )

    lines = [
        f"# {kind_label}: {team_label} ({charter.title})",
        "",
        mode_line,
        "",
        f"**Single Charter (source of truth — no second charter file):** {issue_ref}",
        "",
        "Read the Goal/Standing Promise issue above and its `## Lead state` comment before acting.",
        "",
        "## Parsed charter summary",
        f"- **Kind:** `{charter.kind}`",
        f"- **Owner team:** `{team_label}`",
        f"- **Outcome:** {charter.outcome or '(missing on issue — update issue first)'}",
        f"- **Measure:** {charter.measure or '(missing on issue — update issue first)'}",
    ]
    if charter.kind == "promise":
        lines.append(f"- **Limit:** {charter.limit or '(missing on issue — update issue first)'}")
        if charter.near_limit:
            lines.append(f"- **Near-limit:** {charter.near_limit}")
    else:
        lines.append(f"- **End:** {charter.end or '(missing on issue — update issue first)'}")
    if charter.ratchet_state:
        lines.append(f"- **Ratchet state:** `{charter.ratchet_state}`")
    lines.append(
        f"- **Decision boundary:** {charter.autonomous_scope or '(missing on issue — clarify before acting)'}"
    )

    if wake_reason:
        lines += ["", "## Wake trigger", wake_reason.strip()]

    lines += [
        "",
        "## Operating loop & boundaries",
        "- Run the closed loop (`measure -> worst miss -> fix -> merge -> measure`), judged by your **measure** (never PR count).",
        "- **`unknown` is never `green`:** if the real measurement is missing, fake-only, stale, or failing, your first job is to build or fix the real measurement.",
    ]
    if charter.kind == "promise":
        lines.append(
            "- **Promise lifecycle:** sleep (zero token cost) while `green`; act whenever `red`, `near-limit`, or `unknown`."
        )
    else:
        lines.append(
            "- **Goal lifecycle:** work until the measure is met AND a recurring/per-release automated check keeps it true, then close the Goal and hand off ongoing check ownership to a Standing Promise team."
        )
    lines += [
        "- **Outcome ratchet:** once `kept`, any miss is a bug prioritized ahead of new work. Tighten limits as results improve; never loosen a limit to make a red check pass.",
        "- **Durable resumption (`## Lead state`):** keep one comment headed `## Lead state` on the issue, edited in place (current measured numbers, work in flight, next 3 items, open risks — **no session IDs**).",
        "- **Autonomy:** own your sub-issues, workers, cross-family verifiers, and normal merge gate landings; send zero per-PR reports or idle pings to the coordinator.",
        "- **Turn discipline:** set a timer or PR/child watch and end your turn while waiting; verify receipt by reply, not queue acknowledgement.",
        "- **Escalate to coordinator (with a recommendation) ONLY for:** (a) user-visible/behavioral change outside an approved spec, (b) owner-only boundaries, (c) unresolved cross-team conflict, or (d) outcome state flip (`red <-> green`).",
    ]

    if lead_state:
        lines += ["", "## Latest resumption state from issue", lead_state.strip()]

    return "\n".join(lines) + "\n"


def _gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def fetch_issue_and_comments(
    repo: str, issue_number: int, runner: Any = _gh
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Fetch a Goal/Promise issue and its comments via `gh api`."""
    issue = json.loads(runner("api", f"repos/{repo}/issues/{issue_number}"))
    comments = json.loads(
        runner("api", f"repos/{repo}/issues/{issue_number}/comments", "--paginate")
    )
    if not isinstance(comments, list):
        comments = []
    return issue, comments


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--repo", help="GitHub repository in owner/repo format")
    parser.add_argument("--issue", type=int, help="Goal or Standing Promise issue number")
    parser.add_argument("--from-json", type=Path, help="read issue JSON from a local file")
    parser.add_argument(
        "--comments-json", type=Path, help="read issue comments JSON from a local file"
    )
    parser.add_argument(
        "--restart",
        action="store_true",
        help="mark brief as a coordinator restart from the issue alone",
    )
    parser.add_argument(
        "--wake-reason", help="optional wake message from the nightly hygiene report"
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="emit parsed charter and validation JSON",
    )
    args = parser.parse_args(argv)

    if args.from_json is not None:
        issue = json.loads(args.from_json.read_text(encoding="utf-8"))
        comments = (
            json.loads(args.comments_json.read_text(encoding="utf-8"))
            if args.comments_json is not None
            else []
        )
    elif args.repo and args.issue:
        issue, comments = fetch_issue_and_comments(args.repo, args.issue)
    else:
        parser.error("pass either --from-json <file> or both --repo <owner/repo> and --issue <n>")

    charter = parse_team_charter(issue)
    lead_state = extract_lead_state(comments)
    missing = validate_charter(charter)
    brief = build_team_brief(
        charter,
        repo=args.repo,
        wake_reason=args.wake_reason,
        lead_state=lead_state,
        restart=args.restart,
    )

    if args.as_json:
        print(
            json.dumps(
                {
                    "charter": asdict(charter),
                    "missing": missing,
                    "has_lead_state": lead_state is not None,
                    "lead_state_has_session_ids": lead_state_has_session_ids(lead_state),
                    "brief": brief,
                },
                indent=2,
            )
        )
        return 0

    sys.stdout.write(brief)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
