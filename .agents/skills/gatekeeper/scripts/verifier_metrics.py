#!/usr/bin/env -S uv run -q --script
# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""verifier-metrics: how good the verifier's review was over a period, per verifier family and tier, so a change to
the verifier's role file, its model tier or its family can be judged on a number and not a feeling (#1252). Read-only: it prints and
posts nothing. The data is on GitHub, so it reads GitHub (this file, beside loop_metrics.py), not session logs
(omnigent-telemetry, which reports spend).

    uv run scripts/verifier_metrics.py <owner/repo> [<owner/repo> ...] --since <YYYY-MM-DD> [--days 7]

One table per repo for the PRs merged in the `--days` days from `--since`, a row per verifier (`<family>` and `<tier>`, read from
its signature `<harness>/<model>/<effort>`: the harness is the family, the rest the tier, `-` for a bare family) and a
`total` row:

    verifier           PRs  findings  addressed  wont_fix  invalid  unlabelled  invalid%  misses  passes/PR
    codex/m1/med         4        11          6         2        3           0       27%       1        2.0

- findings: inline comments of the verifier's reviews (`Verifier (<signature>), pass <n>`), each the root of a PR thread.
- addressed / wont_fix / invalid: the reason the thread's last reply leads with, the word the worker or the lead
  writes first when it resolves the thread (SKILL.md, Review trail). unlabelled: a thread whose replies lead with
  none of the three, still open or resolved without the word; it is left out of invalid%.
- invalid%: invalid / (addressed + wont_fix + invalid): the verifier's noise.
- misses: a merged PR in the period that says `Reverts #<n>`, where #<n> had a `SATISFIED: yes` verifier review on its
  final head. The miss is the review's verifier's. `reverts after no satisfied verdict N` counts the others.
- passes/PR: distinct verifier passes per merged PR (the rounds to land), by the family and tier of its last pass; a
  merged PR with no verifier review is counted under `no verifier`.

Not built here: the replay set (past reverted PRs with a one-line answer key and clean controls) the issue also asks
for, and After-merge failures that did not revert (#1252).

Quota, per repo: one search for the period's merged PRs, then one `pulls/<n>/reviews` and one `pulls/<n>/comments` call
per merged PR (a page per 100), and for each revert, `pulls/<target>` and `pulls/<target>/reviews` once. A failed API call
exits 1 naming the call. Needs `gh`, nothing else.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from loop_metrics import Gh, pages, parse_time, real_gh

PASS = re.compile(r"Verifier \((.+?)\), pass (\d+)")
SATISFIED = re.compile(r"^\W*SATISFIED:\W*(yes|no)\b", re.IGNORECASE | re.MULTILINE)
REVERTS = re.compile(r"^\W*Reverts #(\d+)", re.IGNORECASE | re.MULTILINE)
REASON = re.compile(r"^\W*(ADDRESSED|WONT_FIX|INVALID)\b", re.IGNORECASE)
REASONS = ("ADDRESSED", "WONT_FIX", "INVALID")
NONE = "no verifier"


def verifier_of(label: str) -> str:
    """`codex/m1/med` for a signature; `claude` for `claude, same-family` (a qualifier is no tier)."""
    return label.split(",")[0].strip()


def family_tier(verifier: str) -> tuple[str, str]:
    family, _, tier = verifier.partition("/")
    return family, tier or "-"


def merged_prs(gh: Gh, repo: str, first: dt.date, last: dt.date) -> dict[int, dict[str, Any]]:
    query = f"repo:{repo} is:pr is:merged merged:{first}..{last}"
    found = pages(gh, "search/issues?q=" + query.replace(" ", "+"), "items")
    return {
        item["number"]: {
            "body": item.get("body") or "",
            "merged": parse_time(item["pull_request"]["merged_at"]),
        }
        for item in found
        if (item.get("pull_request") or {}).get("merged_at")
    }


def passes_of(gh: Gh, repo: str, number: int) -> list[dict[str, Any]]:
    """The PR's verifier reviews, oldest first: verifier, pass, head and whether satisfied."""
    out = []
    for review in pages(gh, f"repos/{repo}/pulls/{number}/reviews"):
        body = review.get("body") or ""
        found = PASS.search(body)
        if not found:
            continue
        verdict = SATISFIED.findall(body)
        out.append(
            {
                "verifier": verifier_of(found.group(1)),
                "pass": int(found.group(2)),
                "head": review.get("commit_id") or "",
                "satisfied": bool(verdict) and verdict[-1].lower() == "yes",
            }
        )
    return out


def resolutions(gh: Gh, repo: str, number: int) -> list[tuple[str, str]]:
    """Each verifier finding on the PR as (verifier, reason): the word its thread's last reply leads with, else ''."""
    comments = pages(gh, f"repos/{repo}/pulls/{number}/comments")
    replies: dict[int, list[str]] = {}
    for comment in comments:
        if comment.get("in_reply_to_id"):
            replies.setdefault(comment["in_reply_to_id"], []).append(comment.get("body") or "")
    found = []
    for comment in comments:
        label = PASS.search(comment.get("body") or "")
        if comment.get("in_reply_to_id") or not label:
            continue
        reason = ""
        for text in reversed(replies.get(comment["id"], [])):
            match = REASON.match(text)
            if match:
                reason = match.group(1).upper()
                break
        found.append((verifier_of(label.group(1)), reason))
    return found


def collect(gh: Gh, repo: str, first: dt.date, last: dt.date) -> dict[str, Any]:
    prs = merged_prs(gh, repo, first, last)
    rows: dict[str, dict[str, Any]] = {}

    def row(verifier: str) -> dict[str, Any]:
        return rows.setdefault(
            verifier,
            {"prs": 0, "passes": [], "findings": 0, "misses": 0, **{r: 0 for r in REASONS}, "": 0},
        )

    unmatched = 0
    for number, pr in sorted(prs.items()):
        reviews = passes_of(gh, repo, number)
        owner = reviews[-1]["verifier"] if reviews else NONE
        row(owner)["prs"] += 1
        row(owner)["passes"].append(len({r["pass"] for r in reviews}))
        for verifier, reason in resolutions(gh, repo, number):
            entry = row(verifier)
            entry["findings"] += 1
            entry[reason] += 1
        for target in {int(n) for n in REVERTS.findall(pr["body"])} - {number}:
            head = gh(f"repos/{repo}/pulls/{target}")["head"]["sha"]
            satisfied = [
                r for r in passes_of(gh, repo, target) if r["satisfied"] and r["head"] == head
            ]
            if satisfied:
                row(satisfied[-1]["verifier"])["misses"] += 1
            else:
                unmatched += 1
    return {"rows": rows, "merged": len(prs), "unmatched_reverts": unmatched}


def share(entry: dict[str, Any]) -> str:
    judged = sum(entry[r] for r in REASONS)
    return f"{round(100 * entry['INVALID'] / judged)}%" if judged else "-"


def table(rows: dict[str, dict[str, Any]]) -> list[str]:
    total: dict[str, Any] = {
        "prs": 0,
        "passes": [],
        "findings": 0,
        "misses": 0,
        **{r: 0 for r in REASONS},
        "": 0,
    }
    for entry in rows.values():
        for key in ("prs", "findings", "misses", *REASONS, ""):
            total[key] += entry[key]
        total["passes"] += entry["passes"]
    head = [
        "verifier",
        "PRs",
        "findings",
        "addressed",
        "wont_fix",
        "invalid",
        "unlabelled",
        "invalid%",
        "misses",
        "passes/PR",
    ]
    lines = [head]
    for name, entry in [*sorted(rows.items()), ("total", total)]:
        family, tier = family_tier(name) if name not in ("total", NONE) else (name, "")
        label = name if name in ("total", NONE) else f"{family}/{tier}" if tier != "-" else family
        mean = f"{statistics.mean(entry['passes']):.1f}" if entry["passes"] else "-"
        lines.append(
            [
                label,
                str(entry["prs"]),
                str(entry["findings"]),
                str(entry["ADDRESSED"]),
                str(entry["WONT_FIX"]),
                str(entry["INVALID"]),
                str(entry[""]),
                share(entry),
                str(entry["misses"]),
                mean,
            ]
        )
    widths = [max(len(r[i]) for r in lines) for i in range(len(head))]
    return [
        "  ".join(
            cell.ljust(w) if i == 0 else cell.rjust(w) for i, (cell, w) in enumerate(zip(r, widths))
        ).rstrip()
        for r in lines
    ]


def report(gh: Gh, repo: str, since: dt.date, days: int) -> str:
    last = since + dt.timedelta(days=days - 1)
    data = collect(gh, repo, since, last)
    head = f"{repo} {since}..{last}: merged {data['merged']}"
    if not data["merged"]:
        return head
    return "\n".join(
        [
            head,
            *table(data["rows"]),
            f"reverts after no satisfied verdict {data['unmatched_reverts']}",
        ]
    )


def main(argv: list[str] | None = None, gh: Gh = real_gh) -> int:
    parser = argparse.ArgumentParser(
        prog="verifier-metrics",
        description="Rejected-finding share, misses after a satisfied verdict and passes per landed PR, per verifier.",
    )
    parser.add_argument("repos", nargs="+", metavar="owner/repo")
    parser.add_argument(
        "--since", required=True, type=dt.date.fromisoformat, help="first day, YYYY-MM-DD"
    )
    parser.add_argument("--days", type=int, default=7, help="days in the period (default 7)")
    args = parser.parse_args(argv)
    code = 0
    for repo in args.repos:
        try:
            print(report(gh, repo, args.since, args.days))
        except RuntimeError as error:
            print(f"{repo}: error, {error}", file=sys.stderr)
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
