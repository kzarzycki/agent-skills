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
    from folding import machine
except (
    ImportError
):  # a caller that loaded this file alone: the gatekeeper skill's folding.py, beside this tree's
    # importing it would cache its bytecode in the installed skill folder, an untracked change there
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _installed import installed

    sys.path.insert(0, str(installed("gatekeeper")))
    from folding import machine

# gatekeeper.py's PASS, with the Codex family: a review's heading, which is the start of the body
HEADING = re.compile(r"Verifier \((codex[^,)\n]*)\), pass (\d+)")
# any verifier family's review heading, so another family's verdict never counts as new evidence
ANY_HEADING = re.compile(r"Verifier \([^)\n]+\), pass \d+")
# cloud_verifier.py's comment: its folded report's heading, or a thread's `Head:` line, first
OWN_START = re.compile(r"## Verifier report\s*$|Head: ", re.MULTILINE)
SIGNATURE = re.compile(r"^Verifier: (codex[^,\n]*), pass (\d+)\s*$", re.MULTILINE)
SATISFIED_LINE = re.compile(r"^SATISFIED:\s*(\S+)", re.MULTILINE)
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


def _satisfied_value(body: str) -> str:
    """The lowercased first token of the last `SATISFIED:` line in `body`, else ''."""
    matches = SATISFIED_LINE.findall(body)
    return matches[-1].lower() if matches else ""


def _comment_timestamp(item: dict[str, Any]) -> datetime | None:
    """The latest parseable UTC timestamp of a PR issue comment (`created_at` / `updated_at`), else None."""
    found = [
        ts
        for key in ("created_at", "updated_at")
        if (ts := parse_timestamp(item.get(key))) is not None
    ]
    return max(found) if found else None


def _is_verifier_comment(body: str) -> bool:
    """Whether a PR comment is a verifier report or verdict heading rather than newly posted evidence."""
    text = machine(body)
    return bool(OWN_START.match(text) or ANY_HEADING.match(body))


def can_write(permission: str) -> bool:
    """Whether a collaborator permission (`gh api .../collaborators/<login>/permission --jq .permission`) writes."""
    return permission.strip() in WRITE


def trusted(item: Any, logins: Iterable[str], writer: Callable[[str], bool]) -> bool:
    """Whether the review or comment `item` is by the PR's author or the account running the guard (`logins`), or by
    a login `writer` says can write."""
    user = item.get("user") if isinstance(item, dict) else None
    login = user.get("login") if isinstance(user, dict) else None
    return bool(login) and (login in set(logins) or writer(login))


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
        satisfied = _satisfied_value(text) or _satisfied_value(body)
        timestamp = _comment_timestamp(item)
    else:
        found = HEADING.match(body) if item.get("commit_id") == head else None
        satisfied = _satisfied_value(body)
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
    """The newest UTC timestamp of a trusted non-verifier PR comment posted (or edited) strictly after `verdict_at`,
    else None."""
    logins = set(logins)
    newest: datetime | None = None
    for item in comments:
        if not isinstance(item, dict):
            continue
        body = item.get("body") or ""
        if not body.strip() or _is_verifier_comment(body):
            continue
        ts = _comment_timestamp(item)
        if ts is None or ts <= verdict_at:
            continue
        if not trusted(item, logins, writer):
            continue
        if newest is None or ts > newest:
            newest = ts
    return newest


def evidence_reverify_at(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: Iterable[str] = (),
    writer: Callable[[str], bool] = lambda login: False,
) -> datetime | None:
    """Whether an evidence-only Codex re-verify is permitted on `head` (#5470): returns the newest trusted
    non-verifier PR comment timestamp strictly after the latest Codex pass's verdict timestamp when that latest pass
    ended `SATISFIED: no` (and no Codex pass on `head` ended `SATISFIED: yes`), else None (fail closed)."""
    logins = set(logins)
    passes = [
        info
        for info in (
            *(_codex_pass_info(r, head, logins, writer) for r in reviews),
            *(_codex_pass_info(c, head, logins, writer, comment=True) for c in comments),
        )
        if info is not None
    ]
    if not passes or any(p.satisfied == "yes" for p in passes):
        return None
    latest = max(passes, key=lambda p: (p.pass_num, p.timestamp or _MIN_UTC))
    if latest.satisfied != "no" or latest.timestamp is None:
        return None
    return latest_evidence_after(comments, latest.timestamp, logins, writer)


def earlier_codex_pass(
    reviews: list[Any],
    comments: list[Any],
    head: str,
    logins: Iterable[str] = (),
    writer: Callable[[str], bool] = lambda login: False,
) -> tuple[str, str] | None:
    """The (family, pass) of the newest Codex verifier pass already on `head`, else None. A second pass on an
    unchanged head repeats the first one's reading at the same cost, so the lead pushes a fix, or starts another
    route, instead (#2870), unless the latest Codex pass on `head` ended `SATISFIED: no` (with no `SATISFIED: yes`
    pass on `head`) and new trusted PR evidence was posted strictly after that verdict (#5470). `logins` are the PR's
    author and the account running the guard."""
    logins = set(logins)
    passes = [
        info
        for info in (
            *(_codex_pass_info(r, head, logins, writer) for r in reviews),
            *(_codex_pass_info(c, head, logins, writer, comment=True) for c in comments),
        )
        if info is not None
    ]
    if not passes:
        return None
    if not any(p.satisfied == "yes" for p in passes):
        latest = max(passes, key=lambda p: (p.pass_num, p.timestamp or _MIN_UTC))
        if (
            latest.satisfied == "no"
            and latest.timestamp is not None
            and latest_evidence_after(comments, latest.timestamp, logins, writer) is not None
        ):
            return None
    best = max(passes, key=lambda p: (p.pass_num, p.timestamp or _MIN_UTC))
    return best.family, str(best.pass_num)
