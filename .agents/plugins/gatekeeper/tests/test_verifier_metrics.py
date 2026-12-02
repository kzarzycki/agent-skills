"""scripts/verifier_metrics.py: rejected-finding share, misses after a satisfied verdict and passes per landed PR, per
verifier (#1252), on recorded API responses served by a fake `gh api`."""

from __future__ import annotations

import datetime as dt
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "gatekeeper" / "scripts"
spec = importlib.util.spec_from_file_location("verifier_metrics", SCRIPTS / "verifier_metrics.py")
assert spec and spec.loader
verifier_metrics = importlib.util.module_from_spec(spec)
sys.modules["verifier_metrics"] = verifier_metrics
spec.loader.exec_module(verifier_metrics)

REPO = "acme/widgets"
SINCE = dt.date(2026, 11, 17)
ALPHA = "codex/m1/med"
BETA = "claude/m2/high"


def item(
    number: int, merged: str | None = "2026-11-18T12:00:00Z", body: str = ""
) -> dict[str, Any]:
    return {"number": number, "body": body, "pull_request": {"merged_at": merged}}


def review(who: str, n: int, head: str, satisfied: bool, extra: str = "") -> dict[str, Any]:
    return {
        "commit_id": head,
        "body": f"**Verifier ({who}), pass {n}**{extra}\n\nVERDICT: 0 blockers, 0 majors, 0 minors\n"
        f"SATISFIED: {'yes' if satisfied else 'no'}\nRisk: low",
    }


def finding(cid: int, who: str, n: int = 1) -> dict[str, Any]:
    return {"id": cid, "body": f"**Verifier ({who}), pass {n}** a finding"}


def reply(cid: int, parent: int, text: str) -> dict[str, Any]:
    return {"id": cid, "in_reply_to_id": parent, "body": text}


# #1: ALPHA, 2 passes (the second satisfied); 3 findings: addressed, invalid, and one the lead left no word on.
# #2: ALPHA same-family qualifier on one pass, a finding wont_fix; its own human comment is no finding.
# #3: BETA, one pass, no findings; it is the head of a later revert (satisfied on the head it merged at).
# #4: no verifier review at all.
# #5: reverts #3 (satisfied on its final head: a BETA miss); #6 reverts #7 (an older head satisfied, the final not).
# #7 merged before the period.
RECORDED: dict[str, Any] = {
    "search/issues": {
        "items": [
            item(1),
            item(2),
            item(3),
            item(4),
            item(5, body="Reverts #3\n\nPart of #99"),
            item(6, body="reverts #7"),
            item(8, merged=None),
        ]
    },
    "repos/acme/widgets/pulls/1/reviews": [
        review(ALPHA, 1, "a1", False),
        {"commit_id": "x", "body": "plain human review"},
        review(ALPHA, 2, "a2", True, " (merge of main)"),
    ],
    "repos/acme/widgets/pulls/1/comments": [
        finding(10, ALPHA),
        reply(11, 10, "ADDRESSED in abc123"),
        finding(12, ALPHA),
        reply(13, 12, "**INVALID**: the loop is bounded"),
        finding(14, ALPHA),
        reply(15, 14, "thanks, will look"),
    ],
    "repos/acme/widgets/pulls/2/reviews": [review("codex/m1/med, same-family", 1, "b1", True)],
    "repos/acme/widgets/pulls/2/comments": [
        finding(20, ALPHA),
        reply(21, 20, "WONT_FIX: triaged to #55"),
        {"id": 22, "body": "a human's own comment"},
    ],
    "repos/acme/widgets/pulls/3/reviews": [review(BETA, 1, "c1", True)],
    "repos/acme/widgets/pulls/3/comments": [],
    "repos/acme/widgets/pulls/3": {"head": {"sha": "c1"}},
    "repos/acme/widgets/pulls/4/reviews": [],
    "repos/acme/widgets/pulls/4/comments": [],
    "repos/acme/widgets/pulls/5/reviews": [review(ALPHA, 1, "e1", True)],
    "repos/acme/widgets/pulls/5/comments": [],
    "repos/acme/widgets/pulls/6/reviews": [],
    "repos/acme/widgets/pulls/6/comments": [],
    "repos/acme/widgets/pulls/7/reviews": [
        review(BETA, 1, "old", True),
        review(BETA, 2, "new", False),
    ],
    "repos/acme/widgets/pulls/7": {"head": {"sha": "new"}},
}


class FakeGh:
    def __init__(self, recorded: dict[str, Any]) -> None:
        self.recorded = recorded
        self.calls: list[str] = []

    def __call__(self, path: str) -> Any:
        self.calls.append(path)
        route = unquote(path.replace("+", " "))
        base = route.split("?")[0]
        page = int(re.search(r"[?&]page=(\d+)", route).group(1)) if "&page=" in route else 1
        if base in self.recorded:
            body = self.recorded[base]
            if page == 1:
                return body
            return [] if isinstance(body, list) else {k: [] for k in body}
        raise RuntimeError(f"no recorded response for {path}")


def rows() -> dict[str, dict[str, Any]]:
    return verifier_metrics.collect(FakeGh(RECORDED), REPO, SINCE, SINCE + dt.timedelta(days=6))[
        "rows"
    ]


def test_findings_are_counted_per_resolution_reason_and_verifier() -> None:
    alpha = rows()[ALPHA]
    assert (
        alpha["findings"],
        alpha["ADDRESSED"],
        alpha["INVALID"],
        alpha["WONT_FIX"],
        alpha[""],
    ) == (
        4,
        1,
        1,
        1,
        1,
    )
    assert verifier_metrics.share(alpha) == "33%"  # the unlabelled thread is not judged


def test_a_same_family_qualifier_is_no_tier_and_a_human_comment_no_finding() -> None:
    assert set(rows()) == {ALPHA, BETA, "no verifier"} | {"codex/m1/med"}
    assert verifier_metrics.verifier_of("claude, same-family") == "claude"
    assert verifier_metrics.family_tier("claude") == ("claude", "-")
    assert verifier_metrics.family_tier(ALPHA) == ("codex", "m1/med")


def test_passes_per_pr_count_distinct_passes_by_the_last_verifier() -> None:
    data = rows()
    assert data[ALPHA]["passes"] == [2, 1, 1]  # #1 two passes, #2 one, #5 one
    assert data[BETA]["passes"] == [1]
    assert data["no verifier"]["passes"] == [0, 0] and data["no verifier"]["prs"] == 2  # #4 and #6


def test_a_revert_after_a_satisfied_verdict_on_the_final_head_is_that_verifiers_miss() -> None:
    collected = verifier_metrics.collect(
        FakeGh(RECORDED), REPO, SINCE, SINCE + dt.timedelta(days=6)
    )
    assert collected["rows"][BETA]["misses"] == 1  # #5 reverts #3
    assert collected["rows"][ALPHA]["misses"] == 0
    assert (
        collected["unmatched_reverts"] == 1
    )  # #6 reverts #7, whose satisfied verdict was on an older head


def test_report_prints_the_table_with_a_total_row() -> None:
    text = verifier_metrics.report(FakeGh(RECORDED), REPO, SINCE, 7)
    lines = text.splitlines()
    assert lines[0] == f"{REPO} 2026-11-17..2026-11-23: merged 6"
    assert lines[1].split() == [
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
    assert lines[-2].split() == ["total", "6", "4", "1", "1", "1", "1", "33%", "1", "0.8"]
    assert lines[-1] == "reverts after no satisfied verdict 1"


def test_a_period_with_no_merged_pr_says_so() -> None:
    gh = FakeGh({"search/issues": {"items": []}})
    assert verifier_metrics.report(gh, REPO, SINCE, 7) == f"{REPO} 2026-11-17..2026-11-23: merged 0"


def test_calls_are_one_search_and_two_listings_per_merged_pr() -> None:
    gh = FakeGh(RECORDED)
    verifier_metrics.collect(gh, REPO, SINCE, SINCE + dt.timedelta(days=6))
    assert len([c for c in gh.calls if c.startswith("search/issues")]) == 1
    assert len([c for c in gh.calls if "/comments" in c]) == 6
    assert len([c for c in gh.calls if "/reviews" in c]) == 6 + 2  # plus each revert's target


def test_an_api_error_exits_1_naming_the_call(capsys) -> None:
    assert verifier_metrics.main([REPO, "--since", "2026-11-17"], FakeGh({})) == 1
    assert "search/issues" in capsys.readouterr().err
