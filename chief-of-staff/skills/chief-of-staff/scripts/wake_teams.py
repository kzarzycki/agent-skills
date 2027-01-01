#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["PyYAML==6.0.3"]
# ///
"""Dispatch nightly Goal & Standing Promise team wakes via `omnigent_agent.py` (#5781).

    uv run scripts/wake_teams.py --sessions <sessions.json> [--report-json <report.json>]
                                 [--measurements <path>] [--repo <owner/repo>]
                                 [--cos-session <id>] [--dry-run] [--json]

Reads `hygiene_report.py --json --wake-plan` (or runs it directly), resolves each owning team's
session, sends one relay message per non-green team (`red`, `near-limit`, `unknown`) through
`omnigent_agent.py relay`, and hands missing/unreachable sessions to coordinator restart using a
fresh brief generated from the Goal/Promise issue alone (`team_brief.py --restart`).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True


def _resolver() -> Any:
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


def _load_sibling(mod_name: str, path: Path) -> Any:
    if mod_name not in sys.modules:
        spec = importlib.util.spec_from_file_location(mod_name, path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
    return sys.modules[mod_name]


def _hygiene_report() -> Any:
    scripts_dir = _resolver().installed("gatekeeper")
    return _load_sibling(f"{__name__}_hygiene_report", scripts_dir / "hygiene_report.py")


def _team_brief() -> Any:
    return _load_sibling(
        f"{__name__}_team_brief", Path(__file__).resolve().with_name("team_brief.py")
    )


def installed_omnigent() -> Path | None:
    """Return the installed `omnigent_agent.py` path if `omnigent-agents` is present."""
    folder = _resolver().found("omnigent-agents")
    if folder is None or not (folder / "omnigent_agent.py").is_file():
        return None
    return folder / "omnigent_agent.py"


def _records_from_report_payload(payload: Mapping[str, Any], hr: Any) -> list[Any]:
    records: list[Any] = []
    for raw in payload.get("goal_governance") or ():
        if not isinstance(raw, Mapping):
            continue
        records.append(
            hr.GoalGovernanceRecord(
                number=int(raw["number"]),
                title=str(raw.get("title") or ""),
                kind=str(raw.get("kind") or "promise"),
                missing=tuple(raw.get("missing") or ()),
                owner=raw.get("owner"),
                measurement_state=str(raw.get("measurement_state") or "unknown"),
                measurement_reason=str(raw.get("measurement_reason") or ""),
                ratchet_state=raw.get("ratchet_state"),
                charter=None,
            )
        )
    return records


def _run_hygiene_report_json(
    measurements: Path | None = None, *, runner: Any = subprocess.run
) -> dict[str, Any]:
    script = _resolver().installed("gatekeeper") / "hygiene_report.py"
    cmd = [sys.executable, "-B", str(script), "--json", "--wake-plan"]
    if measurements is not None:
        cmd += ["--measurements", str(measurements)]
    res = runner(cmd, capture_output=True, text=True, check=True)
    return json.loads(res.stdout)


RELAY_DELIVERED_EXITS = frozenset({0, 5, 7})
RELAY_OFFLINE_EXIT = 8


def _relay_message(
    omnigent_script: Path | None,
    session_id: str,
    message: str,
    *,
    dry_run: bool = False,
    runner: Any = subprocess.run,
) -> str:
    """Relay a message via `omnigent_agent.py relay` and classify its exit code (#5781).

    Exit 0 (delivered), 5 (queued behind a prompt), and 7 (posted, confirmation read failed)
    mean the session is live and received/queued the message (`"messaged"`).
    Exit 8 means the session's host is offline (`"retry_later"` — do NOT restart).
    Exit 4 (or any other non-zero exit) means the session is gone (`"gone"`).
    """
    if dry_run:
        return "messaged"
    if omnigent_script is None:
        print(
            f"wake_teams.py: cannot relay to {session_id}; omnigent_agent.py not found",
            file=sys.stderr,
        )
        return "gone"
    res = runner(
        [sys.executable, "-B", str(omnigent_script), "relay", session_id, message],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode in RELAY_DELIVERED_EXITS:
        if res.returncode in (5, 7):
            note = "queued behind prompt" if res.returncode == 5 else "posted, unconfirmed"
            print(
                f"wake_teams.py: relay to {session_id} exited {res.returncode} ({note}); "
                "treating session as live",
                file=sys.stderr,
            )
        return "messaged"
    if res.returncode == RELAY_OFFLINE_EXIT:
        print(
            f"wake_teams.py: relay to {session_id} exited {RELAY_OFFLINE_EXIT} (host offline); "
            "retry later without restarting",
            file=sys.stderr,
        )
        return "retry_later"
    print(
        f"wake_teams.py: relay to {session_id} failed (exit {res.returncode}): {res.stderr.strip()}",
        file=sys.stderr,
    )
    return "gone"


def _build_restart_prompt(
    team: str,
    issue_numbers: tuple[int, ...],
    wake_message: str,
    *,
    repo: str | None = None,
    tb: Any = None,
) -> str:
    tb_mod = tb or _team_brief()
    brief_text = ""
    if repo and issue_numbers:
        try:
            issue, comments = tb_mod.fetch_issue_and_comments(repo, issue_numbers[0])
            charter = tb_mod.parse_team_charter(issue)
            lead_state = tb_mod.extract_lead_state(comments)
            brief_text = tb_mod.build_team_brief(
                charter,
                repo=repo,
                wake_reason=wake_message,
                lead_state=lead_state,
                restart=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(
                f"wake_teams.py: could not fetch #{issue_numbers[0]} for restart brief: {exc}",
                file=sys.stderr,
            )
    issues_str = ", ".join(f"#{n}" for n in issue_numbers)
    header = (
        f"Coordinator restart requested for team `{team}` ({issues_str}) — "
        "previous session gone or unreachable."
    )
    if brief_text:
        return f"{header}\n\n{brief_text}"
    return f"{header}\n\n{wake_message}"


def dispatch_from_report(
    payload: Mapping[str, Any],
    *,
    sessions: Mapping[str, str],
    omnigent_script: Path | None = None,
    cos_session: str | None = None,
    repo: str | None = None,
    dry_run: bool = False,
    runner: Any = subprocess.run,
) -> list[Any]:
    """Dispatch wakes for a `hygiene_report.py --json` payload using `dispatch_wakes`."""
    hr = _hygiene_report()
    records = _records_from_report_payload(payload, hr)
    norm_sessions = {
        k.strip().lower(): v.strip() for k, v in sessions.items() if k.strip() and v.strip()
    }

    def resolve_session(team: str) -> str | None:
        return norm_sessions.get(team.strip().lower())

    def send_message(session_id: str, message: str) -> str:
        return _relay_message(omnigent_script, session_id, message, dry_run=dry_run, runner=runner)

    def request_restart(team: str, issue_numbers: tuple[int, ...], message: str) -> bool:
        prompt = _build_restart_prompt(team, issue_numbers, message, repo=repo)
        if not cos_session:
            print(
                f"wake_teams.py: restart requested for `{team}` "
                f"({', '.join(f'#{n}' for n in issue_numbers)}); no --cos-session configured",
                file=sys.stderr,
            )
            return False
        status = _relay_message(
            omnigent_script, cos_session, prompt, dry_run=dry_run, runner=runner
        )
        return status == "messaged"

    return hr.dispatch_wakes(
        records,
        resolve_session=resolve_session,
        send_message=send_message,
        request_restart=request_restart,
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--report-json",
        type=Path,
        help="path to JSON output from `hygiene_report.py --json --wake-plan` (runs it if omitted)",
    )
    parser.add_argument(
        "--measurements",
        type=Path,
        help="measurements JSON file forwarded to `hygiene_report.py` when --report-json is omitted",
    )
    parser.add_argument(
        "--sessions",
        type=Path,
        help="JSON file mapping `{team_name: session_id}` for active team sessions",
    )
    parser.add_argument(
        "--repo",
        help="GitHub repository (`owner/repo`) used to render restart briefs from issues",
    )
    parser.add_argument(
        "--cos-session",
        help="coordinator session ID to notify when a team session must be restarted",
    )
    parser.add_argument(
        "--omnigent",
        type=Path,
        help="path to `omnigent_agent.py` (default: installed `omnigent-agents` skill)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="compute wake/restart actions without relaying messages",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit results as JSON")
    args = parser.parse_args(argv)

    hr = _hygiene_report()
    if args.report_json is not None:
        payload = json.loads(args.report_json.read_text(encoding="utf-8"))
    else:
        payload = _run_hygiene_report_json(args.measurements)

    sessions = hr.load_team_sessions(args.sessions)
    omnigent_script = args.omnigent if args.omnigent is not None else installed_omnigent()
    results = dispatch_from_report(
        payload,
        sessions=sessions,
        omnigent_script=omnigent_script,
        cos_session=args.cos_session,
        repo=args.repo,
        dry_run=args.dry_run,
    )
    failed = any(r.action in ("restart_failed", "retry_later") for r in results)

    if args.as_json:
        print(json.dumps([asdict(r) for r in results], indent=2))
        return 1 if failed else 0

    if not results:
        print("No team wakes needed (all owned Goals/Promises are green).")
        return 0
    for res in results:
        issues_str = ", ".join(f"#{n}" for n in res.issue_numbers)
        if res.action == "retry_later":
            target = f" -> session {res.session_id} (host offline; retry later)"
        elif res.action == "restart_failed":
            target = " -> coordinator restart FAILED"
        elif res.session_id:
            target = f" -> session {res.session_id}"
        else:
            target = " -> coordinator restart"
        print(f"- team `{res.team}` ({issues_str}): {res.action}{target}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
