#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Build Goal & Standing Promise team startup/restart briefs from the GitHub issue alone (#5781).

    uv run scripts/team_brief.py --repo owner/repo --issue <n> [--restart] [--wake-reason <text>]
    uv run scripts/team_brief.py --from-json <issue.json> [--comments-json <comments.json>] [--json]

The GitHub Goal or Standing Promise issue is the team's single charter (no second charter file).
Delegates charter parsing to gatekeeper's `hygiene_report.py` (single parser, no drift) and reads
only trusted (`OWNER`/`MEMBER`/`COLLABORATOR` or explicit allowlist) `## Lead state` comments.
See `../references/goal-promise-teams.md` for the team lifecycle and operational mechanics.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

TRUSTED_AUTHOR_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
_LEAD_STATE_START_RE = re.compile(r"(?i)^##\s+Lead\s+state(?:\s|$)")
_SESSION_ID_RE = re.compile(
    r"(?i)(?:/c/[0-9a-f]{8,64}\b|\bsession[_ -]?id\s*[:=]\s*[A-Za-z0-9_-]{6,}|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b)"
)


def _resolver() -> Any:
    """Load this folder's `_installed.py` by path to locate sibling pack skills."""
    name = f"{__name__}_installed"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(
            name, Path(__file__).resolve().with_name("_installed.py")
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[name] = module
    return sys.modules[name]


def _hygiene_report() -> Any:
    """Load gatekeeper's `hygiene_report.py` so charter parsing has one implementation."""
    name = f"{__name__}_hygiene_report"
    if name not in sys.modules:
        scripts_dir = _resolver().installed("gatekeeper")
        spec = importlib.util.spec_from_file_location(name, scripts_dir / "hygiene_report.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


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


def detect_kind(issue: dict[str, Any]) -> str:
    """Return 'promise' or 'goal' from labels, issue type, title, or body fields."""
    return str(_hygiene_report().detect_goal_kind(issue))


def parse_team_charter(issue: dict[str, Any]) -> TeamCharter:
    """Parse owning team and charter fields directly from a Goal or Standing Promise issue."""
    hr = _hygiene_report()
    kind = hr.detect_goal_kind(issue)
    charter = hr.parse_goal_charter(issue, kind)
    return TeamCharter(
        issue_number=charter.issue_number,
        title=charter.title,
        kind=charter.kind,
        owner_team=charter.owner,
        outcome=charter.outcome,
        measure=charter.measure,
        end=charter.end,
        limit=charter.limit,
        near_limit=charter.near_limit,
        autonomous_scope=charter.autonomous_scope,
        ratchet_state=charter.ratchet_state,
        url=str(issue.get("html_url") or issue.get("url") or "") or None,
    )


def validate_charter(charter: TeamCharter) -> list[str]:
    """Return missing charter fields required for the issue to serve as a standalone charter."""
    missing: list[str] = []
    if not charter.owner_team:
        missing.append("Owner team")
    if not charter.outcome:
        missing.append("Outcome")
    if not charter.measure:
        missing.append("Measure")
    if charter.kind == "promise":
        if not charter.limit:
            missing.append("Limit")
        if not charter.near_limit:
            missing.append("Near-limit")
    else:
        if not charter.end:
            missing.append("End")
    if not charter.autonomous_scope:
        missing.append("Decision boundary / Autonomous scope")
    return missing


def is_trusted_comment(
    comment: dict[str, Any], *, trusted_logins: Collection[str] | None = None
) -> bool:
    """Return True only for comments authored by trusted repo maintainers or allowlisted logins."""
    assoc = str(comment.get("author_association") or "").strip().upper()
    if assoc in TRUSTED_AUTHOR_ASSOCIATIONS:
        return True
    if trusted_logins:
        user = comment.get("user")
        login = str(user.get("login") if isinstance(user, dict) else "").strip().lower()
        if login and login in {u.strip().lower() for u in trusted_logins}:
            return True
    return False


def _is_lead_state_body(body: str) -> bool:
    stripped = body.lstrip()
    return bool(stripped and _LEAD_STATE_START_RE.match(stripped))


def extract_lead_state(
    comments: Sequence[dict[str, Any]], *, trusted_logins: Collection[str] | None = None
) -> str | None:
    """Return the latest trusted `## Lead state` comment body from an issue's comments, if any.

    Ignores comments from untrusted authors (fail-closed) and comments that merely quote
    `## Lead state` later in the body rather than starting with the heading.
    """
    found: str | None = None
    for comment in comments:
        body = str(comment.get("body") or "")
        if not _is_lead_state_body(body):
            continue
        if not is_trusted_comment(comment, trusted_logins=trusted_logins):
            continue
        found = body.strip()
    return found


def count_untrusted_lead_state_comments(
    comments: Sequence[dict[str, Any]], *, trusted_logins: Collection[str] | None = None
) -> int:
    """Count `## Lead state` comments ignored because their author is not trusted."""
    count = 0
    for comment in comments:
        body = str(comment.get("body") or "")
        if _is_lead_state_body(body) and not is_trusted_comment(
            comment, trusted_logins=trusted_logins
        ):
            count += 1
    return count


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
        lines.append(
            f"- **Near-limit:** {charter.near_limit or '(missing on issue — update issue first)'}"
        )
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
        "--trusted-login",
        action="append",
        default=[],
        help="additional GitHub login trusted to author `## Lead state` comments (repeatable)",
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

    trusted = args.trusted_login or None
    charter = parse_team_charter(issue)
    lead_state = extract_lead_state(comments, trusted_logins=trusted)
    untrusted_count = count_untrusted_lead_state_comments(comments, trusted_logins=trusted)
    missing = validate_charter(charter)
    has_session_ids = lead_state_has_session_ids(lead_state)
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
                    "ignored_untrusted_lead_states": untrusted_count,
                    "lead_state_has_session_ids": has_session_ids,
                    "brief": brief,
                },
                indent=2,
            )
        )
        return 0

    if missing:
        print(
            f"team_brief.py: warning: incomplete charter — missing: {', '.join(missing)}",
            file=sys.stderr,
        )
    if untrusted_count:
        print(
            f"team_brief.py: warning: ignored {untrusted_count} untrusted `## Lead state` comment(s)",
            file=sys.stderr,
        )
    if has_session_ids:
        print(
            "team_brief.py: warning: `## Lead state` contains ephemeral session IDs (remove them)",
            file=sys.stderr,
        )

    sys.stdout.write(brief)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
