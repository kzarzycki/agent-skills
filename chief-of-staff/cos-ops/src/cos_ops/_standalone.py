"""Self-contained fallback implementations when cos-ops runs outside a plugin checkout.

When running inside the chief-of-staff plugin tree, cos_ops imports the canonical
``cos_values``, ``start_gate``, and ``decisions`` scripts directly. When installed as
an isolated wheel (e.g. ``uv run --isolated --with ./chief-of-staff/cos-ops``), these
minimal compatible fallbacks keep every tool working with zero external dependencies
beyond PyYAML.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

KEYS: dict[str, Any] = {
    "server": None,
    "cos_session": None,
    "board": "chief-of-staff.md",
    "registry": "leads.registry",
    "decisions.file": "decisions.md",
    "managers": [],
}


class ValuesError(ValueError):
    """Fallback ValuesError matching cos_values.ValuesError."""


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
        return p if p.is_absolute() else self._home / p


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
    row = next(
        (r for r in (hosts or []) if r.get("name") == host or r.get("host_id") == host), None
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
    why: str
    undo: str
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
    header = "" if path.exists() and path.stat().st_size else "# Decision log\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(header + "\n".join(lines) + "\n")
    return entry


def digest_decisions(values: Any, *, include_sent: bool = False) -> str:
    log_path = values.path("decisions.file")
    if log_path is None or not log_path.exists():
        return "# Morning digest (DRAFT, not sent)\n\n- No decision was taken for you.\n"
    text = log_path.read_text(encoding="utf-8")
    if not include_sent and "\n## sent " in text:
        text = text.rsplit("\n## sent ", 1)[-1]
    return f"# Morning digest (DRAFT, not sent)\n\n{text.strip()}\n"


def mark_sent_decisions(path: Path, via: str) -> str:
    if not path.exists():
        raise ValueError(f"{path}: no decision log to mark as sent")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"\n## sent {stamp} via {via.strip()}\n")
    return stamp
