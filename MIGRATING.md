# Migrating

## `.gatekeeper.yml`

A key the gatekeeper no longer reads is refused, with one line naming the key that replaces it, and no alias keeps it
working: an agent converts a repo's `.gatekeeper.yml` when the repo takes the release. A template that ships a
`.gatekeeper.yml` is converted the same way, in the repo that holds it.

### Risk levels as one table (#4753, Part D of #611)

`risk.levels` is the one place risk is configured: the levels lowest first, each with the `when` that raises a change to
it and what it asks (`spec`, `merge`, `rerun`). A change takes the highest level whose `when` holds, else the first.

| Refused key | Replacement |
|---|---|
| `levels.<name>.spec`, `.merge`, `.rerun` | the same keys on that level's row in `risk.levels` |
| `risk.paths` | `when: {paths: [...]}` on the level it raised to (`high` by default) |
| `risk.labels` | `when: {labels: [...]}` on that level |
| `risk.always` | `when: {always: true}` on that level |
| `risk.verifier` | `when: {verifier: true}` on that level |
| `risk.critical_paths`, `risk.merge_paths` | `when: {paths: [...]}` on the top level (`critical` by default) |
| `spec.auto: true` setting `high` to `{spec: approval, merge: gates}` | write `spec: approval` and `merge: gates` on the `high` row; `spec.auto` itself still decides which specs a `policy` level approves |

Before (`.gatekeeper.yml`):

```yaml
spec: {auto: true}
levels:
  high: {rerun: true}
risk:
  paths: [.github/**]
  critical_paths: [src/orders/**]
```

After:

```yaml
spec: {auto: true}
risk:
  levels:
    - name: low
    - name: high
      label: risk:high
      when: {paths: [.github/**]}
      spec: approval
      merge: gates
      rerun: true
    - name: critical
      label: risk:critical
      when: {paths: [src/orders/**]}
      merge: approval
```

A `when` or `label` on the first level, one label on two levels and an empty list are refused. A `targets.<branch>`
entry's `levels` goes in its `risk.levels` the same way. This repository's own `.gatekeeper.yml` is the converted
example; no template in this repository sets these keys.

## Host queue (#4757, Part D of #611)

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

## Guards: packages, hook paths and keys that moved (#4756, Part D of #611)

One row per moved or renamed key, path or package. A refusal names the row's replacement.

| Since | Was | Now | What refuses the old one |
|---|---|---|---|
| #4756 | package `gatekeeper-hooks` | package `guards-hooks` (Claude hooks only), which depends on the new skill package `guards` | `hook_sync.py` rewrites `.claude/hooks/gatekeeper-hooks/hooks/*` entries to `.claude/hooks/guards-hooks/hooks/*` |
| #4756 | pre-push hook `.agents/skills/gatekeeper/scripts/hold_guard.py --git-pre-push` (and `push_merge_guard.py`) | `.agents/skills/guards/scripts/hold_guard.py --git-pre-push` (and `push_merge_guard.py`), every target | the gatekeeper ships no guard script, so a stale path fails loudly instead of the guard going off; `hook_sync.py` moves the entry. A template repo's `_precommit_hooks.yml.jinja` takes the same path update |
| #4756 | `.agents/loop.yml` `loop.ignore_branches` (and `loop.local.yml`) | `.agents/guards.yml` `ignore_branches` (and `guards.local.yml`) | `loop_config.py check` refuses `loop.ignore_branches`, naming `.agents/guards.yml` |

## Stage skills and loop scripts leave the gatekeeper (#4681, Part D of #611)

`check setup` (the gatekeeper) or `loop_config.py check` (omnigent-agents) names each moved setting it still finds.

| Since | Was | Is now | What to change |
|---|---|---|---|
| #4681 | `.gatekeeper.yml` `practice:` | `.agents/loop.yml` `workflow.stage_skills` | Move the section under `workflow:` as `stage_skills:` in `.agents/loop.yml`, keys and values unchanged, and delete it from `.gatekeeper.yml` (a project from `kzarzycki/project-templates` updates both files there). |
| #4681 | the gatekeeper skill's `scripts/verifier_pass.py`, `verifier_metrics.py`, `loop_metrics.py` | engineering-loop's `scripts/` | Run them from the `engineering-loop` skill's folder. |

## The gatekeeper reads no host list (#4683)

`land.needs` checks only the environment `land` runs in; the host rows Omnigent declares feed placement alone.

| Since | Was | Is now | What to change |
|---|---|---|---|
| #4683 | a host whose capabilities only Omnigent declared (`GET /v1/hosts`), in a repo that sets `land.needs` | `land` reads `~/.agents/loop.local.yml` `host.capabilities` on that host | Copy the host's capabilities into `host.capabilities` of its `~/.agents/loop.local.yml`; keep them in Omnigent too, which placement still reads. |
