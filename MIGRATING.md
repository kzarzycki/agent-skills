# Migrating

Each release that renames or moves a setting, a hook or a package lists it here, old to new. A refusal line
names its row; follow it, then run the check again.

## Unreleased

### Host queue (#4757)

How much a host runs at once moved out of the gatekeeper and the loop into the `resources` package, as a
personal setting of each machine. Install `resources`, then:

| Where | Old | New |
|---|---|---|
| `~/.agents/loop.local.yml` | `host.heavy_wrapper: <prefix>` | `export GATEKEEPER_RUN_PREFIX='<prefix>'` in the shell that starts the agent |
| `~/.agents/loop.local.yml` | `host.heavy_wrapper: none` | remove it: with no prefix every check runs bare |
| `~/.agents/loop.local.yml` | the host slot (no `heavy_wrapper`), `GATE_SLOTS=<n>` | `queue.slots: <n>` in `~/.agents/resources.yml`, and start the agent through `agent-limits`, which sets `GATEKEEPER_RUN_PREFIX` to `heavy` (else set it to `python3 <agent-limits>/scripts/heavy.py` yourself) |
| `~/.agents/loop.local.yml` | `GATE_SLOTS=off` | remove it: the queue is off unless `~/.agents/resources.yml` sets `queue` |
| `~/.agents/loop.local.yml` | `host.min_available_mb: <mb>` | `queue.memory.min_available_mb: <mb>` in `~/.agents/resources.yml` |
| `~/.agents/loop.local.yml` | `host.max_swap_used_mb: <mb>` | `queue.memory.max_swap_used_mb: <mb>` in `~/.agents/resources.yml` |
| `~/.agents/loop.local.yml` | `host.load_wait_seconds` | remove it: a memory wait ends once the runs ahead finish |
| `.gatekeeper.yml` | `checks.cost` | remove it; size the queue per machine with `queue.slots` |
| `.gatekeeper.yml` | `loop.short_seconds` | remove it: mutate.py has no short lane |
| commands | `approvals.py heavy <cmd>` | `$GATEKEEPER_RUN_PREFIX <cmd>` (`python3 <agent-limits>/scripts/heavy.py <cmd>`) |
| commands | `approvals.py heavy --plan` | `python3 <agent-limits>/scripts/heavy.py --plan` |
| commands | `approvals.py heavy --check` | remove it: an `orchestration` host is never picked for a run unasked |
| repo scripts | a project's `scripts/gate-slot` around its tests | remove it: the gate runs each check behind `GATEKEEPER_RUN_PREFIX` |
