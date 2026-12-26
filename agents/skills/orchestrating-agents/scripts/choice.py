"""Which harness, model and effort an agent starts on: the one place that chooses, for every role and backend (#5011).

``choose`` takes the loop config (loop_config.py), the role, the flags, the author's signature and the backend's
``probe`` (why a candidate can't run here, else ''), and gives a ``Choice``. `harnesses:` is permission and
`agents.<role>` preference: a candidate outside the list is skipped, and with no harness configured a verifier takes the
list's order and any other role the harness in use. Around it: the model families, the cloud pools' balancing, the job's
size and risk, the records of a harness found out of quota or logged out, and where a role's file is. agents.py and the
Omnigent driver load this file by path; it starts nothing. A module, not a command: ../references/loop-config.md documents the config."""

from __future__ import annotations

import contextlib
import errno
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _beside(name: str) -> Any:
    """``<name>.py`` of this folder, loaded by path under a name of this module's, since a script may be imported from
    anywhere and another skill's copy may already be loaded."""
    path = Path(__file__).resolve().with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"{__name__}_{name.strip('_')}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LOOP_CONFIG = _beside("loop_config")
installed = _beside("_installed").found


class Fail(Exception):
    """A reason to exit nonzero. ``status`` is the HTTP status of the answer that caused it, when there was one."""

    code = 1
    status: int | None = None


def text_or_file(arg: str) -> tuple[str, Path | None]:
    """A brief or message argument: the file it names, read, and that file; else the text itself
    and None, when it reads as text (it holds whitespace, or is too long for a file name). One word
    naming no file (nothing there, a directory, a path through a file) is a usage error (exit 2),
    since it is most likely a mistyped path; a file that exists but can't be read exits 1."""
    try:
        return Path(arg).read_text(), Path(arg)
    except OSError as e:
        no_file = isinstance(e, (FileNotFoundError, IsADirectoryError, NotADirectoryError))
        if e.errno == errno.ENAMETOOLONG or (no_file and re.search(r"\s", arg)):
            return arg, None
        error = Fail(
            f"{arg}: no such file; pass a file or the text itself"
            if no_file
            else f"{arg}: {e.strerror or e}"
        )
        error.code = 2 if no_file else 1
        raise error from e


class GhFail(Fail):
    """``gh`` failed; ``why`` is what it said."""

    why = ""


def gh(*args: str, timeout: float = 30.0, cwd: Path | None = None) -> str:
    """``gh``'s output, run in this checkout (or ``cwd``) with its login."""
    try:
        return subprocess.run(
            ["gh", *args], capture_output=True, text=True, timeout=timeout, check=True, cwd=cwd
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        why = (getattr(e, "stderr", "") or str(e)).strip()
        failed = GhFail(f"gh {' '.join(args)}: {why}")
        failed.why = why
        raise failed from e


def repo_slug(cwd: Path | None = None, gh: Callable[..., str] = gh) -> str:
    """``owner/name`` of the GitHub repository of ``cwd`` (default: this one) (``gh repo view``); a failure is a ``Fail``."""
    args = ("repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner")
    slug = (gh(*args, cwd=cwd) if cwd else gh(*args)).strip()
    if not re.fullmatch(r"[^/\s]+/[^/\s]+", slug):
        raise Fail(f"gh repo view named no repository: {slug[:80]!r}")
    return slug


# A role file is a `<role>.md` at the top of an installed skill folder whose frontmatter says `role: <role>`. Its
# keys are all this backend knows of a role, so it names no skill that ships one:
#   phase       the `omni.phase` label of its sessions
#   tools       the built-in tools the role calls. A lean role's (``LEAN_ROLES``) Claude session gets only these, with no
#               user MCP servers, whose schemas and listings it would otherwise re-read every turn; Omnigent's own and
#               plugins' servers stay. The loop config's `agents.<role>.tools` names more, or `full`. Any other role keeps
#               every tool and server
#   one-per-pr  one session of it runs per PR (#1806)
#   reviews     it reviews a PR: `--pr` names that PR, not a report channel
#   label-only  a `--role` name that only labels the session; the brief carries nothing of the file
FRONTMATTER = re.compile(r"\A---\n(.*?)^---\n", re.DOTALL | re.MULTILINE)


def frontmatter(path: Path) -> dict[str, str]:
    """The flat ``key: value`` lines of ``path``'s frontmatter; `{}` when it has none or can't be read."""
    try:
        found = FRONTMATTER.match(path.read_text())
    except (OSError, UnicodeDecodeError):
        return {}
    lines = found[1].splitlines() if found else []
    pairs = (line.partition(":") for line in lines if line[:1].isalpha())
    return {key.strip(): value.strip() for key, sep, value in pairs if sep}


def modified(path: Path) -> float:
    """``path``'s mtime, 0 when it has gone."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def skill_roots() -> list[Path]:
    """The skills directories role files are read from, nearest first: this skill's own, the plugins beside it (a
    checkout of the pack), a Claude Code plugin cache's newest versions, then the project's."""
    up = Path(__file__).resolve().parents
    roots = [up[2]]
    if len(up) > 4 and (up[4] / ".claude-plugin" / "marketplace.json").is_file():
        roots += sorted(up[4].glob("[!.]*/skills"))
    # a plugin version with no marketplace at its root is a cache entry, as `_installed.in_tree` tells it apart: a
    # checkout's plugin has a plugin.json too, and the folder above a checkout holds other repositories
    elif len(up) > 5 and (up[3] / ".claude-plugin" / "plugin.json").is_file():
        cached = up[5].glob("[!.]*/[!.]*/skills")
        live = [path for path in cached if not (path.parent / ".orphaned_at").exists()]
        roots += sorted(live, key=modified, reverse=True)
    with contextlib.suppress(FileNotFoundError):  # a removed working directory has no skills
        roots.append(Path.cwd() / ".claude" / "skills")
    return roots


def role_files() -> dict[str, Path]:
    """Each installed role's file by its name, the nearest one winning."""
    found: dict[str, Path] = {}
    for root in skill_roots():
        for path in sorted(root.glob("*/*.md")):
            if path.stem not in found and frontmatter(path).get("role") == path.stem:
                found[path.stem] = path
    return found


def role_fields(role: str | None) -> dict[str, str]:
    """``--role``'s frontmatter: the file's own, else (a project's own copy with none) the installed role's of the
    same name; `{}` with no role."""
    if not role:
        return {}
    path = Path(role)
    if (own := frontmatter(path)).get("role"):
        return own
    installed_file = role_files().get(path.stem)
    return frontmatter(installed_file) if installed_file else {}


def declares(fields: Mapping[str, str], key: str) -> bool:
    """Whether a role's frontmatter sets ``key`` to anything but ``false``."""
    return fields.get(key, "false").lower() != "false"


def roles_with(key: str) -> tuple[str, ...]:
    """The installed roles whose frontmatter sets ``key``: what a live session's ``omni.role`` label is matched on."""
    return tuple(name for name, path in role_files().items() if declares(frontmatter(path), key))


def loop_skill() -> str:
    """The name of the skill that ships the reviewing role, which briefs cite for its rules and whose cache folder
    this driver shares; this skill's own name where none is installed."""
    reviewer = next((p for p in role_files().values() if declares(frontmatter(p), "reviews")), None)
    return reviewer.parent.name if reviewer else "orchestrating-agents"


LOOP = loop_skill()


def resolve_role(role: str) -> str:
    """``--role`` as a file path: a path that is a file stays; a bare role name (``worker``, ``verifier``,
    ``lead``) is the installed role file of that name (a cloud child gets its text, so its launch dir needs no
    copy); anything else is left as given."""
    if Path(role).is_file() or not (found := role_files().get(role)):
        return role
    return str(found)


def lead_skill(role: str) -> Path | None:
    """The SKILL.md a lead's role file is half of, which states the rules every role shares; None for another role."""
    skill = Path(role).with_name("SKILL.md")
    return skill if Path(role).stem == "lead" and skill.is_file() else None


def role_sentence(role: str) -> str:
    """The brief's line that sends a child on this machine to its role file."""
    also = f" and {skill}" if (skill := lead_skill(role)) else ""
    return f"Your role file is {role}; read it{also} first.\n"


# A failure whose text matches one of these is a usage limit: the account behind every session
# ran out, so every session fails alike until it resets (at the time the text may print) or the
# owner resets it early. Each is transient too, but parked with the others rather than revived on
# its own: one probe revive at a time, all revived once it succeeds, and one report for them all.
USAGE_LIMIT_ERRORS = (
    r"\bhit your\b.{0,40}?\blimit",  # "You've hit your weekly limit · resets Nov 16, 6am (UTC)"
    r"\busage limit",
)


RESETS = re.compile(
    r"\bresets\s+(?:(?P<month>[a-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2}),?\s+)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d\d))?\s*(?P<half>[ap]m)\s*\((?P<zone>[^)]+)\)",
    re.IGNORECASE,
)


# Codex's refusal: "try again at Dec 19th, 2026 2:26 PM": an ordinal day, an optional year and no zone (the host's own)
TRY_AGAIN_AT = re.compile(
    r"\btry\s+again\s+at\s+(?P<month>[a-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?"
    r"(?:,?\s+(?P<year>\d{4}))?,?\s+(?P<hour>\d{1,2}):(?P<minute>\d\d)\s*(?P<half>[ap]m)\b",
    re.IGNORECASE,
)


MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


# Antigravity's out-of-quota banner: "Individual quota reached. Please upgrade ... Resets in 129h5m17s." The agent prints it
# and then sits idle, so a turn that ended on it is a failure, and the reset time it names holds every later gemini
# start (#2919). Both parts must be there, so a Claude or Codex turn that says "quota reached" is never one.
AGY_QUOTA = re.compile(r"\bIndividual quota reached\b", re.IGNORECASE)


AGY_RESETS_IN = re.compile(r"\bresets?\s+in\s+((?:\d+\s*[dhms]\s*)+)", re.IGNORECASE)


def agy_quota_reset(text: str, now: float) -> tuple[float, str] | None:
    """The instant (epoch seconds) and the printed duration of an Antigravity quota banner in ``text``, else None:
    text with no ``Individual quota reached`` and a ``Resets in`` time is no banner."""
    if not AGY_QUOTA.search(text) or not (match := AGY_RESETS_IN.search(text)):
        return None
    seconds = sum(
        int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u.lower()]
        for n, u in re.findall(r"(\d+)\s*([dhms])", match[1], re.IGNORECASE)
    )
    return now + seconds, match[1].strip()


def agy_quota_path() -> Path:
    """Where the last Antigravity quota-out is recorded, one file per host account."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / LOOP
    return cache / "agy-quota.json"


AGY_ERROR_ID = re.compile(r"\bError ID:\s*([0-9a-f][0-9a-f-]{7,})", re.IGNORECASE)


def agy_quota_state() -> dict:
    """The recorded quota-out: ``until`` (its latest reset) and ``seen`` (each banner's Error ID with its reset)."""
    try:
        state = json.loads(agy_quota_path().read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


# agy's two quota buckets run out separately: its Gemini models and the partner models it also serves (#3038).
AGY_GROUPS = ("gemini", "partner")


AGY_QUOTA_MODEL = re.compile(
    r"\bIndividual quota reached for\s+([A-Za-z0-9][\w.\-/]*)", re.IGNORECASE
)


def agy_quota_group(text: str) -> str:
    """The model group an Antigravity quota banner is for: ``partner`` when it names a model that is not a Gemini
    one, else ``gemini`` (a banner naming no model is the Gemini bucket's, the one a verifier start spends)."""
    named = AGY_QUOTA_MODEL.search(text)
    return "partner" if named and not named[1].lower().startswith("gemini") else "gemini"


def agy_quota_untils(state: dict) -> dict[str, float]:
    """The reset of each model group in a recorded ``state``; a record from before the groups, one ``until``
    number, is the Gemini group's."""
    until = state.get("until")
    if isinstance(until, dict):
        found: dict[str, float] = {}
        for group, value in until.items():
            try:
                found[str(group)] = float(value)
            except (TypeError, ValueError):
                continue
        return found
    try:
        return {"gemini": float(until)} if until else {}
    except (TypeError, ValueError):
        return {}


def write_agy_quota(untils: dict[str, float], seen: dict) -> None:
    path = agy_quota_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"until": untils, "seen": seen}))
    except OSError:
        pass  # the failed turn still names the reset; only the start's refusal is lost


def record_agy_quota(reset: float, key: str | None = None, group: str = "gemini") -> None:
    """Record that Antigravity's quota of model ``group`` is out until ``reset``, never lowering an earlier, later
    reset, and the banner's Error ID ``key`` as seen, so the same banner left in a pane later is no new quota-out."""
    state = agy_quota_state()
    seen = state.get("seen") if isinstance(state.get("seen"), dict) else {}
    if key:
        seen[key] = reset
    untils = agy_quota_untils(state)
    untils[group] = max(untils.get(group, 0.0), reset)
    write_agy_quota(untils, seen)


def clear_agy_quota() -> None:
    """Set every group's reset to 0 and keep ``seen``, so a banner still on an open pane is not counted again."""
    state = agy_quota_state()
    seen = state.get("seen") if isinstance(state.get("seen"), dict) else {}
    write_agy_quota({group: 0.0 for group in {*AGY_GROUPS, *agy_quota_untils(state)}}, seen)


def agy_quota_until(now: float, group: str = "gemini") -> float | None:
    """The reset instant of a recorded quota-out of model ``group`` still in force at ``now``, else None: a Gemini
    start reads the Gemini group only."""
    until = agy_quota_untils(agy_quota_state()).get(group, 0.0)
    return until if until > now else None


def agy_quota_show() -> str:
    """One line per model group with a recorded reset: the group and its ``until`` (UTC), or ``none``."""
    untils = agy_quota_untils(agy_quota_state())
    now = time.time()
    lines = []
    for group in sorted({*AGY_GROUPS, *untils}):
        until = untils.get(group, 0.0)
        shown = (
            f"{datetime.fromtimestamp(until, timezone.utc):%Y-%m-%d %H:%MZ}"
            if until > now
            else "none"
        )
        lines.append(f"{group}: until {shown}")
    return "\n".join(lines)


def reset_time(text: str, now: float) -> float | None:
    """The instant (epoch seconds) a usage limit's ``resets Nov 16, 6am (UTC)`` names: the first
    one after ``now``, so a date with no year rolls into the next year, and a time with no date
    (``resets 6:30pm (Europe/Warsaw)``) into the next day. ``None`` when ``text`` names none, or
    names a zone or date that does not exist."""
    match = RESETS.search(text)
    if not match:
        return None
    try:
        zone = ZoneInfo(match["zone"].strip())
    except (ValueError, ZoneInfoNotFoundError):
        return None
    hour = int(match["hour"]) % 12 + 12 * (match["half"].lower() == "pm")
    minute = int(match["minute"] or 0)
    today = datetime.fromtimestamp(now, zone)
    if match["month"]:
        if match["month"].lower() not in MONTHS:
            return None
        month, day = MONTHS.index(match["month"].lower()) + 1, int(match["day"])
        days = [(year, month, day) for year in (today.year, today.year + 1)]
    else:
        days = [(d.year, d.month, d.day) for d in (today, today + timedelta(days=1))]
    for year, month, day in days:
        try:
            at = datetime(year, month, day, hour, minute, tzinfo=zone).timestamp()
        except ValueError:  # Feb 30, or Feb 29 in a year without one
            continue
        if at > now:
            return at
    return None


# Default cooldown when a verifier harness refuses a start for a usage limit or login problem without naming a reset
# time (#3132).
HARNESS_UNAVAILABLE_DEFAULT_SECONDS = 3600.0


HARNESS_USAGE_LIMIT = re.compile(
    "|".join(
        (
            *USAGE_LIMIT_ERRORS,
            r"\bIndividual quota reached\b",
            r"\bquota\s+(?:exceeded|reached|exhausted|is out)\b",
            r"\binsufficient_quota\b",
            r"\brate[ _]limit",
        )
    ),
    re.IGNORECASE,
)


HARNESS_LOGIN_PATTERNS = (
    r"\bnot logged in\b",
    r"\bplease log ?in\b",
    r"\blogin required\b",
    r"\bneeds? login\b",
    r"\bno login\b",
    r"\bauth(?:entication)?[ _](?:failed|required|expired|error)\b",
    r"\bunauthenticated\b",
    r"\bunauthorized\b",
    r"\btoken expired\b",
    r"\bexpired token\b",
    r"\binvalid[ _]api[ _]key\b",
    r"\brefresh token\b.{0,40}?\b(?:invalid|expired|revoked)\b",
    r"\bsign in\b.{0,40}?\b(?:required|again|expired)\b",
)


HARNESS_LOGIN_ERRORS = re.compile("|".join(HARNESS_LOGIN_PATTERNS), re.IGNORECASE)


RELATIVE_RESET = re.compile(
    r"\b(?:resets?|try again)\s+in\s+((?:\d+\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\s*,?\s*)+)",
    re.IGNORECASE,
)


ISO_RESET = re.compile(
    r"\b(?:resets?(?:\s+at)?|until)\s+(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2}))",
    re.IGNORECASE,
)


_UNIT_SECONDS = {
    "d": 86400,
    "day": 86400,
    "days": 86400,
    "h": 3600,
    "hr": 3600,
    "hrs": 3600,
    "hour": 3600,
    "hours": 3600,
    "m": 60,
    "min": 60,
    "mins": 60,
    "minute": 60,
    "minutes": 60,
    "s": 1,
    "sec": 1,
    "secs": 1,
    "second": 1,
    "seconds": 1,
}


# A cloud vendor's daily allowance is spent (#5379): the record that cools its pool down, in the same file as the
# harness records. It needs the vendor's refusal of "today's allowance", or both a daily allowance, quota or limit
# and a word saying it ran out, so prose that only names a daily limit records nothing.
DAILY_QUOTA_REASON = "daily quota"
DAILY_QUOTA = re.compile(
    r"\bdaily(?![a-z])[\w\s()-]{0,60}?(?<![a-z])(?:allowance|quota|limit)(?![a-z])",
    re.IGNORECASE,
)
QUOTA_SPENT = re.compile(
    r"\b429\b|\bexhaust|\bexceeded\b|\breached\b|\bused up\b|\brun out\b|\bresource_exhausted\b"
    r"|\btoo many requests\b",
    re.IGNORECASE,
)


# claude.ai's refusal of a new cloud environment: "You've used today's allowance of remote agent environment time,
# so a new environment can't start right now."
TODAY_SPENT = re.compile(r"\bused(?: up)? today['\u2019]s allowance\b", re.IGNORECASE)


def daily_quota_reset(text: str, now: float) -> float | None:
    """When the daily-quota exhaustion in `text` ends, else None for text that reports none: the reset it names, or
    the next 00:00 UTC."""
    if not (TODAY_SPENT.search(text) or (DAILY_QUOTA.search(text) and QUOTA_SPENT.search(text))):
        return None
    # ponytail: a vendor that resets later is picked once more, fails and is recorded again; a per-pool reset
    # hour in the loop config if that costs too many starts
    return harness_reset_time(text, now) or (now // 86400 + 1) * 86400


def harness_availability_path() -> Path:
    """Where verifier harnesses found unavailable (a usage limit, a login refusal) are recorded, one file per host
    account, keyed by the loop config's harness (`codex`, `agy`, `claude`, `claude-cloud`) or cloud pool name."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / LOOP
    return cache / "verifier-harnesses.json"


def harness_availability_state() -> dict[str, Any]:
    """The recorded unavailable harnesses by name, or `{}` when absent or unreadable."""
    try:
        state = json.loads(harness_availability_path().read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def write_harness_availability(state: dict[str, Any]) -> None:
    """Replace the record file in one step, so a concurrent start never reads half of it. A write that fails is
    dropped: the next failed start records again."""
    path = harness_availability_path()
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(state))
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def record_harness_unavailable(
    harness: str,
    reason: str,
    reset: float | None = None,
    detail: str = "",
    now: float | None = None,
) -> float:
    """Record verifier `harness` as unavailable until `reset` (when given and in the future, else a default cooldown),
    never shortening an existing later hold. Returns the recorded `until` epoch."""
    now = time.time() if now is None else now
    has_reset = reset is not None and reset > now
    until = (
        float(reset)
        if has_reset and reset is not None
        else now + HARNESS_UNAVAILABLE_DEFAULT_SECONDS
    )
    state = harness_availability_state()
    prev = state.get(harness)
    if isinstance(prev, dict):
        try:
            prev_until = float(prev.get("until", 0.0))
        except (TypeError, ValueError):
            prev_until = 0.0
        # a live daily-quota cooldown stays one whatever is recorded over it, so its pool still fails over
        if prev_until > now and prev.get("reason") == DAILY_QUOTA_REASON:
            reason = DAILY_QUOTA_REASON
        if prev_until > until:
            until = prev_until
            has_reset = bool(prev.get("has_reset")) or has_reset
    state[harness] = {
        "reason": reason,
        "until": until,
        "has_reset": has_reset,
        "recorded_at": now,
        "detail": detail[:240],
    }
    write_harness_availability(state)
    return until


def clear_harness_unavailable(harness: str) -> None:
    """Drop any recorded unavailability for `harness` when the file exists and holds it."""
    state = harness_availability_state()
    if harness not in state:
        return
    del state[harness]
    write_harness_availability(state)


def agy_model_group(model: str | None) -> str:
    """The agy quota bucket (`AGY_GROUPS`) a start on `model` spends: `partner` for a model agy serves that is not a
    Gemini one, else `gemini` (agy's own default model is a Gemini one)."""
    return "partner" if model and not model.lower().startswith("gemini") else "gemini"


def harness_unavailable(
    harness: str, model: str | None = None, now: float | None = None
) -> dict[str, Any] | None:
    """The active unavailability record for `harness` at `now`, else None. For `agy`, also honours `agy-quota.json`'s
    bucket for `model` (agy_model_group)."""
    now = time.time() if now is None else now
    found: dict[str, Any] | None = None
    entry = harness_availability_state().get(harness)
    if isinstance(entry, dict):
        try:
            until = float(entry.get("until", 0.0))
        except (TypeError, ValueError):
            until = 0.0
        if until > now:
            found = {
                "reason": str(entry.get("reason") or "unavailable"),
                "until": until,
                "has_reset": bool(entry.get("has_reset")),
            }
    if (
        harness in ("agy", "agy-cloud")
        and (agy_until := agy_quota_until(now, agy_model_group(model))) is not None
        and (found is None or agy_until > float(found["until"]))
    ):
        found = {"reason": "usage limit", "until": agy_until, "has_reset": True}
    return found


def utc_minute(at: float) -> str:
    """Epoch seconds as `2026-01-31 14:05Z`."""
    return f"{datetime.fromtimestamp(at, timezone.utc):%Y-%m-%d %H:%MZ}"


def format_unavailable(entry: dict[str, Any]) -> str:
    """Short human-readable reason for an unavailability record (written into `Harnesses:` and stderr)."""
    reason = str(entry.get("reason") or "unavailable")
    until = entry.get("until")
    if isinstance(until, (int, float)) and until > 0:
        stamp = utc_minute(float(until))
        word = "resets" if entry.get("has_reset") else "until"
        return f"{reason}, {word} {stamp}"
    return reason


def try_again_at(text: str, now: float) -> float | None:
    """The instant (epoch seconds) of Codex's ``try again at Dec 19th, 2026 2:26 PM``, read in the host's local
    zone since the message names none; a missing year takes the first one that puts it after ``now``. ``None``
    when ``text`` has no such time, or it is not after ``now`` or not a real date."""
    match = TRY_AGAIN_AT.search(text)
    if not match or match["month"].lower() not in MONTHS:
        return None
    month, day = MONTHS.index(match["month"].lower()) + 1, int(match["day"])
    hour = int(match["hour"]) % 12 + 12 * (match["half"].lower() == "pm")
    if not 1 <= int(match["hour"]) <= 12:
        return None
    this_year = datetime.fromtimestamp(now).year  # noqa: DTZ006
    years = [int(match["year"])] if match["year"] else [this_year, this_year + 1]
    for year in years:
        try:
            # naive on purpose: the host's zone rules at the target date (a DST change between now and then) apply
            at = datetime(year, month, day, hour, int(match["minute"])).timestamp()  # noqa: DTZ001
        except ValueError:
            continue
        if at > now:
            return at
    return None


def harness_reset_time(text: str, now: float) -> float | None:
    """The provider reset instant (epoch seconds) named in `text`, else None."""
    if (at := reset_time(text, now)) is not None:
        return at
    if (at := try_again_at(text, now)) is not None:
        return at
    if (agy := agy_quota_reset(text, now)) is not None:
        return agy[0]
    if rel := RELATIVE_RESET.search(text):
        seconds = sum(
            int(n) * _UNIT_SECONDS[u.lower()]
            for n, u in re.findall(
                r"(\d+)\s*(days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)",
                rel[1],
                re.IGNORECASE,
            )
        )
        if seconds > 0:
            return now + seconds
    if iso := ISO_RESET.search(text):
        try:
            at = datetime.fromisoformat(iso[1].replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
        if at > now:
            return at
    return None


def classify_harness_failure(
    text: str, now: float | None = None
) -> tuple[str, float | None] | None:
    """If `text` is a usage-limit or login refusal, return `(reason, reset_epoch_or_None)`, else None."""
    if not text:
        return None
    now = time.time() if now is None else now
    if HARNESS_USAGE_LIMIT.search(text):
        return "usage limit", harness_reset_time(text, now)
    if HARNESS_LOGIN_ERRORS.search(text):
        return "login", harness_reset_time(text, now)
    return None


def harness_for(name: str | None) -> str:
    """The loop config's harness (`claude`, `claude-cloud`, `codex`, `agy`, `agy-cloud`) an agent, Omnigent harness
    or signature word names, else '' (a model family word such as `gemini` names no harness)."""
    if not name:
        return ""
    word = re.match(r"[^/,\s]*", name.strip())[0].lower()  # type: ignore[index]
    if (cloud := word.removeprefix("acp:")) in ("claude-cloud", "agy-cloud"):
        return cloud
    if word in ("cc", "claude", "claude-native", "claude-native-ui") or word.startswith("claude-"):
        return "claude"
    if word == "codex" or "codex" in word:
        return "codex"
    if word == "agy" or word.startswith("agy-") or "antigravity" in word:
        return "agy"
    return ""


def harness_family(harness: str, model: str | None = None) -> str:
    """The model family a verifier on `harness` running `model` belongs to: Claude Code's `claude`, Codex's `codex`,
    and agy's its model's (`gemini` for a `gemini-*` model or none, agy's default; else the model's own word)."""
    if harness in ("claude", "claude-cloud"):
        return "claude"
    if harness == "codex":
        return "codex"
    if agy_model_group(model) == "gemini":
        return "gemini"
    word = (model or "").lower()
    if word.startswith(("claude", "opus", "sonnet", "haiku")):
        return "claude"
    if word.startswith(("gpt", "codex")):
        return "codex"
    return "unknown"


def author_family(author: str | None) -> str:
    """The model family of an ``--author`` harness or signature (`agy/<model>/<effort>`), '' when it names no
    harness."""
    harness = harness_for(author)
    if not harness:
        return ""
    parts = str(author).strip().split("/")
    model = parts[1] if len(parts) > 1 and parts[1] != "?" else None
    return harness_family(harness, model)


class CloudPool(NamedTuple):
    """A vendor-generic cloud harness pool from `loop.yml`'s `cloud.pools.<name>`."""

    name: str
    agent: str
    harness_id: str
    soft_cap: int
    priority: int = 100
    weight: float = 1.0
    enabled: bool = True
    family: str = ""
    login: str = ""
    roles: tuple[str, ...] = ()
    model: str | None = None
    effort: str | None = None
    source: str = ""


class PoolSelection(NamedTuple):
    """The pool `select_cloud_pool` chose, its active session count, reason, all pool counts, and skipped reasons."""

    pool: CloudPool
    active: int
    reason: str
    counts: dict[str, int]
    skipped: dict[str, str]


def configured_cloud_pools(config: Any) -> list[CloudPool]:
    """Configured cloud pools from `loop_config.cloud_pools(config)`, in layer-merged config order."""
    if config is None:
        return []
    raw = LOOP_CONFIG.cloud_pools(config)
    return [
        CloudPool(
            name=p["name"],
            agent=p["agent"],
            harness_id=p["harness_id"],
            soft_cap=p["soft_cap"],
            priority=p["priority"],
            weight=p["weight"],
            enabled=p["enabled"],
            family=p["family"],
            login=p["login"],
            roles=tuple(p["roles"]),
            model=p["model"],
            effort=p["effort"],
            source=p["source"],
        )
        for p in raw.values()
    ]


def pool_family(pool: CloudPool, model: str | None = None) -> str:
    """Model family of `pool` running `model` (else its own), `'unknown'` where nothing says. A pool that runs a
    built-in harness takes that harness's family, so `family:` never relabels it (`'unknown'` where its name, agent
    and `harness_id` disagree). A third vendor's is its model's where the model names one, else its `family:`."""
    model = model or pool.model
    idents = (pool.harness_id.removeprefix("acp:"), pool.agent, pool.name)
    builtin = {
        harness_family(key, model)
        for key, ids in LOOP_CONFIG.HARNESS_IDS.items()
        if any(ident in ids for ident in idents)
    }
    if builtin:
        return builtin.pop() if len(builtin) == 1 else "unknown"
    named = harness_family("", model) if model else "unknown"
    return named if named != "unknown" else pool.family.strip().lower() or "unknown"


def normalize_cross_family(cross_family: str | bool | None) -> str:
    """Normalize a cross-family constraint to `'off'`, `'preferred'`, or `'required'`."""
    if isinstance(cross_family, bool):
        return "preferred" if cross_family else "off"
    word = str(cross_family or "off").strip().lower()
    return word if word in ("off", "preferred", "required") else "off"


def pool_cooldown(name: str, now: float | None = None) -> float | None:
    """When cloud pool `name`'s daily-quota cooldown ends, else None."""
    entry = harness_unavailable(name, now=now)
    if entry is None or entry["reason"] != DAILY_QUOTA_REASON:
        return None
    return float(entry["until"])


def record_pool_cooldown(
    pools: Sequence[CloudPool], names: Iterable[str], texts: Iterable[str]
) -> str:
    """Cool down the pool that one of `names` (an agent, harness or pool name) belongs to when one of `texts`
    reports its daily quota spent; returns the line saying so, '' when nothing was recorded."""
    words = {n for n in names if n}
    pool = next((p for p in pools if words & {p.name, p.agent, p.harness_id}), None)
    if pool is None:
        return ""
    now = time.time()
    for text in texts:
        if (reset := daily_quota_reset(text, now)) is not None:
            until = record_harness_unavailable(
                pool.name, DAILY_QUOTA_REASON, reset=reset, detail=text, now=now
            )
            return (
                f"cloud pool {pool.name!r} is cooling down until {utc_minute(until)} (daily quota)"
            )
    return ""


def cooldown_report() -> str:
    """Each live daily-quota cooldown, one per line."""
    found = [
        f"{name}: cooling down until {utc_minute(until)}"
        for name in sorted(harness_availability_state())
        if (until := pool_cooldown(name)) is not None
    ]
    return "\n".join(found) or "no cloud pool is cooling down"


def select_cloud_pool(
    pools: Sequence[CloudPool],
    counts: Mapping[str, int],
    *,
    role: str = "",
    preferred: str | None = None,
    explicit: str | None = None,
    spillover_only: bool = False,
    author: str | None = None,
    cross_family: str | bool = "off",
    refusal: Callable[[CloudPool], str] | None = None,
    can_run: Callable[[CloudPool], str] | None = None,
    model: str | None = None,
    cooling: Callable[[CloudPool], float | None] = lambda pool: pool_cooldown(pool.name),
) -> PoolSelection:
    """Select an eligible cloud pool using vendor-generic load balancing.

    - `explicit`: strict override naming a pool (`name` or `agent`); validates enabled/refusal/required-cross-family
      and never spills over.
    - `spillover_only=True` with `preferred`: keeps `preferred` while it is eligible and strictly under `soft_cap`
      (`active < soft_cap`); spills over to the least-loaded eligible under-cap pool once `preferred` hits `soft_cap`.
    - Otherwise (automatic balancing): selects the least-loaded eligible pool under `soft_cap`, ranking by
      `(same_family_penalty, over_cap, active / (soft_cap * weight), priority, active, index)`.
    - A pool `cooling` returns a time for (its daily quota is spent) is skipped, a `preferred` one too, so the
      start fails over; with no pool left, the `Fail` lists each cooldown's end. `explicit` ignores cooldowns.
    - `cross_family`:
      - `'required'`: excludes pools whose model family matches `author` (or is unknown); fails if none remain.
      - `'preferred'`: ranks cross-family pools ahead of same-family pools, falling back only if none is eligible.
      - `'off'`: no family constraint."""
    mode = normalize_cross_family(cross_family)
    author_fam = author_family(author) if author else ""
    all_counts = {p.name: max(0, int(counts.get(p.name, 0))) for p in pools}

    if explicit:
        found = next((p for p in pools if explicit in (p.name, p.agent, p.harness_id)), None)
        if found is None:
            raise Fail(f"unknown cloud pool {explicit!r}")
        if not found.enabled:
            raise Fail(f"cloud pool {found.name!r} is disabled (`enabled: false`)")
        if refusal is not None and (why := refusal(found)):
            raise Fail(why)
        if mode == "required" and author_fam:
            fam = pool_family(found, model)
            if fam in ("", "unknown", author_fam):
                raise Fail(
                    f"cloud pool {found.name!r} ({fam or 'unknown'}) cannot satisfy cross_family: required"
                    f" against {author} ({author_fam})"
                )
        return PoolSelection(
            found, all_counts.get(found.name, 0), "explicit override", all_counts, {}
        )

    eligible: list[tuple[int, CloudPool]] = []
    skipped: dict[str, str] = {}
    cooled: dict[str, str] = {}
    for idx, pool in enumerate(pools):
        if not pool.enabled:
            skipped[pool.name] = "disabled"
            continue
        if role and pool.roles and role not in pool.roles:
            skipped[pool.name] = f"role {role} not allowed"
            continue
        if refusal is not None and (why := refusal(pool)):
            skipped[pool.name] = why
            continue
        if (until := cooling(pool)) is not None:
            cooled[pool.name] = utc_minute(until)
            skipped[pool.name] = f"cooling down until {cooled[pool.name]}"
            continue
        if can_run is not None and (why := can_run(pool)):
            skipped[pool.name] = why
            continue
        if mode == "required" and author_fam:
            fam = pool_family(pool, model)
            if fam in ("", "unknown"):
                skipped[pool.name] = "unknown model family (cross_family: required)"
                continue
            if fam == author_fam:
                skipped[pool.name] = f"same family as author ({author_fam})"
                continue
        eligible.append((idx, pool))

    if spillover_only and preferred:
        pref_pool_cfg = next(
            (p for p in pools if preferred in (p.name, p.agent, p.harness_id)),
            None,
        )
        if (
            pref_pool_cfg is not None
            and pref_pool_cfg.name in skipped
            and pref_pool_cfg.name not in cooled
        ):
            why = skipped[pref_pool_cfg.name]
            if why == "disabled":
                where = f" in {pref_pool_cfg.source}" if pref_pool_cfg.source else ""
                raise Fail(
                    f"cloud pool {pref_pool_cfg.name!r} is disabled (`enabled: false`{where})"
                )
            raise Fail(f"cloud pool {pref_pool_cfg.name!r} cannot run: {why}")

    if not eligible and cooled:
        ends = ", ".join(f"{name} until {at}" for name, at in cooled.items())
        others = ", ".join(f"{n} ({why})" for n, why in skipped.items() if n not in cooled)
        raise Fail(
            f"every usable cloud pool is cooling down on its daily quota: {ends}"
            + (f"; also skipped: {others}" if others else "")
            + ". Retry after the earliest, or clear with `omnigent_agent.py pool-cooldown clear [pool]`"
        )
    if not eligible:
        details = ", ".join(f"{name} ({why})" for name, why in skipped.items()) or "none configured"
        raise Fail(f"no eligible cloud pool is available: {details}")

    if spillover_only and preferred:
        pref_match = next(
            ((idx, p) for idx, p in eligible if preferred in (p.name, p.agent, p.harness_id)),
            None,
        )
        if pref_match is not None:
            _, pref_pool = pref_match
            pref_active = all_counts[pref_pool.name]
            pref_same_fam = (
                mode == "preferred"
                and bool(author_fam)
                and pool_family(pref_pool, model) in ("", "unknown", author_fam)
            )
            has_cross = any(
                pool_family(p, model) not in ("", "unknown", author_fam) for _, p in eligible
            )
            if pref_active < pref_pool.soft_cap and not (pref_same_fam and has_cross):
                return PoolSelection(
                    pref_pool,
                    pref_active,
                    f"selected {pref_pool.name} ({pref_active}/{pref_pool.soft_cap})",
                    all_counts,
                    skipped,
                )

    def rank_key(item: tuple[int, CloudPool]) -> tuple[bool, bool, float, int, int, int]:
        idx, p = item
        active = all_counts[p.name]
        over_cap = active >= p.soft_cap
        load_ratio = active / (p.soft_cap * p.weight)
        same_fam = (
            mode == "preferred"
            and bool(author_fam)
            and pool_family(p, model) in ("", "unknown", author_fam)
        )
        return (same_fam, over_cap, load_ratio, p.priority, active, idx)

    _, chosen = min(eligible, key=rank_key)
    chosen_active = all_counts[chosen.name]
    pref_pool = next(
        (p for p in pools if preferred and preferred in (p.name, p.agent, p.harness_id)), None
    )
    if pref_pool is not None and pref_pool.name in cooled:
        why = (
            f"failover from {pref_pool.name} (cooling down until {cooled[pref_pool.name]})"
            f" -> {chosen.name} ({chosen_active}/{chosen.soft_cap})"
        )
    elif pref_pool is not None and chosen.name != pref_pool.name:
        pref_active = all_counts[pref_pool.name]
        if pref_active >= pref_pool.soft_cap:
            why = (
                f"spillover from {pref_pool.name} ({pref_active}/{pref_pool.soft_cap})"
                f" -> {chosen.name} ({chosen_active}/{chosen.soft_cap})"
            )
        else:
            why = (
                f"balanced from {pref_pool.name} ({pref_active}/{pref_pool.soft_cap})"
                f" -> {chosen.name} ({chosen_active}/{chosen.soft_cap})"
            )
    else:
        why = f"selected {chosen.name} ({chosen_active}/{chosen.soft_cap})"
    return PoolSelection(chosen, chosen_active, why, all_counts, skipped)


def role_candidates(
    resolved: dict[str, tuple[Any, str]], allowed: list[str] | None = None
) -> list[dict[str, Any]]:
    """A role's candidates in the loop config's order, each `{harness, model, effort, source}`: `agents.<role>`'s
    harness with its model and effort, then each `fallback` entry with its own, so a model only ever runs on the
    harness its entry names. With no harness set, the `allowed` harnesses (`loop_config.allowed_harnesses`) in order,
    the first taking any model and effort the config sets and the others their harness's own."""
    harness, source = resolved["harness"]
    model, effort = resolved["model"][0], resolved["effort"][0]
    found: list[dict[str, Any]] = []
    if harness:
        found.append({"harness": harness, "model": model, "effort": effort, "source": source})
        for entry in resolved["fallback"][0] or []:
            if isinstance(entry, dict) and entry.get("harness"):
                found.append(
                    {
                        "harness": entry["harness"],
                        "model": entry.get("model"),
                        "effort": entry.get("effort"),
                        "source": f"{resolved['fallback'][1]} fallback",
                    }
                )
    else:
        for n, name in enumerate(allowed or []):
            first = n == 0
            found.append(
                {
                    "harness": name,
                    "model": model if first else None,
                    "effort": effort if first else None,
                    "source": resolved["model"][1] if first and model else "default",
                }
            )
    return found


def candidate_name(candidate: dict[str, Any]) -> str:
    """A candidate as the `Harnesses:` record names it: `<harness>`, or `<harness>/<model>` where a model is set."""
    model = candidate.get("model")
    return f"{candidate['harness']}/{model}" if model else str(candidate["harness"])


def select_harness(
    candidates: list[dict[str, Any]],
    requested: str | None = None,
    author: str | None = None,
    now: float | None = None,
    can_run: Callable[[str], str] | None = None,
    model: str | None = None,
    cross_family: bool | str = False,
    refusal: Callable[[str], str] | None = None,
    cloud_pools: Sequence[CloudPool] = (),
    pool_counts: Mapping[str, int] | None = None,
    role: str = "verifier",
) -> tuple[dict[str, Any], list[tuple[dict[str, Any], str, str]]]:
    """Pick the `role` candidate for this start, and each candidate's state at it.

    Returns `(chosen, states)`, `states` holding `(candidate, state, reason)` for every candidate in order, state
    `selected`, `available` or `unavailable`:
    - `requested` (a `--harness` flag, or the positional agent's harness where not Codex's) is the one candidate run:
      its own entry, else the first fallback entry on that harness, else that harness on its own model (added to the
      record), on `model` (a `--model` flag) where given, so its availability is the model's that runs (agy's quota
      bucket); recorded unavailable at `now` is a `Fail` naming the reason, and so is one of the author's own or an unknown family under `required`. The others keep their states, so the gate
      still sees an other-family candidate that was available.
    - Otherwise walks `candidates` in order (with `cross_family`, `preferred` tries other-family ones before the
      `author`'s own family, and `required` excludes same-family ones), skipping one recorded unavailable at `now`
      (a usage limit, a login refusal, agy's quota bucket for its model), or that `can_run(harness)` says can't run
      here (e.g. no agy on this host: recorded `available (skipped: <why>)`, since another host could run it, so the
      gate's `when_unavailable` is never weakened). When `cloud_pools` and `pool_counts` are provided, eligible cloud
      pool candidates are load-balanced by `(over_cap, active / (soft_cap * weight), priority, active)` and enabled
      verifier pools not yet listed in `candidates` are appended as spillover candidates. None left is a `Fail` naming
      every candidate's reason.
    A candidate `refusal(harness)` names a reason against (outside `harnesses:`) is skipped with one line, and a
    `requested` one refused with that reason.
    A candidate's model is only ever its own entry's: never another harness's."""
    now = time.time() if now is None else now
    cf_mode = normalize_cross_family(cross_family)
    pool_by_name = {p.name: p for p in cloud_pools}
    if not requested and cloud_pools and pool_counts is not None:
        listed = {c["harness"] for c in candidates}
        extras = [
            {
                "harness": p.name,
                "model": p.model,
                "effort": p.effort,
                "source": p.source or "cloud.pools",
            }
            for p in cloud_pools
            if p.enabled and (not p.roles or role in p.roles) and p.name not in listed
        ]
        if extras:
            candidates = [*candidates, *extras]
    asked: int | None = None
    if requested:
        asked = next((i for i, c in enumerate(candidates) if c["harness"] == requested), None)
        if asked is None:
            pool_meta = pool_by_name.get(requested)
            candidates = [
                *candidates,
                {
                    "harness": requested,
                    "model": pool_meta.model if pool_meta else None,
                    "effort": pool_meta.effort if pool_meta else None,
                    "source": "flag",
                },
            ]
            asked = len(candidates) - 1
        if model:
            candidates = [*candidates]
            candidates[asked] = {**candidates[asked], "model": model}
    if requested and refusal is not None and (why := refusal(requested)):
        raise Fail(why)
    states: list[tuple[dict[str, Any], str, str]] = []
    for c in candidates:
        pool_meta = pool_by_name.get(c["harness"])
        if pool_meta is not None and not pool_meta.enabled:
            states.append((c, "unavailable", "pool disabled"))
        elif pool_meta is not None and pool_meta.roles and role not in pool_meta.roles:
            states.append((c, "unavailable", f"role {role} not allowed"))
        elif refusal is not None and refusal(c["harness"]):
            print(f"{role} harness {c['harness']} skipped: not in `harnesses:`", file=sys.stderr)
            states.append((c, "unavailable", "not in harnesses"))
        elif (unavail := harness_unavailable(c["harness"], c["model"], now)) is not None:
            states.append((c, "unavailable", format_unavailable(unavail)))
        else:
            states.append((c, "available", ""))
    own_family = author_family(author)

    def candidate_family(c: dict[str, Any]) -> str:
        pool_meta = pool_by_name.get(c["harness"])
        if pool_meta is not None:
            return pool_family(pool_meta, c.get("model"))
        return harness_family(c["harness"], c.get("model"))

    if asked is not None:
        c, state, reason = states[asked]
        if state == "unavailable":
            if requested in ("agy", "agy-cloud") and (
                agy_until := agy_quota_until(now, agy_model_group(c["model"]))
            ):
                raise Fail(
                    f"--harness {requested}: Antigravity's quota is out until"
                    f" {datetime.fromtimestamp(agy_until, timezone.utc):%Y-%m-%d %H:%MZ} (a recorded banner);"
                    " start the verifier on Codex (--harness codex) until then"
                )
            raise Fail(f"{role} harness {requested!r} is unavailable ({reason})")
        family = candidate_family(c)
        if cf_mode == "required" and own_family and family in ("", "unknown", own_family):
            raise Fail(
                f"--harness {requested} ({family or 'unknown'}) can't verify {author}-written code under"
                " `cross_family: required`: name a harness of another family"
            )
        states[asked] = (c, "selected", "")
        return c, states
    first_cloud = next(
        (idx for idx, (c, _, _) in enumerate(states) if c["harness"] in pool_by_name), len(states)
    )

    def candidate_rank(i: int) -> tuple[bool, int, bool, float, int, int, int]:
        c = states[i][0]
        fam = candidate_family(c)
        same_fam = (
            cf_mode == "preferred" and bool(own_family) and fam in ("", "unknown", own_family)
        )
        pool_meta = pool_by_name.get(c["harness"])
        if pool_meta is not None and pool_counts is not None:
            active = max(0, int(pool_counts.get(pool_meta.name, 0)))
            over_cap = active >= pool_meta.soft_cap
            load_ratio = active / (pool_meta.soft_cap * pool_meta.weight)
            group = 0 if first_cloud == 0 else 1
            return (same_fam, group, over_cap, load_ratio, pool_meta.priority, active, i)
        group = 0 if i < first_cloud else (1 if first_cloud == 0 else 2)
        return (same_fam, group, False, 0.0, 100, 0, i)

    if pool_counts is not None and pool_by_name:
        order = sorted(range(len(states)), key=candidate_rank)
    else:
        order = sorted(
            range(len(states)),
            key=lambda i: (
                cf_mode == "preferred"
                and bool(own_family)
                and candidate_family(states[i][0]) == own_family
            ),
        )
    chosen: int | None = None
    for i in order:
        c, state, reason = states[i]
        if state != "available" or reason:
            continue
        if cf_mode == "required" and own_family:
            fam = candidate_family(c)
            if fam in ("", "unknown", own_family):
                states[i] = (c, "available", f"skipped: same family as author ({own_family})")
                continue
        if can_run is not None and (why := can_run(c["harness"])):
            # skipped here, yet another host could run it: recorded available, so the gate is never weakened
            states[i] = (c, "available", f"skipped: {why}")
            continue
        chosen = i
        break
    if chosen is None:
        reasons = [  # one `harnesses:` leaves out says which file to edit; the recorded line keeps its short reason
            f"{candidate_name(c)} ({(refusal and refusal(c['harness'])) or reason or state})"
            for c, state, reason in states
        ]
        raise Fail(f"no {role} harness is available: {', '.join(reasons) or 'none configured'}")
    states[chosen] = (states[chosen][0], "selected", "")
    return states[chosen][0], states


def harness_record(states: list[tuple[dict[str, Any], str, str]], model: str | None = None) -> str:
    """The `Harnesses: ...` line recording each candidate's state at verifier start, the selected one named with
    `model` (what the start runs, where it differs from its entry's) so the gate reads its model family. A candidate
    named twice (a repeated entry, or the selected one's run model naming another) is recorded once, as selected where
    either is, since the gate refuses a duplicate."""
    entries: dict[str, str] = {}
    for c, state, reason in states:
        name = candidate_name({**c, "model": model or c["model"]} if state == "selected" else c)
        if name not in entries or state == "selected":
            entries[name] = f"{name}={state} ({reason})" if reason else f"{name}={state}"
    return "Harnesses: " + "; ".join(entries.values())


class Choice(NamedTuple):
    """What an agent starts on, the same whichever backend runs it."""

    name: str  # the candidate as the config names it: a loop.yml harness or a cloud pool
    harness: str  # whose login it runs on, as `harnesses:` names it; a third vendor's pool is its own name
    mode: str  # `cloud` for a session in a cloud VM, else ''
    model: str | None  # None: the harness's own config decides
    effort: str | None
    source: str  # where the harness was read: `flag`, a layer of the config, `default`
    record: str = ""  # a verifier's `Harnesses:` line
    same_family: bool = False  # it is of the author's own model family
    pool: CloudPool | None = None
    note: str = ""  # why this cloud pool, and the flags left behind with another harness
    own_entry: bool = True  # the role's own entry, not a fallback, another pool or a flag's harness


def login_of(name: str) -> str:
    """The `harnesses:` name whose login the harness ``name`` runs on, itself where none does."""
    bare = name.removeprefix("acp:")
    return next((n for n, ids in LOOP_CONFIG.HARNESS_IDS.items() if bare in ids), name)


def policy_of(workspace: str | Path | None) -> dict[str, Any] | None:
    """The repo's `.gatekeeper.yml` from origin's base branch, which may ask a verifier of another family; None where
    it can't be read (another host's checkout), since the merge check applies it again."""
    with contextlib.suppress(Exception):
        return LOOP_CONFIG.load_gatekeeper(workspace)[0]
    return None


def choose(
    config: Any,
    role: str,
    job: Callable[[], dict[str, str | None]],
    flags: Mapping[str, str | None],
    probe: Callable[[str], str],
    *,
    author: str | None = None,
    policy: dict[str, Any] | None = None,
    refusal: Callable[[str], str] | None = None,
    allowed: list[str] | None = None,
    counts: Callable[[Sequence[CloudPool]], Mapping[str, int]] = lambda pools: {},
    keep: str = "",
    sessions: bool = True,
    env: Mapping[str, str] | None = None,
) -> Choice:
    """The harness, model and effort ``role`` starts on, the one choice for every role and backend.

    ``flags``: `harness`, `model` and `effort`, each beating the config. ``job``: what a `by_size` or `by_risk` entry
    matches (job_attributes). ``probe``: why the backend can't run a candidate here, else ''; ``counts``: the sessions
    each cloud pool runs now. ``author``: the signature of who wrote what a verifier reads, and ``policy`` the repo's
    policy, which may ask for another family. ``refusal``: `harnesses:`' answer on a harness id, and ``allowed``: its
    list, each the config's own unless a start must satisfy another checkout's too. ``keep``: the cloud pool a named agent is, kept while it is under its cap. ``sessions``: the
    backend can start cloud sessions, so a pool it can't run now is busy or down; without them it never can. ``env``
    names the invoking harness (from_env.py). Nothing left to run is a ``Fail`` with every candidate's reason."""
    pools = configured_cloud_pools(config)
    by_name = {pool.name: pool for pool in pools}
    asked = flags.get("harness") or ""
    asked = next((p.name for p in pools if asked in (p.name, p.agent, p.harness_id)), asked)
    model, effort = flags.get("model"), flags.get("effort")
    got = LOOP_CONFIG.resolve(config, role, job)
    configured = got["harness"][0] or ""

    def refused(name: str) -> str:
        # a pool is judged by the ACP id it runs, which its name need not be
        ident = by_name[name].harness_id if name in by_name else name
        return refusal(ident) if refusal else LOOP_CONFIG.harness_refusal(config, ident, env)

    if allowed is None:
        allowed, _ = LOOP_CONFIG.allowed_harnesses(config, env)
    if not allowed and all(refused(pool.name) for pool in pools):  # nothing may be chosen
        raise Fail(refused(asked or configured or "claude"))
    # `cloud.worker: none` keeps this checkout's code off the cloud, whoever would run there
    worker, worker_source = config.value("cloud", "worker")
    host_only = str(worker or "").strip().lower() == "none"

    def cloudy(name: str) -> bool:
        return name in by_name or name in ("claude-cloud", "agy-cloud")

    def host_kept(name: str) -> str:
        return (
            f"--harness {name}: {worker_source} sets `cloud.worker: none`, so no cloud VM takes this checkout's code:"
            " pick a host harness"
        )

    def can_run(name: str) -> str:
        return "cloud.worker: none" if host_only and cloudy(name) else probe(name)

    def made(name: str, model: str | None, effort: str | None, source: str, **more: Any) -> Choice:
        pool = by_name.get(name)
        family = pool_family(pool, model) if pool else harness_family(login_of(name), model)
        return Choice(
            name,
            login_of(pool.harness_id if pool else name),
            "cloud" if cloudy(name) else "",
            model,
            effort,
            source,
            same_family=bool(author) and family == author_family(author),
            pool=pool,
            **more,
        )

    if role != "verifier" and asked in by_name:
        pool = select_cloud_pool(
            pools, {}, role=role, explicit=asked, refusal=lambda pool: refused(pool.name)
        ).pool
        if host_only:
            raise Fail(host_kept(pool.name))
        own = pool.name == configured
        return made(pool.name, model or pool.model, effort or pool.effort, "flag", own_entry=own)
    # a pool this developer or this backend can never use is no reason to refuse the harness in use (#5011)
    usable = [
        pool
        for pool in pools
        if not host_only
        and (not pool.roles or not role or role in pool.roles)
        and not refused(pool.name)
        and (sessions or not probe(pool.name))
    ]
    if (
        role != "verifier"
        and not asked
        and pools
        and (keep or usable and (not configured or configured in by_name))
    ):
        preferred = keep or configured

        def pool_can_run(pool: CloudPool) -> str:
            if host_only:
                return "cloud.worker: none"
            runs = model if pool.name == preferred and model else pool.model
            if (out := harness_unavailable(pool.name, runs)) is not None:
                return format_unavailable(out)
            return probe(pool.name)

        found = select_cloud_pool(
            pools,
            counts(pools),
            role=role,
            preferred=preferred or None,
            spillover_only=bool(keep),
            refusal=lambda pool: refused(pool.name),
            can_run=pool_can_run,
            model=model,
        )
        pool = found.pool
        if pool.name == preferred:
            runs, level = model or got["model"][0], effort or got["effort"][0]
            return made(pool.name, runs, level, pool.source or got["harness"][1], note=found.reason)
        # another pool's ids don't run there
        dropped = [
            f"{flag} {given}"
            for flag, given, own in (
                ("--model", model, pool.model),
                ("--effort", effort, pool.effort),
            )
            if given and given != own
        ]
        note = found.reason + (f"; dropped {', '.join(dropped)}" if dropped else "")
        source = pool.source or "cloud.pools"
        return made(pool.name, pool.model, pool.effort, source, note=note, own_entry=False)

    mode = "off"
    if role == "verifier":
        mode = LOOP_CONFIG.verifier_cross_family_mode(config, policy)
        if mode == "preferred" and not configured and not pools:
            mode = "off"
        if mode == "required" and author and author_family(author) in ("", "unknown"):
            raise Fail(
                f"--author {author} names no model family, so `cross_family: required` can't be kept: give the"
                " author's harness or signature (<harness>/<model>/<effort>)"
            )
    own = LOOP_CONFIG.invoking_harness(env)
    # the list permits; only a verifier prefers its order (#5009)
    if role != "verifier" and own in allowed:
        allowed = [own, *(name for name in allowed if name != own)]
    candidates = role_candidates(got, allowed)
    pick, states = select_harness(
        candidates,
        asked or None,
        author=author,
        can_run=can_run,
        model=model,
        cross_family=mode,
        refusal=refused,
        cloud_pools=pools,
        pool_counts=counts(pools) if pools and not asked else None,
        role=role or "agent",
    )
    name = pick["harness"]
    if host_only and cloudy(name):  # a requested harness skips `can_run`
        raise Fail(host_kept(name))
    note = ""
    if role != "verifier" and not asked and login_of(name) != login_of(candidates[0]["harness"]):
        # the flags were given for the first harness: another vendor's CLI doesn't run its ids
        given = [f"--{key} {flags[key]}" for key in ("model", "effort") if flags.get(key)]
        note = f"dropped {', '.join(given)}, given for {candidates[0]['harness']}" if given else ""
        model = effort = None
    runs = model or pick["model"]
    return made(
        name,
        runs,
        effort or pick["effort"],
        "flag" if asked else pick["source"],
        record=harness_record(states, runs) if role == "verifier" else "",
        own_entry=bool(candidates) and pick["harness"] == candidates[0]["harness"],
        note=note,
    )


SIZES = ("XS", "S", "M", "L", "XL")


RISKS = ("low", "medium", "high", "critical")


def brief_issue_labels(
    brief: str,
    workspace: str,
    local: bool,
    gh: Callable[..., str] = gh,
    slug_of: Callable[[Path | None], str] = repo_slug,
) -> list[str]:
    """The label names of the issues `brief` names (`#N` or an issue URL); one that can't be read says nothing."""
    names: list[str] = []
    refs = re.findall(r"github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)|(?<![\w/])#(\d+)", brief)
    for repo, number, bare in dict.fromkeys(refs):
        try:
            slug = repo or slug_of(Path(workspace) if local and workspace else None)
            names += gh(
                "api", f"repos/{slug}/issues/{number or bare}", "--jq", ".labels[].name"
            ).splitlines()
        except Fail as e:
            print(
                f"issue {number or bare} unread, so it says nothing of the job: {e}",
                file=sys.stderr,
            )
    return names


def job_attributes(
    role: str,
    brief: str,
    workspace: str,
    local: bool,
    pr: int | None,
    gh: Callable[..., str] = gh,
    slug_of: Callable[[Path | None], str] = repo_slug,
) -> dict[str, str | None]:
    """What a `by_<key>` entry matches on: a lead's `size` (the largest size label on the issues its brief names), a
    worker's `risk` (the highest risk label on them) and a verifier's `risk` (`check rerun`'s rating of its PR, so a
    PR the gate rates high never gets the low entry). None where nothing says, which matches no entry."""
    if role == "verifier":
        # the `gatekeeper` skill's rating of the PR, the merge gate's own; unrated where that skill isn't installed
        folder = installed("gatekeeper")
        if folder is None or not pr or not local:
            return {"risk": None}
        # `check rerun` rates the PR in the workspace's own repository and writes nothing (`check merge` flags it)
        cmd = [
            "uv",
            "run",
            "-q",
            "--script",
            str(folder / "gatekeeper.py"),
            "check",
            "rerun",
            str(pr),
        ]
        try:
            done = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=120,
                check=False,
                cwd=checkout_root(workspace) or workspace,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {"risk": None}
        found = re.search(
            rf"^PR #{pr}: rerun: .*\(rated ({'|'.join(RISKS)})\)", done.stdout, re.MULTILINE
        )
        return {"risk": found[1] if found else None}
    if role not in ("lead", "worker"):
        return {}
    names = brief_issue_labels(brief, workspace, local, gh, slug_of)
    if role == "lead":
        sizes = [n[5:] for n in names if n[5:] in SIZES and n.startswith("size:")]
        return {"size": max(sizes, key=SIZES.index) if sizes else None}
    risks = [n[5:] for n in names if n[5:] in RISKS and n.startswith("risk:")]
    return {"risk": max(risks, key=RISKS.index) if risks else None}


def checkout_root(workspace: str) -> str:
    """The root of ``workspace``'s checkout, else empty."""
    return subprocess.run(
        ["git", "-C", workspace, "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,  # no checkout: no project files
    ).stdout.strip()
