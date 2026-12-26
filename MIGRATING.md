# Migrating

## Moved and removed plugins and skills (#616)

| Before | Now |
|---|---|
| the `playwright` plugin | removed; uninstall it (`/plugin uninstall playwright@kzarzycki-agent-skills`) and configure `@playwright/mcp` yourself if you used its servers |
| `github-project-board-setup` in `utilities` | in `github` |
| `update-delta-audit` in `experimental` | in `vendoring` |
| `tools/capability_pack/`, `python -m tools.capability_pack.<module>` | `vendoring/skills/vendoring/scripts/capability_pack/`, run with that `scripts/` folder on `PYTHONPATH`; `python -m tools.capability_pack.cli` alone still works, for `bump-pack.yml` |

## `engineering` no longer installs `chief-of-staff` (#5307)

A project that got the `chief-of-staff` skill only through `engineering` loses its files at the next `apm install` on
the release with this change. A project that uses it declares it beside `engineering` in `apm.yml`, at the same
release's `X.Y.Z`, before it upgrades:

```yaml
dependencies:
  apm:
  - git: kzarzycki/agent-skills/engineering
    ref: engineering-vX.Y.Z
  - git: kzarzycki/agent-skills/chief-of-staff
    ref: chief-of-staff-vX.Y.Z
    skills: [chief-of-staff]
```

A Claude Code plugin install does the same with `/plugin install chief-of-staff@kzarzycki-agent-skills`.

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

The base branch's copy is read with the refused keys as the rows above (an `ignored:` line each), so the PR that bumps
the pack and converts them passes its own gate. The working tree's copy is refused until it is converted. A base that
sets both a refused key and `risk.levels` is refused.

### Keys named by concern; the loop's workflow keys move to `.agents/loop.yml` (#4755, Part D of #611)

`.gatekeeper.yml` holds merge rules only, in sections named by what they decide. The loop's own workflow settings move to
`.agents/loop.yml` under `workflow:`, which the gatekeeper never reads.

The base branch's copy is read with the old keys under their new names (an `ignored:` line each), so the PR that bumps the
pack and renames them passes its own gate (#4948). The working tree's copy is refused until it is renamed.

| Refused key | Replacement |
|---|---|
| `checks.gate` | `checks.full` |
| `checks.affected` | `checks.changed` |
| `checks.machine_exit` | `checks.not_ready_exit` |
| `loop.local_ci_env` | `checks.env` |
| `loop.pack_staleness` | `checks.pack_staleness` |
| `loop.required` | `land.require_trail` |
| `loop.forge_remote` | `land.remote` |
| `loop.pre_land` | `land.pre_land` |
| `loop.head_proof` | `land.head_proof` |
| `loop.spec_required` | `spec.required` |
| `loop.rerun_pusher` | `risk.rerun_pusher` |
| `loop.cap` (and `verifier.max_passes`, which no release carried) | `.agents/loop.yml`'s `workflow.max_passes` (#4832): the loop's pass budget, which the gatekeeper no longer counts |
| `bot.<login>` | `bot_lanes.<login>` |
| `targets.<branch>` | `branches.<branch>` (each entry's keys renamed as above) |
| `loop.stalled_after_hours` | `.agents/loop.yml`'s `workflow.stalled_after_hours`; the supervisor passes it to `check stalled --stalled-after-hours` |
| `loop.session_required` | `.agents/loop.yml`'s `workflow.session_required` |
| `loop.session_field_id` | `.agents/loop.yml`'s `workflow.session_field_id` (`loop.py session-field` writes it there) |

Before (`.gatekeeper.yml`):

```yaml
checks:
  gate: mise run check
  affected: mise run check-affected
loop:
  cap: 4
  required: false
  session_required: true
bot:
  renovate: {branch: renovate/, paths: [uv.lock]}
targets:
  dev:
    loop: {spec_required: false}
```

After (`.gatekeeper.yml`):

```yaml
checks:
  full: mise run check
  changed: mise run check-affected
land:
  require_trail: false
bot_lanes:
  renovate: {branch: renovate/, paths: [uv.lock]}
branches:
  dev:
    spec: {required: false}
```

and `.agents/loop.yml`:

```yaml
workflow:
  max_passes: 4
  session_required: true
```

`loop.short_seconds` and `checks.cost` are not renamed: the host queue removed them (#4757, below). `practice:` moves
with #4681. `.agents/loop.yml`'s `workflow:` needs an omnigent-agents pack that knows it: an older pin's strict
`loop_config.py check` refuses the key until the pin moves. This repository's own `.gatekeeper.yml` is the converted
example.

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

## The loop and each guard have a switch of their own (#4595, Part D of #611)

The prose line `Engineering loop: off` in `AGENTS.local.md` or `CLAUDE.local.md` is read by nothing: a choice lives in YAML. The loop
has its switch in `.agents/loop.yml`, and the two loop-scoped guards each have one in `.agents/guards.yml`, the same layers as
`ignore_branches` (a value the guards can't read for sure keeps the guard on). `hold_guard` and the secret guard have no switch.

| Since | Was | Now | What refuses the old one |
|---|---|---|---|
| #4595 | the line `Engineering loop: off` in `AGENTS.local.md` or `CLAUDE.local.md`, turning the loop off for the agent | `workflow.enabled: false` in `.agents/loop.local.yml` (or `~/.agents/loop.local.yml` for every repo on the machine) | `loop_config.py check` exits 1 with one line naming the replacements; the loop line in `AGENTS.md` and `engineering-loop`'s `SKILL.md` no longer mentions the prose line |
| #4595 | the same line, turning `push_merge_guard` and `poll_loop_guard` off | `push_merge: off` and `poll_loop: off` in `.agents/guards.local.yml` (`guards.yml` for the team, the same two names under `~/.agents/`); each guard follows only its own key | the guards no longer read the line: they stay on, and a refusal adds one line naming both replacements |

A project from `kzarzycki/project-templates` updates its loop line (`_agents_md_line.md.jinja`, `_readme_section.md.jinja`, `loop.md.jinja`) there.

## Cloud run: a package of its own, and the hook that sends heavy runs there (#4758, Part D of #611)

Running a command in a Claude cloud session no longer needs the loop or Omnigent. The `cloud-run` package holds the cloud
scripts and `cloud-run-hooks` the hook; the heavy-run hook is named for what it does and has its own switch. One row per
moved or renamed path, key or package.

| Since | Was | Now | What refuses the old one |
|---|---|---|---|
| #4758 | `omnigent-agents/scripts/claude_cloud.py`, `claude_environments.py` | the `cloud-run` skill's `scripts/claude_cloud.py`, `claude_environments.py`; `omnigent` and `loop` depend on the package | the old paths are gone; `orchestrating-agents/scripts/claude_cloud.py` and `claude_environments.py` still forward, now to `cloud-run` |
| #4758 | hook `guards-hooks/hooks/heavy_run_guard.py` (`heavy_run_guard`) | hook `cloud-run-hooks/hooks/cloud_run_guard.py` (`cloud_run_guard`), package `cloud-run-hooks` (Claude only) | `hook_sync.py` drops the pruned entry; the install adds the new one |
| #4758 | the hook's poll-loop check, inside `heavy_run_guard` | `guards-hooks/hooks/poll_loop_guard.py` (it no longer reads `cloud.worker`: a gated repo that is not looped off or ignored is checked) | none; same refusal |
| #4758 | `.agents/loop.yml` `cloud.worker: none`, or `Engineering loop: off`, or `.agents/guards.yml` `ignore_branches`, switching the heavy-run hook off | `guard: off` and `ignore_branches: [...]` in `.agents/cloud-run.yml` (`cloud-run.local.yml` for this checkout, the same two names under `~/.agents/`) | the hook reads none of the old three, so a project that relied on one sees heavy runs refused until it writes the new file |
| #4758 | the hook acted where `.gatekeeper.yml` and `RUNNER_SERVER_URL` were set, naming `omnigent_agent.py claude-cloud-run` | it acts in a checkout whose cloud environment is pinned (`claude_cloud.py setup`, `.claude/settings.local.json`), naming `claude_cloud.py run --checkout <dir> -- <cmd>`; a checkout without a pin gets one stderr line and the run goes ahead | nothing refuses; a repo with no pin stops being refused |

`omnigent_agent.py claude-cloud-run` stays (it also records the proof log and gate records for the loop). `claude_cloud.py run`
is the same route without Omnigent: it refuses a dirty or unpushed checkout instead of pushing for you.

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

## Hooks: one dispatcher command per matcher (#4288, Part D of #611)

| Since | Was | Now | What refuses the old one |
|---|---|---|---|
| #4288 | one `.claude/settings.json` entry per guard, `.claude/hooks/guards-hooks/hooks/<guard>.py` and `.claude/hooks/cloud-run-hooks/hooks/cloud_run_guard.py` | one per matcher, each package's `hooks/dispatch.py PreToolUse <Bash or Read>`, which runs the guards beside it | none: `apm install` replaces the package's entries, `hook_sync.py` drops a stale one the dispatcher runs, and the guard files stay |

A session started before the upgrade keeps its old entries, which still run, until it restarts; from then on a guard's
update acts without a restart.

## Agents start only on the harnesses you allow (#5009)

A session is started only on a harness `harnesses:` lists, or with no list only on the invoking one. `codex`, `agy`,
then `claude` is no longer tried for a verifier with none configured: the candidates are your list, in its order.
Without Omnigent the native backend is unchanged, but a `cloud_verifier.py` pass is checked there too.

| Since | Was | Is now | What to change |
|---|---|---|---|
| #5009 | an Omnigent start, a verifier's included, or a `cloud_verifier.py` pass on any harness, listed or not | refused outside `harnesses:`; with no list, on any harness but the one you are using | If you rely on Codex or agy, add `harnesses: [claude, codex, agy]` (only those you use) to the project's `.agents/loop.local.yml`: pack versions before #4792 stop on the new key in `~/.agents/` and later ones before this one skip it with a warning, so it goes in `~/.agents/loop.local.yml` only once every project on the machine is updated. A start from a plain shell or a scheduler names no invoking harness, so it needs the list too. Run `cloud_verifier.py seed` and `claude-cloud-env` again so a cloud VM gets it. |

## Agents: one command with or without Omnigent, in a package of its own (#5011)

`orchestrating-agents` is the `agents` package's. A project that installs `engineering`, `loop`, `omnigent` or `cloud-run`
gets it with them; one whose `skills:` list picks skills by name keeps `orchestrating-agents` in it. `agents.py` starts an
agent on either backend; `omnigent_agent.py start` and `run` keep working.

| Since | Was | Is now | What to change |
|---|---|---|---|
| #5011 | `engineering`'s skill `orchestrating-agents` (Claude Code: `engineering:orchestrating-agents`) | the `agents` package's | Nothing for an APM install of `engineering`: the paths under `.claude/skills/` and `.agents/skills/` stay. A project that names `skills: [orchestrating-agents]` on `engineering` moves it to an `agents` entry at the same release. In Claude Code the plugin comes as a dependency. |
| #5011 | `omnigent-agents/scripts/loop_config.py`, `references/loop-config.md` | `orchestrating-agents/scripts/loop_config.py`, `references/loop-config.md` | Point a pre-commit hook or a script at the new path; the old script forwards for one release line, with one deprecation line on stderr. An `import` of the old path stops at once: import the new one. |
| #5011 | `omnigent_agent.py start\|run --same-family`, `--author-model` | gone: the start works the family out from `--author` | Drop both flags, which are refused as unknown. A same-family verifier starts without a flag, unless `.gatekeeper.yml` has `verifier.cross_family: required`. |
| #5011 | `agents.worker.model` (or another role's) sent to whatever `--harness` named | a harness runs only its own entry's model: `--harness codex` beside `harness: claude, model: <id>` starts Codex on its own default | Name the other harness's model in a `fallback` entry, or pass `--model`. |
