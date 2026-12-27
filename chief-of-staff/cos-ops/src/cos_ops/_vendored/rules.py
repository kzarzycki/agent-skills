#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Typed rule ledger (`rules.yml`) with read-time expiry and mechanical pruning.

Manages standing rules across a coordinator root (`<home>/rules.yml`) and optional
project-scoped ledgers (`<home>/projects/<scope>/rules.yml`), inherited at read time
rather than copy-pasted across boards.

    uv run rules.py check [--home <dir>] [--now <iso>] [--max-ttl-days <n>] [--json]
    uv run rules.py active --scope <scope> [--home <dir>] [--now <iso>] [--json]
    uv run rules.py prune [--home <dir>] [--dry-run] [--now <iso>] [--archive <path>]
                          [--no-forge] [--stale-days <n>] [--board <path>] [--json]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import cos_values

try:
    import yaml
except ImportError:
    sys.exit(
        f"{Path(sys.argv[0]).name} needs PyYAML: run it with `uv run {sys.argv[0]}`, which installs it"
    )

FILE_NAME = "rules.yml"
VALID_KINDS = ("permanent", "temporary", "workaround")
MAX_TEMPORARY_TTL_DAYS = 14
DEFAULT_STALE_PERMANENT_DAYS = 60

ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
GH_REF_RE = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")
ISO_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
EMBEDDED_DATE_RE = re.compile(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)")

ALLOWED_KEYS = frozenset(
    {
        "id",
        "scope",
        "kind",
        "rule",
        "source",
        "expires",
        "until_closed",
        "supersedes",
        "confirmed_at",
        "ttl_override",
    }
)

BOARD_RULES_SECTION_RE = re.compile(
    r"^##\s+(?:Standing decisions|Standing rules|Rules)[^\n]*\n(.*?)(?=^##\s+|\Z)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)
BOARD_BULLET_RE = re.compile(r"^\s*[-*]\s+(.+?)\s*$")
RULES_POINTER_RE = re.compile(r"\brules\.yml\b|\brules\.py\b", re.IGNORECASE)

ForgeChecker = Callable[[str], str | None]


def _utc_now(now: dt.datetime | str | None = None) -> dt.datetime:
    if now is None:
        return dt.datetime.now(dt.UTC)
    if isinstance(now, dt.datetime):
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware UTC")
        return now.astimezone(dt.UTC)
    parsed = parse_utc_timestamp(now)
    if parsed is None:
        raise ValueError(f"invalid --now timestamp: {now!r}")
    return parsed


def parse_utc_timestamp(value: Any, *, end_of_day_for_date: bool = False) -> dt.datetime | None:
    """Parse a UTC ISO-8601 timestamp or YYYY-MM-DD date into a timezone-aware UTC datetime.

    Naive datetimes with a time component (missing timezone / 'Z') are rejected.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return None
        return value.astimezone(dt.UTC)
    if isinstance(value, dt.date):
        if end_of_day_for_date:
            return dt.datetime(value.year, value.month, value.day, 23, 59, 59, tzinfo=dt.UTC)
        return dt.datetime(value.year, value.month, value.day, 0, 0, 0, tzinfo=dt.UTC)
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if ISO_DATE_ONLY_RE.match(raw):
        try:
            d = dt.date.fromisoformat(raw)
        except ValueError:
            return None
        return parse_utc_timestamp(d, end_of_day_for_date=end_of_day_for_date)
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(dt.UTC)


def parse_utc_date(value: Any) -> dt.date | None:
    """Parse a date or UTC ISO-8601 timestamp into a UTC ``datetime.date``."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return None
        return value.astimezone(dt.UTC).date()
    if isinstance(value, dt.date):
        return value
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if ISO_DATE_ONLY_RE.match(raw):
        try:
            return dt.date.fromisoformat(raw)
        except ValueError:
            return None
    ts = parse_utc_timestamp(raw)
    return ts.date() if ts is not None else None


def extract_source_date(source: str) -> dt.date | None:
    """Extract the first YYYY-MM-DD date from a ``source`` provenance string, if any."""
    m = EMBEDDED_DATE_RE.search(source)
    if not m:
        return None
    try:
        return dt.date.fromisoformat(m.group(1))
    except ValueError:
        return None


def _iso_z(ts: dt.datetime) -> str:
    return ts.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def discover_rule_files(home: Path) -> list[tuple[Path, str | None]]:
    """Return ``[(path, expected_scope), ...]`` for root + ``projects/*/rules.yml``."""
    root = home.resolve()
    found: list[tuple[Path, str | None]] = []
    root_file = root / FILE_NAME
    if root_file.is_file():
        found.append((root_file, None))
    projects_dir = root / "projects"
    if projects_dir.is_dir():
        for candidate in sorted(projects_dir.glob(f"*/{FILE_NAME}")):
            if candidate.is_file():
                found.append((candidate, candidate.parent.name))
    return found


def has_rules(home: Path) -> bool:
    """Return True when at least one ``rules.yml`` exists under *home*."""
    return bool(discover_rule_files(home))


def _load_yaml_entries(path: Path) -> tuple[list[Any], str, dict[str, Any] | None]:
    """Load raw rule entries from *path*.

    Returns ``(entries, container_kind, wrapper_dict_or_None)`` where ``container_kind``
    is ``"dict"`` (``rules: [...]``) or ``"list"`` (bare YAML list).
    """
    raw_text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw_text)
    if data is None:
        return [], "dict", {"rules": []}
    if isinstance(data, list):
        return data, "list", None
    if isinstance(data, dict):
        rules = data.get("rules")
        if rules is None:
            return [], "dict", dict(data)
        if not isinstance(rules, list):
            raise TypeError(f"{path}: 'rules' must be a list")
        return rules, "dict", dict(data)
    raise TypeError(f"{path}: expected a mapping with 'rules:' or a YAML list")


def _atomic_write_yaml(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    text = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def validate_rule(
    raw: Any,
    *,
    idx: int,
    file_label: str = FILE_NAME,
    expected_scope: str | None = None,
    now: dt.datetime | None = None,
    max_ttl_days: int = MAX_TEMPORARY_TTL_DAYS,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate and normalize one rule entry. Returns ``(normalized_or_None, errors)``."""
    loc = f"{file_label}:rules[{idx}]"
    if not isinstance(raw, dict):
        return None, [f"{loc}: must be a mapping"]

    errors: list[str] = []
    rid = raw.get("id")
    if not isinstance(rid, str) or not ID_RE.match(rid):
        errors.append(f"{loc}.id: must be a kebab-case string matching {ID_RE.pattern}")
        label = loc
    else:
        label = f"{file_label}:{rid}"

    unknown = sorted(str(k) for k in set(raw) - ALLOWED_KEYS)
    if unknown:
        errors.append(f"{label}: unknown key(s): {', '.join(unknown)}")

    scope = raw.get("scope")
    if not isinstance(scope, str) or not SCOPE_RE.match(scope):
        errors.append(f"{label}.scope: must be 'global' or a valid project/manager name")
    elif expected_scope is not None and scope != expected_scope:
        errors.append(f"{label}.scope: expected {expected_scope!r} in project file, got {scope!r}")

    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in VALID_KINDS:
        errors.append(f"{label}.kind: must be one of {', '.join(VALID_KINDS)} (got {kind!r})")

    rule_text = raw.get("rule")
    if not isinstance(rule_text, str) or not rule_text.strip():
        errors.append(f"{label}.rule: must be a non-empty string")

    source = raw.get("source")
    if not isinstance(source, str) or not source.strip():
        errors.append(f"{label}.source: required provenance (non-empty string)")

    ttl_override = raw.get("ttl_override")
    if ttl_override is not None and (not isinstance(ttl_override, str) or not ttl_override.strip()):
        errors.append(f"{label}.ttl_override: must be a non-empty string")

    expires_raw = raw.get("expires")
    expires_dt: dt.datetime | None = None
    if kind == "temporary":
        if expires_raw is None:
            errors.append(f"{label}.expires: required UTC ISO-8601 timestamp for temporary rules")
        else:
            expires_dt = parse_utc_timestamp(expires_raw, end_of_day_for_date=True)
            if expires_dt is None:
                errors.append(
                    f"{label}.expires: invalid UTC ISO-8601 timestamp/date ({expires_raw!r})"
                )
            elif (
                now is not None
                and max_ttl_days > 0
                and not (isinstance(ttl_override, str) and ttl_override.strip())
                and (expires_dt - now) > dt.timedelta(days=max_ttl_days)
            ):
                days = (expires_dt - now).total_seconds() / 86400
                errors.append(
                    f"{label}.expires: TTL ({days:.1f}d) exceeds max {max_ttl_days}d for "
                    "temporary rules; shorten expires or set ttl_override"
                )
    elif expires_raw is not None:
        if kind == "permanent":
            errors.append(f"{label}.expires: permanent rules must not set expires")
        else:
            expires_dt = parse_utc_timestamp(expires_raw, end_of_day_for_date=True)
            if expires_dt is None:
                errors.append(
                    f"{label}.expires: invalid UTC ISO-8601 timestamp/date ({expires_raw!r})"
                )

    until_closed = raw.get("until_closed")
    if kind == "workaround":
        if not isinstance(until_closed, str) or not until_closed.strip():
            errors.append(
                f"{label}.until_closed: required owner/repo#N or checkable condition for workarounds"
            )
    elif until_closed is not None:
        errors.append(f"{label}.until_closed: only valid on workaround rules")

    supersedes_raw = raw.get("supersedes")
    supersedes: list[str] = []
    if supersedes_raw is not None:
        if not isinstance(supersedes_raw, list) or not all(
            isinstance(x, str) and ID_RE.match(x) for x in supersedes_raw
        ):
            errors.append(f"{label}.supersedes: must be a list of kebab-case rule IDs")
        else:
            supersedes = list(supersedes_raw)
            if isinstance(rid, str) and rid in supersedes:
                errors.append(f"{label}.supersedes: rule cannot supersede itself")

    confirmed_raw = raw.get("confirmed_at")
    confirmed_date: dt.date | None = None
    if confirmed_raw is not None:
        confirmed_date = parse_utc_date(confirmed_raw)
        if confirmed_date is None:
            errors.append(f"{label}.confirmed_at: invalid UTC date ({confirmed_raw!r})")

    if errors:
        return None, errors

    assert isinstance(rid, str)
    assert isinstance(scope, str)
    assert isinstance(kind, str)
    assert isinstance(rule_text, str)
    assert isinstance(source, str)

    normalized: dict[str, Any] = {
        "id": rid,
        "scope": scope,
        "kind": kind,
        "rule": rule_text.strip(),
        "source": source.strip(),
    }
    if expires_dt is not None:
        normalized["expires"] = _iso_z(expires_dt)
    if isinstance(until_closed, str) and until_closed.strip():
        normalized["until_closed"] = until_closed.strip()
    if supersedes:
        normalized["supersedes"] = supersedes
    if confirmed_date is not None:
        normalized["confirmed_at"] = confirmed_date.isoformat()
    if isinstance(ttl_override, str) and ttl_override.strip():
        normalized["ttl_override"] = ttl_override.strip()
    return normalized, []


def check_home(
    home: Path,
    *,
    now: dt.datetime | str | None = None,
    max_ttl_days: int = MAX_TEMPORARY_TTL_DAYS,
) -> dict[str, Any]:
    """Validate all root + project ``rules.yml`` files under *home*."""
    now_dt = _utc_now(now)
    root = home.resolve()
    files = discover_rule_files(root)
    errors: list[str] = []
    all_rules: list[tuple[str, dict[str, Any]]] = []
    seen_ids: dict[str, str] = {}

    for path, expected_scope in files:
        rel = str(path.relative_to(root))
        try:
            entries, _, _ = _load_yaml_entries(path)
        except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
            errors.append(f"{rel}: failed to read YAML: {exc}")
            continue

        for idx, raw in enumerate(entries):
            norm, rule_errors = validate_rule(
                raw,
                idx=idx,
                file_label=rel,
                expected_scope=expected_scope,
                now=now_dt,
                max_ttl_days=max_ttl_days,
            )
            if rule_errors:
                errors.extend(rule_errors)
                continue
            assert norm is not None
            rid = norm["id"]
            if rid in seen_ids:
                errors.append(
                    f"{rel}:{rid}: duplicate rule id (already defined in {seen_ids[rid]})"
                )
            else:
                seen_ids[rid] = rel
            all_rules.append((rel, norm))

    active_ids = set(seen_ids)
    for rel, rule in all_rules:
        for old_id in rule.get("supersedes", ()):
            if old_id in active_ids:
                errors.append(
                    f"{rel}:{rule['id']}: unresolved supersedes conflict — "
                    f"{old_id!r} is still active in {seen_ids[old_id]}"
                )

    return {
        "ok": not errors,
        "files": [str(p.relative_to(root)) for p, _ in files],
        "rules_count": len(all_rules),
        "errors": errors,
    }


def list_rules(
    home: Path,
    *,
    scope: str | None = None,
    now: dt.datetime | str | None = None,
) -> dict[str, Any]:
    """List all parsed rules under *home* (optionally filtered to *scope*) plus lint errors."""
    if scope is not None and not SCOPE_RE.match(scope):
        raise ValueError(f"invalid scope: {scope!r}")
    now_dt = _utc_now(now)
    root = home.resolve()
    files = discover_rule_files(root)
    rules_out: list[dict[str, Any]] = []
    errors: list[str] = []

    for path, expected_scope in files:
        rel = str(path.relative_to(root))
        try:
            entries, _, _ = _load_yaml_entries(path)
        except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
            errors.append(f"{rel}: failed to read YAML: {exc}")
            continue
        for idx, raw in enumerate(entries):
            norm, rule_errors = validate_rule(
                raw, idx=idx, file_label=rel, expected_scope=expected_scope, now=now_dt
            )
            if rule_errors:
                errors.extend(rule_errors)
                continue
            assert norm is not None
            if scope is None or norm["scope"] == scope:
                rules_out.append({**norm, "file": rel})

    return {
        "files": [str(p.relative_to(root)) for p, _ in files],
        "rules": rules_out,
        "errors": errors,
    }


def active_rules(
    home: Path,
    *,
    scope: str,
    now: dt.datetime | str | None = None,
) -> list[dict[str, Any]]:
    """Return inherited active rules (``global`` + *scope*) with read-time expiry filtering."""
    if not isinstance(scope, str) or not SCOPE_RE.match(scope):
        raise ValueError(f"invalid scope: {scope!r}")
    now_dt = _utc_now(now)
    root = home.resolve()

    candidates: list[tuple[Path, str | None]] = []
    root_file = root / FILE_NAME
    if root_file.is_file():
        candidates.append((root_file, None))
    if scope != "global":
        proj_file = root / "projects" / scope / FILE_NAME
        if proj_file.is_file():
            candidates.append((proj_file, scope))

    global_rules: list[dict[str, Any]] = []
    scoped_rules: list[dict[str, Any]] = []

    for path, expected_scope in candidates:
        rel = str(path.relative_to(root))
        entries, _, _ = _load_yaml_entries(path)
        for idx, raw in enumerate(entries):
            # Read-time active lookup does not enforce max_ttl_days so existing rules still read;
            # schema/TTL enforcement belongs to `check`.
            norm, rule_errors = validate_rule(
                raw, idx=idx, file_label=rel, expected_scope=expected_scope, now=None
            )
            if rule_errors or norm is None:
                continue
            r_scope = norm["scope"]
            if r_scope != "global" and r_scope != scope:
                continue
            # Read-time expiry filtering
            if "expires" in norm:
                exp_dt = parse_utc_timestamp(norm["expires"], end_of_day_for_date=True)
                if exp_dt is not None and exp_dt <= now_dt:
                    continue
            if r_scope == "global":
                global_rules.append(norm)
            else:
                scoped_rules.append(norm)

    combined = global_rules + scoped_rules
    superseded_ids = {old_id for r in combined for old_id in r.get("supersedes", ())}
    return [r for r in combined if r["id"] not in superseded_ids]


def _gh_issue_state(ref: str) -> str:
    """Query GitHub issue/PR state via ``gh api`` for an ``owner/repo#N`` reference."""
    m = GH_REF_RE.match(ref.strip())
    if not m:
        raise ValueError(f"not a GitHub ref: {ref!r}")
    repo, number = m.group(1), m.group(2)
    r = subprocess.run(
        ["gh", "api", f"repos/{repo}/issues/{number}", "--jq", ".state"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"gh api exited {r.returncode}")
    state = r.stdout.strip().lower()
    if not state:
        raise RuntimeError(f"empty state returned for {ref}")
    return state


def check_board_sprawl(board_path: Path) -> list[str]:
    """Flag untyped standing-rule bullets creeping back into ``board.md``."""
    if not board_path.is_file():
        return []
    text = board_path.read_text(encoding="utf-8")
    findings: list[str] = []
    for match in BOARD_RULES_SECTION_RE.finditer(text):
        section_body = match.group(1)
        for line in section_body.splitlines():
            bm = BOARD_BULLET_RE.match(line)
            if not bm:
                continue
            bullet = bm.group(1).strip()
            if not bullet or bullet.lower() in ("none", "n/a", "-"):
                continue
            if RULES_POINTER_RE.search(bullet):
                continue
            preview = bullet if len(bullet) <= 80 else bullet[:77] + "..."
            findings.append(
                f"{board_path.name}: untyped standing rule on board (move to rules.yml): {preview}"
            )
    return findings


def _resolve_board_path(home: Path, board: Path | None) -> Path | None:
    if board is not None:
        return board.expanduser()
    try:
        values = cos_values.load(home=home)
        configured = values.path("board")
        if configured.is_file():
            return configured
    except cos_values.ValuesError:
        pass
    fallback = home / "board.md"
    return fallback if fallback.is_file() else None


def _append_archive(archive_path: Path, archived_entries: list[dict[str, Any]]) -> None:
    existing_rules: list[dict[str, Any]] = []
    if archive_path.is_file():
        loaded = yaml.safe_load(archive_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("rules"), list):
            existing_rules = list(loaded["rules"])
        elif isinstance(loaded, list):
            existing_rules = list(loaded)
    existing_rules.extend(archived_entries)
    _atomic_write_yaml(archive_path, {"rules": existing_rules})


def prune_home(
    home: Path,
    *,
    now: dt.datetime | str | None = None,
    dry_run: bool = False,
    archive_path: Path | None = None,
    no_forge: bool = False,
    forge_checker: ForgeChecker | None = None,
    stale_days: int = DEFAULT_STALE_PERMANENT_DAYS,
    board: Path | None = None,
) -> dict[str, Any]:
    """Archive expired temporary rules and closed workarounds; surface stale permanent rules and board sprawl."""
    now_dt = _utc_now(now)
    root = home.resolve()
    files = discover_rule_files(root)
    checker = forge_checker or _gh_issue_state
    forge_cache: dict[str, str] = {}

    archived_summary: list[dict[str, Any]] = []
    archived_records: list[dict[str, Any]] = []
    stale_permanent: list[dict[str, Any]] = []
    not_reached: list[str] = []

    target_archive = (
        archive_path.expanduser()
        if archive_path is not None
        else root / "archive" / f"rules-{now_dt.date().isoformat()}.yml"
    )

    for path, expected_scope in files:
        rel = str(path.relative_to(root))
        try:
            entries, container_kind, wrapper = _load_yaml_entries(path)
        except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
            not_reached.append(f"{rel} ({exc})")
            continue

        kept: list[Any] = []
        changed = False

        for idx, raw in enumerate(entries):
            norm, rule_errors = validate_rule(
                raw, idx=idx, file_label=rel, expected_scope=expected_scope, now=None
            )
            if rule_errors or norm is None:
                kept.append(raw)
                continue

            kind = norm["kind"]
            archive_reason: str | None = None

            if kind == "temporary" and "expires" in norm:
                exp_dt = parse_utc_timestamp(norm["expires"], end_of_day_for_date=True)
                if exp_dt is not None and exp_dt <= now_dt:
                    archive_reason = f"expired ({norm['expires']})"
            elif kind == "workaround":
                until_closed = norm.get("until_closed", "")
                if "expires" in norm:
                    exp_dt = parse_utc_timestamp(norm["expires"], end_of_day_for_date=True)
                    if exp_dt is not None and exp_dt <= now_dt:
                        archive_reason = f"expired ({norm['expires']})"
                if archive_reason is None and not no_forge and GH_REF_RE.match(until_closed):
                    if until_closed not in forge_cache:
                        try:
                            state = checker(until_closed)
                            forge_cache[until_closed] = (state or "").strip().lower()
                        except (
                            RuntimeError,
                            OSError,
                            ValueError,
                            subprocess.TimeoutExpired,
                        ) as exc:
                            not_reached.append(f"{until_closed} ({exc})")
                            forge_cache[until_closed] = ""
                    if forge_cache[until_closed] in ("closed", "merged"):
                        archive_reason = (
                            f"until_closed resolved ({until_closed} is {forge_cache[until_closed]})"
                        )
            elif kind == "permanent":
                ref_date = parse_utc_date(norm.get("confirmed_at")) or extract_source_date(
                    norm.get("source", "")
                )
                if ref_date is not None:
                    age_days = (now_dt.date() - ref_date).days
                    if age_days >= stale_days:
                        stale_permanent.append(
                            {
                                "id": norm["id"],
                                "scope": norm["scope"],
                                "age_days": age_days,
                                "last_confirmed": ref_date.isoformat(),
                                "rule": norm["rule"],
                                "file": rel,
                            }
                        )

            if archive_reason is not None:
                changed = True
                archived_summary.append(
                    {
                        "id": norm["id"],
                        "scope": norm["scope"],
                        "kind": kind,
                        "reason": archive_reason,
                        "file": rel,
                    }
                )
                archived_records.append(
                    {
                        **norm,
                        "archived_at": _iso_z(now_dt),
                        "archive_reason": archive_reason,
                        "archived_from": rel,
                    }
                )
            else:
                kept.append(raw)

        if changed and not dry_run:
            if container_kind == "list":
                _atomic_write_yaml(path, kept)
            else:
                payload = dict(wrapper or {})
                payload["rules"] = kept
                _atomic_write_yaml(path, payload)

    if archived_records and not dry_run:
        _append_archive(target_archive, archived_records)

    board_path = _resolve_board_path(root, board)
    board_sprawl = check_board_sprawl(board_path) if board_path is not None else []

    return {
        "dry_run": dry_run,
        "archive_file": str(target_archive) if archived_records else None,
        "archived": archived_summary,
        "stale_permanent": stale_permanent,
        "board_sprawl": board_sprawl,
        "not_reached": not_reached,
    }


# CLI -------------------------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--home",
        default=argparse.SUPPRESS,
        help="coordinator home directory holding rules.yml (default: current directory)",
    )
    shared.add_argument(
        "--now",
        default=argparse.SUPPRESS,
        help="override current UTC ISO-8601 time (for deterministic checks/tests)",
    )
    shared.add_argument(
        "--json", action="store_true", default=argparse.SUPPRESS, help="output JSON"
    )

    ap = argparse.ArgumentParser(
        description="Typed rule ledger (rules.yml) linter, reader, and pruner."
    )
    ap.add_argument("--home", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--now", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--json", action="store_true", default=False, help=argparse.SUPPRESS)

    sub = ap.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser(
        "check", parents=[shared], help="validate root + project rules.yml schema and conflicts"
    )
    p_check.add_argument(
        "--max-ttl-days",
        type=int,
        default=MAX_TEMPORARY_TTL_DAYS,
        help=f"maximum TTL in days for temporary rules without ttl_override (default {MAX_TEMPORARY_TTL_DAYS})",
    )

    p_active = sub.add_parser(
        "active",
        parents=[shared],
        help="show inherited active rules (global + scope) with read-time expiry filtering",
    )
    p_active.add_argument("--scope", required=True, help="project/manager scope or 'global'")

    p_prune = sub.add_parser(
        "prune",
        parents=[shared],
        help="archive expired temporary rules and closed workarounds; flag stale permanent rules and board sprawl",
    )
    p_prune.add_argument("--dry-run", action="store_true", help="report changes without writing")
    p_prune.add_argument(
        "--archive",
        default=None,
        help="archive file path (default: <home>/archive/rules-<UTC-date>.yml)",
    )
    p_prune.add_argument(
        "--no-forge",
        action="store_true",
        help="skip GitHub issue/PR lookups for workaround until_closed refs",
    )
    p_prune.add_argument(
        "--stale-days",
        type=int,
        default=DEFAULT_STALE_PERMANENT_DAYS,
        help=f"days before a permanent rule is surfaced for review (default {DEFAULT_STALE_PERMANENT_DAYS})",
    )
    p_prune.add_argument(
        "--board",
        default=None,
        help="board.md path to check for untyped standing-rule sprawl",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = _build_parser()
    args = ap.parse_args(argv)
    home = Path(args.home).expanduser() if args.home else Path.cwd()

    try:
        now_dt = _utc_now(args.now)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.cmd == "check":
        res = check_home(home, now=now_dt, max_ttl_days=args.max_ttl_days)
        if args.json:
            print(json.dumps(res, indent=2))
        elif res["ok"]:
            if not res["files"]:
                print("ok: no rules.yml found")
            else:
                print(f"ok: {res['rules_count']} rule(s) across {len(res['files'])} file(s)")
        else:
            for err in res["errors"]:
                print(f"error: {err}", file=sys.stderr)
        return 0 if res["ok"] else 1

    if args.cmd == "active":
        try:
            rules = active_rules(home, scope=args.scope, now=now_dt)
        except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps({"scope": args.scope, "rules": rules}, indent=2))
        elif not rules:
            print(f"no active rules for scope {args.scope!r}")
        else:
            for r in rules:
                meta = [r["scope"], r["kind"]]
                if "expires" in r:
                    meta.append(f"expires {r['expires']}")
                if "until_closed" in r:
                    meta.append(f"until_closed {r['until_closed']}")
                print(f"- [{r['id']}] ({', '.join(meta)}): {r['rule']}")
        return 0

    if args.cmd == "prune":
        res = prune_home(
            home,
            now=now_dt,
            dry_run=args.dry_run,
            archive_path=Path(args.archive) if args.archive else None,
            no_forge=args.no_forge,
            stale_days=args.stale_days,
            board=Path(args.board) if args.board else None,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            verb = "would archive" if res["dry_run"] else "archived"
            for item in res["archived"]:
                print(f"{verb} [{item['id']}] ({item['scope']}, {item['kind']}): {item['reason']}")
            for item in res["stale_permanent"]:
                print(
                    f"review permanent [{item['id']}] ({item['scope']}): "
                    f"last confirmed {item['last_confirmed']} ({item['age_days']}d ago) — {item['rule']}"
                )
            for item in res["board_sprawl"]:
                print(f"sprawl: {item}")
            for item in res["not_reached"]:
                print(f"not reached: {item}")
            if not (
                res["archived"]
                or res["stale_permanent"]
                or res["board_sprawl"]
                or res["not_reached"]
            ):
                print("ok: nothing to prune")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
