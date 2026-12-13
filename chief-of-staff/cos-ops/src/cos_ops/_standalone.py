"""Zero-subprocess start-gate fallback when cos-ops runs as an isolated wheel.

``cos_values`` and ``decisions`` are vendored byte-for-byte in ``cos_ops._vendored``
(verified by a sync test), so an isolated wheel uses the exact same schema validation
and digest formatting as an in-tree checkout. ``start_gate_refusals`` below mirrors
``start_gate.refusals`` without importing ``omnigent_hosts`` (which spawns a subprocess).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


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
