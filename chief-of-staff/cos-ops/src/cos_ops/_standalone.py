"""Self-contained fallback implementations when cos-ops runs outside a plugin checkout.

When running inside the chief-of-staff plugin tree, cos_ops imports the canonical
``cos_values``, ``start_gate``, and ``decisions`` scripts directly. When installed as
an isolated wheel (e.g. ``uv run --isolated --with ./chief-of-staff/cos-ops``), these
compatible fallbacks enforce the same fail-closed validation and digest formatting
with zero external dependencies beyond PyYAML.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

KEYS: dict[str, Any] = {
    "server": None,
    "cos_session": None,
    "registry": "leads.registry",
    "board": "tmp/loop/chief-of-staff.md",
    "reports_dir": "tmp/loop",
    "managers": [],
    "delegation.on": False,
    "decisions.file": "decisions.md",
}

_PATH_BASES: dict[str, str] = {
    "board": "home",
    "reports_dir": "home",
    "registry": "board",
    "decisions.file": "board",
}

_SENT_RE = re.compile(r"^## sent (\S+) via (.+)$")
_NO_UNDO = "NO UNDO LINE (add one to the log before sending)"


class ValuesError(ValueError):
    """Fallback ValuesError matching cos_values.ValuesError."""


def _flatten_keys(mapping: dict[str, Any], prefix: str = "") -> list[str]:
    found: list[str] = []
    for k, v in mapping.items():
        dotted = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict) and dotted not in ("managers",):
            found.extend(_flatten_keys(v, dotted))
        else:
            found.append(dotted)
    return found


def _validate_data(data: dict[str, Any], target: Path) -> None:
    errors: list[str] = []
    for dotted in _flatten_keys(data):
        if dotted not in KEYS:
            errors.append(f"{dotted}: unknown key")
    if "managers" in data:
        managers = data["managers"]
        if not isinstance(managers, list):
            errors.append("managers: must be a list")
        else:
            for idx, entry in enumerate(managers):
                if not isinstance(entry, dict):
                    errors.append(f"managers[{idx}]: must be a mapping")
                    continue
                scope = entry.get("scope")
                if (
                    not isinstance(scope, list)
                    or not scope
                    or not all(isinstance(s, str) for s in scope)
                ):
                    errors.append(f"managers[{idx}].scope: missing or invalid repo list")
                reg = entry.get("registry")
                if not isinstance(reg, str) or not reg.strip():
                    errors.append(f"managers[{idx}].registry: missing")
                board = entry.get("board")
                if not isinstance(board, str) or not board.strip():
                    errors.append(f"managers[{idx}].board: missing")
    if errors:
        raise ValuesError(f"{target}: " + "; ".join(errors))


class Values:
    def __init__(self, data: dict[str, Any], home: Path) -> None:
        self._data = data
        self._home = home

    def _lookup(self, key: str) -> tuple[bool, Any]:
        cur: Any = self._data
        for part in key.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return False, None
        return True, cur

    def get(self, key: str) -> Any:
        if key not in KEYS:
            raise ValuesError(f"Unknown key: {key}")
        found, val = self._lookup(key)
        return val if found else KEYS[key]

    def is_set(self, key: str) -> bool:
        if key not in KEYS:
            raise ValuesError(f"Unknown key: {key}")
        found, _ = self._lookup(key)
        return found

    def path(self, key: str) -> Path | None:
        val = self.get(key)
        if val is None:
            return None
        p = Path(str(val))
        if p.is_absolute():
            return p
        if _PATH_BASES.get(key) == "board":
            board_path = self.path("board")
            base = board_path.parent if board_path is not None else self._home
            return base / p
        return self._home / p


def load_values(path: Path | None = None, *, home: Path | None = None) -> Values:
    base = Path(home) if home is not None else Path.cwd()
    target = Path(path) if path is not None else base / "cos.yml"
    if not target.exists():
        alt = base / "cos-values.yml"
        target = alt if alt.exists() else target
    data: dict[str, Any] = {}
    if target.exists():
        loaded = yaml.safe_load(target.read_text(encoding="utf-8"))
        if loaded is not None:
            if not isinstance(loaded, dict):
                raise ValuesError(f"{target}: expected a YAML mapping")
            _validate_data(loaded, target)
            data = loaded
    return Values(data, base)


def start_gate_refusals(
    values: Any,
    repo: str,
    host: str,
    owner_requested: bool = False,
    registry: str | None = None,
    role: str | None = None,
    agent: str | None = None,
    hosts: list[dict[str, Any]] | None = None,
) -> list[str]:
    out: list[str] = []
    role_stem = Path(str(role).strip()).stem.lower() if role and str(role).strip() else ""
    manager = role_stem in ("cos", "pm", "manager")
    bare_host = host.removeprefix("host_")
    row = next(
        (r for r in (hosts or []) if r.get("name") == host or r.get("host_id") == bare_host),
        None,
    )
    if row is not None:
        if row.get("placement") == "manual" and not owner_requested:
            out.append(f"host {host} has placement: manual (pass --owner-requested)")
        caps = row.get("capabilities") or []
        if "orchestration" in caps:
            if role_stem == "verifier":
                out.append(
                    f"host {host} has the orchestration capability: verifiers never start there"
                )
            elif (
                agent and ("antigravity" in agent.lower() or agent.lower() == "agy") and not manager
            ):
                out.append(
                    f"host {host} has the orchestration capability: only a manager role may start an agy session there"
                )
    if not manager:
        for m in values.get("managers") or []:
            if repo in (m.get("scope") or []) and registry != m.get("registry"):
                out.append(
                    f"repo {repo} is managed: start it in its manager's registry {m.get('registry')}"
                )
    return out


@dataclass
class Entry:
    time: str
    what: str
    why: str = ""
    undo: str = ""
    by: str = ""
    ref: str = ""


def append_decision(
    path: Path, what: str, why: str, undo: str, *, by: str = "", ref: str = ""
) -> Entry:
    if not what.strip() or not why.strip() or not undo.strip():
        raise ValueError("what, why, and undo are required")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    entry = Entry(
        stamp, " ".join(what.split()), " ".join(why.split()), " ".join(undo.split()), by, ref
    )
    lines = [f"\n## {entry.time} {entry.what}", f"- Why: {entry.why}", f"- Undo: {entry.undo}"]
    if entry.by:
        lines.append(f"- By: {entry.by}")
    if entry.ref:
        lines.append(f"- Ref: {entry.ref}")
    path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        ""
        if path.exists() and path.stat().st_size
        else "# Decision log\n\nEach decision taken for the owner, with how to undo it.\n"
    )
    with path.open("a", encoding="utf-8") as handle:
        handle.write(header + "\n".join(lines) + "\n")
    return entry


def _read_decisions(path: Path | None) -> tuple[list[Entry], list[Entry], str | None]:
    every: list[Entry] = []
    since: list[Entry] = []
    last_sent: str | None = None
    cur: Entry | None = None
    if path is None or not path.exists():
        return every, since, last_sent
    for line in path.read_text(encoding="utf-8").splitlines():
        if m := _SENT_RE.match(line):
            since, cur, last_sent = [], None, m.group(1)
        elif line.startswith("## "):
            time_str, _, what = line[3:].partition(" ")
            cur = Entry(time_str, what.strip())
            every.append(cur)
            since.append(cur)
        elif cur and (m := re.match(r"^- (Why|Undo|By|Ref): (.*)$", line)):
            setattr(cur, m.group(1).lower(), m.group(2).strip())
    return every, since, last_sent


def _needs_the_owner(board: Path | None) -> list[str]:
    if board is None or not board.is_file():
        return []
    m = re.search(
        r"^## Needs the owner\n(.*?)(?=^## |\Z)",
        board.read_text(encoding="utf-8"),
        re.MULTILINE | re.DOTALL,
    )
    return [ln[2:].strip() for ln in (m.group(1) if m else "").splitlines() if ln.startswith("- ")]


def digest_decisions(values: Any, *, include_sent: bool = False) -> str:
    every, entries, last_sent = _read_decisions(values.path("decisions.file"))
    if include_sent:
        entries = every
    waiting = _needs_the_owner(values.path("board"))
    session = values.get("cos_session")
    out = ["# Morning digest (DRAFT, not sent)", ""]
    out.append(
        f"Reply in session {session}." if session else "Reply to the chief of staff's own session."
    )
    out += ["", "## Decide first", ""]
    out += [f"- {w}" for w in waiting] or ["- Nothing waits for you."]
    out += ["", "## Decisions taken", ""]
    if last_sent and not include_sent:
        out += [f"Since the digest sent {last_sent}.", ""]
    for entry in entries:
        out.append(f"- {entry.what} ({entry.time}" + (f", by {entry.by}" if entry.by else "") + ")")
        out.append(f"  - Why: {entry.why or '(none)'}")
        out.append(f"  - Undo: {entry.undo or _NO_UNDO}")
        if entry.ref:
            out.append(f"  - Ref: {entry.ref}")
    if not entries:
        out.append("- No decision was taken for you.")
    out += [
        "",
        (
            "Not sent. Send it by hand, then run `decisions.py sent --via <where>`; "
            "a scheduled send is never used."
        ),
    ]
    return "\n".join(out) + "\n"


def mark_sent_decisions(path: Path, via: str) -> str:
    cleaned = " ".join((via or "").split())
    if not cleaned:
        raise ValueError("--via is required")
    if not path.exists():
        raise ValueError(f"{path}: no decision log, so there is no digest to mark as sent")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n## sent {stamp} via {cleaned}\n")
    return stamp
