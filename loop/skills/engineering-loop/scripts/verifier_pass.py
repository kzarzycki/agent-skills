"""verifier_pass.py: the one predicate for "this is a Codex verifier pass on this head", read from a PR's REST reviews and
issue comments, so the guards that refuse a repeat Codex pass (cloud_verifier.py's `verify` and `thread`, and
omnigent_agent.py's `start`) cannot drift from each other or from gatekeeper's `passes()` (#3003).

The rules are `passes()`'s: the verifier heading is the start of the body (a review that only quotes or discusses an
earlier verdict is no pass) and the author is trusted, since anyone can review a public repo: the PR's author, the
account running the guard, or a writer (a collaborator permission of write or more, which the caller reads). A
comment of cloud_verifier.py's own counts on its own format: a body that starts `## Verifier report` (its folded
report) or `Head:` (a thread's), with a `Head: <sha>` line and a `Verifier: codex/..., pass <n>` line in it.
No imports beyond the standard library and the gatekeeper skill's folding.py, found where the host installed that
skill when the caller has not put it on the path, so a VM that has the pack's scripts can run it.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

try:
    from folding import machine, visible
except (
    ImportError
):  # a caller that loaded this file alone: the gatekeeper skill's folding.py, beside this tree's
    # importing it would cache its bytecode in the installed skill folder, an untracked change there
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _installed import installed

    sys.path.insert(0, str(installed("gatekeeper")))
    from folding import machine, visible

# gatekeeper.py's PASS, with the Codex family (including qualifiers such as `, same-family`): a review's heading,
# which is the start of the body
HEADING = re.compile(r"Verifier \((codex[^)\n]*)\), pass (\d+)")
# any verifier family's review heading, so another family's verdict never counts as new evidence
ANY_HEADING = re.compile(r"Verifier \([^)\n]+\), pass \d+")
# cloud_verifier.py's comment headings and thread signatures
VERIFIER_REPORT_HEADING = re.compile(r"^## Verifier report\s*$", re.MULTILINE)
VERIFIER_QUESTION_HEADING = re.compile(r"^## Verifier question\s*$", re.MULTILINE)
OWN_START = re.compile(r"## Verifier report\s*$|Head: ", re.MULTILINE)
SIGNATURE = re.compile(r"^Verifier: (codex[^\n]*?), pass (\d+)\s*$", re.MULTILINE)
ANY_SIGNATURE = re.compile(r"^Verifier: [^\n]+, pass \d+\s*$", re.MULTILINE)
VERDICT_LINE = re.compile(r"^VERDICT:\s*\S", re.MULTILINE)
SATISFIED_LINE = re.compile(r"^SATISFIED:\s*(\S+)", re.MULTILINE)
# strip any <details>...</details> block so folded examples never override a visible review verdict
_ANY_DETAILS = re.compile(r"<details\b[^>]*>.*?</details>", re.IGNORECASE | re.DOTALL)
# explicit proof/evidence markers required for a newly created PR comment to authorize evidence-only re-verify (#5470)
EVIDENCE_HEADING = re.compile(r"^#{1,3}\s+Evidence\b", re.IGNORECASE | re.MULTILINE)
EVIDENCE_LABEL = re.compile(
    r"^(?:[-*]\s+)?(?:Manual|Evidence|Proof):\s*\S", re.IGNORECASE | re.MULTILINE
)
# GitHub's collaborator permissions that write
WRITE = ("admin", "maintain", "write")
_MIN_UTC = datetime.min.replace(tzinfo=timezone.utc)


class _PassInfo(NamedTuple):
    family: str
    pass_num: int
    satisfied: str
    timestamp: datetime | None


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp with an explicit timezone (e.g. GitHub's `2026-12-27T01:00:00Z`) to UTC,
    else None (missing or ambiguous timestamps fail closed)."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _visible_body(body: str) -> str:
    """The visible part of `body` with folded `<details>...</details>` blocks removed."""
    return _ANY_DETAILS.sub("", visible(body))


def _satisfied_value(body: str) -> str:
    """The lowercased first token of the last `SATISFIED:` line in `body`, else ''."""
    matches = SATISFIED_LINE.findall(body)
    return matches[-1].lower() if matches else ""


def _verdict_comment_timestamp(item: dict[str, Any]) -> datetime | None:
    """The UTC timestamp of a verifier comment (`created_at`, or the latest of `created_at` and `updated_at` when
    `created_at` is present), else None."""
    created = parse_timestamp(item.get("created_at"))
    if created is None:
        return None
    updated = parse_timestamp(item.get("updated_at"))
    return max(created, updated) if updated is not None else created


def _is_verifier_comment(body: str) -> bool:
    """Whether a PR comment is a verifier report, verifier question, or verdict heading rather than newly posted
    evidence. A comment starting with `Head: ` counts as a verifier thread report only when it carries identifying
    verifier fields (`Verifier:`, `VERDICT:`, or `SATISFIED:`), so head-stamped proof comments are not discarded."""
    text = machine(body)
    if (
        VERIFIER_REPORT_HEADING.match(text)
        or VERIFIER_QUESTION_HEADING.match(text)
        or ANY_HEADING.match(body)
    ):
        return True
    return bool(
        text.startswith("Head: ")
        and (ANY_SIGNATURE.search(text) or VERDICT_LINE.search(text) or SATISFIED_LINE.search(text))
    )


def _has_evidence_marker(body: str) -> bool:
    """Whether `body` explicitly carries proof/evidence via a documented marker (`## Evidence` with content, or a
    `Manual:`, `Evidence:`, or `Proof:` line with non-empty content)."""
    if EVIDENCE_LABEL.search(body):
        return True
    m = EVIDENCE_HEADING.search(body)
    return bool(m and body[m.end() :].strip())


def _is_bot(user: Any) -> bool:
    """Whether a GitHub user object represents a bot account."""
    if not isinstance(user, dict):
        return False
    if str(user.get("type") or "").lower() == "bot":
        return True
    login = user.get("login")
    return isinstance(login, str) and login.lower().endswith("[bot]")


def can_write(permission: str) -> bool:
    """Whether a collaborator permission (`gh api .../collaborators/<login>/permission --jq .permission`) writes."""
    return permission.strip() in WRITE


def trusted(item: Any, logins: Iterable[str], writer: Callable[[str], bool]) -> bool:
    """Whether the review or comment `item` is by the PR's author or the account running the guard (`logins`), or by
    a login `writer` says can write."""
    user = item.get("user") if isinstance(item, dict) else None
    login = user.get("login") if isinstance(user, dict) else None
    return bool(login) and (login in set(logins) or writer(login))


def _trusted_evidence_author(
    item: Any, logins: Iterable[str], writer: Callable[[str], bool]
) -> bool:
    """Whether the author of an evidence comment is trusted: a bot account never bypasses write-permission checks
    merely by matching the PR author's login."""
    user = item.get("user") if isinstance(item, dict) else None
    login = user.get("login") if isinstance(user, dict) else None
    if not isinstance(login, str) or not login:
        return False
    if _is_bot(user):
        return writer(login)
    return login in set(logins) or writer(login)


def _codex_pass_info(
    item: Any,
    head: str,
    logins: Iterable[str],
    writer: Callable[[str], bool],
    comment: bool = False,
) -> _PassInfo | None:
    if not isinstance(item, dict):
        return None
    body = item.get("body") or ""
    if comment:
        text = machine(body)
        found = (
            OWN_START.match(text)
            and re.search(rf"^Head: {re.escape(head)}\s*$", text, re.MULTILINE)
            and SIGNATURE.search(text)
        )
        # prefer visible verdict lines over folded details so an example inside <details> never overrides it
        satisfied = _satisfied_value(_visible_body(body)) or _satisfied_value(text)
        timestamp = _verdict_comment_timestamp(item)
    else:
        found = HEADING.match(body) if item.get("commit_id") == head else None
        # read ONLY the visible review body (outside <details>...</details>) so folded examples never override it
        satisfied = _satisfied_value(_visible_body(body))
        timestamp = parse_timestamp(item.get("submitted_at"))
    # the cheap reads first: the writer lookup is a request
    if not found or not trusted(item, logins, writer):
        return None
    return _PassInfo(found[1], int(found[2]), satisfied, timestamp)


def codex_pass(
    item: Any,
    head: str,
    logins: Iterable[str],
    writer: Callable[[str], bool],
    comment: bool = False,
) -> tuple[str, int] | None:
    """The (family, pass number) of the Codex verifier pass that `item` (a review, or with `comment` an issue
    comment) is on `head`, else None."""
    info = _codex_pass_info(item, head, logins, writer, comment=comment)
    return (info.family, info.pass_num) if info else None


def latest_evidence_after(
    comments: Iterable[Any],
    verdict_at: datetime,
    logins: Iterable[str] = (),
    writer: Callable[[str], bool] = lambda login: False,
) -> datetime | None:
    """The newest UTC `created_at` timestamp of a newly created trusted non-verifier PR comment carrying an explicit
    evidence marker (`## Evidence`, `Manual:`, `Evidence:`, or `Proof:`) strictly after `verdict_at`, else None.
    Comment edits (`updated_at` alone), plain status updates, and `## Verifier question` comments do not qualify."""
    logins = set(logins)
    newest: datetime | None = None
    for item in comments:
        if not isinstance(item, dict):
            continue
        body = item.get("body") or ""
        if not body.strip() or _is_verifier_comment(body) or not _has_evidence_marker(body):
            continue
        ts = parse_timestamp(item.get("created_at"))
        if ts is None or ts <= verdict_at:
            continue
        if not _trusted_evidence_author(item, logins, writer):
            continue
        if newest is None or ts > newest:
            newest = ts
    return newest


def _codex_passes(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: set[str],
    writer: Callable[[str], bool],
) -> list[_PassInfo]:
    return [
        info
        for info in (
            *(_codex_pass_info(r, head, logins, writer) for r in reviews),
            *(_codex_pass_info(c, head, logins, writer, comment=True) for c in comments),
        )
        if info is not None
    ]


def _evidence_reverify_from_passes(
    passes: list[_PassInfo],
    comments: list[Any],
    logins: set[str],
    writer: Callable[[str], bool],
) -> datetime | None:
    if not passes or any(p.satisfied == "yes" for p in passes):
        return None
    # Fail closed if any relevant verdict on `head` lacks a valid parseable timestamp
    if any(p.timestamp is None for p in passes):
        return None
    latest_ts = max(p.timestamp for p in passes if p.timestamp is not None)
    # Every verdict at the latest timestamp and the highest-numbered verdict must be `SATISFIED: no`
    if any(p.satisfied != "no" for p in passes if p.timestamp == latest_ts):
        return None
    highest_pass = max(passes, key=lambda p: (p.pass_num, p.timestamp or _MIN_UTC))
    if highest_pass.satisfied != "no":
        return None
    # Require evidence strictly newer than EVERY relevant verdict timestamp on `head`
    return latest_evidence_after(comments, latest_ts, logins, writer)


def evidence_reverify_at(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: Iterable[str] = (),
    writer: Callable[[str], bool] = lambda login: False,
) -> datetime | None:
    """Whether an evidence-only Codex re-verify is permitted on `head` (#5470): returns the newest newly created
    trusted non-verifier evidence comment timestamp strictly after every relevant Codex verdict timestamp on `head`
    when every verdict has a valid timestamp, the latest verdict ended `SATISFIED: no`, and no Codex pass on `head`
    ended `SATISFIED: yes`; else None (fail closed)."""
    logins_set = set(logins)
    passes = _codex_passes(reviews, comments, head, logins_set, writer)
    return _evidence_reverify_from_passes(passes, comments, logins_set, writer)


def earlier_codex_pass(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: Iterable[str] = (),
    writer: Callable[[str], bool] = lambda login: False,
) -> tuple[str, str] | None:
    """The (family, pass) of the newest Codex verifier pass already on `head`, else None. A second pass on an
    unchanged head repeats the first one's reading at the same cost, so the lead pushes a fix, or starts another
    route, instead (#2870), unless every Codex verdict on `head` has a valid timestamp, the latest ended
    `SATISFIED: no` (with no `SATISFIED: yes` pass on `head`), and newly created trusted PR evidence was posted
    strictly after every verdict timestamp (#5470). `logins` are the PR's author and the account running the guard."""
    logins_set = set(logins)
    passes = _codex_passes(reviews, comments, head, logins_set, writer)
    if not passes:
        return None
    if _evidence_reverify_from_passes(passes, comments, logins_set, writer) is not None:
        return None
    best = max(passes, key=lambda p: (p.pass_num, p.timestamp or _MIN_UTC))
    return best.family, str(best.pass_num)
