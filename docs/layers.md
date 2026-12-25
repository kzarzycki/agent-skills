# Planes, packages and contracts

The skills form a DAG of planes, and the repo splits into packages a team installs by
need. This note holds the planes, the package map and the contracts the gatekeeper, the
loop and an external flow engine agree on. `tests/test_skill_layers.py` reads the plane
map below and enforces the rule.

Two product principles drive this architecture (see [Progressive Adoption Guide](progressive-adoption.md)
for the human-facing walkthrough):

1. **Progressive adoption:** start with standalone engineering hygiene and deterministic
   gatekeeping (`gatekeeper` + `guards`), then scale rung-by-rung to a single
   agent, a lead/worker/verifier team, parallel teams, and Chief of Staff supervision —
   without adopting higher planes up front.
2. **Modular, pluggable craft & swappable flow:** workflow stages can swap to external
   `SKILL.md` packs via `.agents/loop.yml` `workflow.stage_skills`, and an external deterministic
   Software Factory (`Mode B`) can replace `engineering-loop` over the same `gatekeeper`,
   `craft`, and `adapters` contracts.

## Planes

| Plane | Holds | May name |
|---|---|---|
| `craft` | methods, with tool notes where a team picks the tool; standalone, no dependency on another plane | `craft`, `tooling` |
| `enforcement` | may this change take its next step: build, queue, merge; the gatekeeper, 100% agent-independent | `enforcement`, `tooling` |
| `adapters` | the code behind a port, and the machine runtime a host needs | `adapters`, `enforcement`, `tooling`, and the skill whose port it implements |
| `flow` | who sequences the work and runs the roles | `flow`, `craft`, `enforcement`, `adapters`, `tooling` |
| `supervision` | one person's view over many leads and repos | every plane |
| `tooling` | the repo's own vendoring tools, outside the DAG | `tooling` only |

`craft` and `enforcement` depend on nothing but themselves and `tooling`, so a team can take
either alone. `adapters` sit on `enforcement`, since an adapter implements what the gate
asks of it, and `flow` sits on `craft`, `enforcement` and `adapters`; `supervision` sits on all of
them. No arrow runs the other way: `enforcement` never names `craft`, `flow` or an adapter, and
`craft` never names `enforcement`. Tooling serves the repo, not a team, so it names nothing
else, and any skill may name it.

An adapter also names the skill that defines the port it implements, even in a plane it may
not name (`flow`, `craft`), since an adapter depends on its port, not the other way round;
the map records that as `implements:`, not as an exception, and only an `adapters` entry
carries it. An `implements:` entry no mention needs any more fails the test, as a stale
exception does: a port in `enforcement` is already named outright.

The test flags, in any file of a skill folder, a mention of a skill the rule forbids. A
hyphenated name counts as a whole word, which also catches a relative path into that skill
(`../engineering-loop/scripts`). A one-word name is often a plain word (`pr`, `implement`,
`research`), so it counts only as a reference to the skill: in
backticks (`retro`, or invoked as `/retro`), followed by `skill`, or as a path segment
(`skills/retro/`).

### Plane map

A skill named by a plain word that is also a label, a profile or a route (`verify`) carries `plain_word: true`: only `/verify`, "verify skill" or a `skills/verify/` path counts as naming it.

Every skill under a local plugin has an entry, so a new skill gets a plane when it is
added; an unknown plane fails the test. `exceptions` lists today's mentions the DAG forbids,
each `skill -> named skill` with its reason and the story that removes it; an exception that
no longer matches fails the test, so the list only shrinks.

```yaml
skills:
  chief-of-staff: {plane: supervision}
  overnight-run: {plane: supervision}   # the chief of staff's procedure for an unattended run
  engineering-loop: {plane: flow}
  verify: {plane: flow, plain_word: true}   # the standalone verification protocol; the loop's verifier runs it (#4759)
  gatekeeper: {plane: enforcement}
  agent-hygiene: {plane: craft}
  ask-matt: {plane: craft}
  audit-third-party-software: {plane: craft}
  browsing: {plane: craft}
  claude-handoff: {plane: craft}
  code-review: {plane: craft}
  codebase-design: {plane: craft}
  context-extractor: {plane: craft}
  demo: {plane: craft}
  demo-video: {plane: craft}
  diagnosing-bugs: {plane: craft}
  domain-modeling: {plane: craft}
  grill-with-docs: {plane: craft}
  grilling: {plane: craft}
  handoff: {plane: craft}
  implement: {plane: craft}
  implement-spec: {plane: craft}
  improve-codebase-architecture: {plane: craft}
  loop-me: {plane: craft}
  orchestrating-agents: {plane: craft}
  pr: {plane: craft}
  property-testing: {plane: craft}
  prototype: {plane: craft}
  research: {plane: craft}
  retro: {plane: craft}
  security-review: {plane: craft}   # the default skill of the loop's `security` verifier angle (#5217)
  spec-challenger: {plane: craft}
  tdd: {plane: craft}
  teach: {plane: craft}
  to-spec: {plane: craft}
  to-tickets: {plane: craft}
  triage: {plane: craft}
  ux-review: {plane: craft}   # for the loop's `ux` verifier angle (#5249)
  wait-what: {plane: craft}
  wayfinder: {plane: craft}
  wizard: {plane: craft}
  chatgpt-deep-research: {plane: craft}
  claude-ai-deep-research: {plane: craft}
  claude-ai-import: {plane: craft}
  deep-research: {plane: craft}
  gemini-deep-research: {plane: craft}
  voice-dna: {plane: craft}
  communicating-in-html: {plane: craft}
  communicating-in-mdx: {plane: craft}
  drawio-live: {plane: craft}
  find-conversation: {plane: craft}
  github-project-board-setup: {plane: adapters, implements: [engineering-loop]}   # tracker and forge ports
  github-tracker: {plane: adapters, implements: [engineering-loop]}   # tracker and forge ports; evidence is the gatekeeper's, which an adapter names outright
  omnigent-agents: {plane: adapters, implements: [orchestrating-agents]}   # runner port
  operating-omnigent: {plane: adapters, implements: [orchestrating-agents]}   # runner port
  omnigent-telemetry: {plane: adapters}
  gh-quota: {plane: adapters}
  cloud-run: {plane: adapters, implements: [orchestrating-agents]}   # runs a command in a Claude cloud session; used by loop and omnigent (#4758)
  guards: {plane: adapters}   # the push guards git's pre-push hook runs; depends on nothing (#4756)
  agent-limits: {plane: adapters}   # a host resource cap; implements no port
  update-delta-audit: {plane: tooling}
  vendoring: {plane: tooling}

exceptions:
  gatekeeper -> engineering-loop: {reason: "land runs the loop's cloud_verifier.py env-sync after a landing that touches the cloud setup script (#989); the slot folder no longer names it (#4239)", removed_by: "#4259"}
  agent-hygiene -> omnigent-agents: {reason: "its sweep archives delivered Omnigent sessions through the runner's finish_delivered", removed_by: "#4604"}
  orchestrating-agents -> omnigent-agents: {reason: "it routes the Omnigent backend to the runner's skill, whose port it defines", removed_by: "#3910"}
  orchestrating-agents -> gatekeeper: {reason: "a verifier's `by_risk` entry matches the gate's own rating of its PR (`check rerun`), asked where that skill is installed and unrated where it isn't; the loop could pass the rating instead once it starts agents only through agents.py", removed_by: "#5012"}
  orchestrating-agents -> cloud-run: {reason: "its deprecated claude_cloud.py and claude_environments.py forwarders run the cloud-run skill's scripts for one release line", removed_by: "#3910"}
  gatekeeper -> github-tracker: {reason: "it loads the tracker's board.py from where the host installed it", removed_by: "#4605"}
```

## Package map

| Package | Plane | Holds |
|---|---|---|
| `chief-of-staff` | `supervision` | `chief-of-staff`, the cos-console mod |
| `loop` | `flow` | `engineering-loop` with its lead, worker and verifier roles and `loop.py` (`brief`, `release`); the skill keeps its name, so every `AGENTS.md` line and brief naming it keeps working |
| `gatekeeper` | `enforcement` | `gatekeeper`: the gatekeeper CLI and its GitHub adapter |
| `engineering` | `craft` | every craft skill above under `engineering/`, `browsing` |
| `agents` | `craft` | `orchestrating-agents`: one command that starts, messages, waits on, lists and closes agents, with or without Omnigent, its local and native backends, the loop config's reader and the job tracker; depends on nothing, used by `engineering`, `loop`, `omnigent` and `cloud-run` (#5011) |
| `cloud-run` | `adapters` | `cloud-run`: run a command in a Claude cloud session on a pushed head and get its exit code, set up and check the repo's cloud environment (`claude_cloud.py`, `claude_environments.py`); depends on `agents`, used by `loop` and `omnigent` (#4758) |
| `guards` | `adapters` | `guards`: the push guards (`push_merge_guard`, `hold_guard`) and their shell parser, git's pre-push hook for any agent or person, settings in `.agents/guards.yml`; ships to every target and depends on nothing (#4756) |
| `guards-hooks` | `adapters` | no skill: the Claude Code hooks of the guards (push-merge and hold wrappers, poll-loop, secret, approve), renamed from `gatekeeper-hooks` in #4756; an APM-only package (`target: claude`) depending on `guards` |
| `cloud-run-hooks` | `adapters` | no skill: the Claude Code hook of `cloud-run` (`cloud_run_guard`, sending a heavy test run to a cloud session); an APM-only package (`target: claude`) depending on `cloud-run` and `guards` (#4758) |
| `omnigent` | `adapters` | `omnigent-agents` (the runner backend and its driver), `operating-omnigent`, `omnigent-telemetry` |
| `github` | `adapters` | `github-tracker` (`github.md`, `board.py`, `labels.py`; `local.md` and `issue_batch.py` apply a split manifest to GitHub or to local ticket files), `gh-quota` (the logging gh shim and its report); `github-project-board-setup` |
| `resources` | `adapters` | `agent-limits` (the OS-level resource cap launcher, `oom-rerun` and the optional host queue `heavy`; each opt-in per machine) |
| `vendoring` | `tooling` | `vendoring` (the capability-pack tool and `ROUTINE.md`), `update-delta-audit` |
| `research`, `utilities`, `content`, `experimental` | `craft` (`overnight-run` `supervision`) | unchanged |

A package that ships no `SKILL.md` (a hooks package, a mod such as `cos-console`) has no
entry in the plane map, which lists skills only, so the table above is where its plane is
recorded; the test cannot check it.

## Repo policy and machine runtime

Two kinds of setting reach a loop, and they live apart:

- The repo's policy (`.gatekeeper.yml`): whether a change may build, queue or merge. It is
  `enforcement`'s, immutable for a PR, the same on every machine.
- The machine's runtime: how this host runs the work, such as the queue a heavy check waits in
  (the `resources` package's `heavy`, behind `GATEKEEPER_RUN_PREFIX`), a detached run's record,
  pid and log (`job.py`), the host's capabilities and its `loop.local.yml`. It is the host's
  resource management, the `adapters` plane: code behind a port that differs per machine, not a
  merge rule.

A merge gate runs each check behind the caller's `GATEKEEPER_RUN_PREFIX`; it never decides how a
host schedules it, and holds no slot, memory or host-settings code (#4757). The
`gatekeeper -> engineering-loop` exception below is land's env-sync call alone (#4259).

A package declares the packages it uses, and installing it installs them:

- Claude Code: `plugin.json` `dependencies` lists each by plugin name, which resolves in
  this marketplace.
- APM: `apm.yml` lists each as `git: kzarzycki/agent-skills/<package>` at the same
  release's tag (`ref: <package>-vX.Y.Z-dev`), which the release writes: apm matches no
  `^` range to a prerelease tag, so a range left a package installed alone unresolvable (#2767). A `path: ../<package>` entry would
  read the sibling folder, but `apm pack` refuses a package with one, and a consumer's
  `apm install --frozen` resolves it with the parent's range, which fails once the packages
  version apart. The git form needs each package's tag on the forge before a release that
  depends on it.

For one release line `engineering` keeps pulling the others in, so a project pinned to it
keeps working. A script that needs another package's skill finds it where the host
installed it (a sibling skill folder, a sibling plugin, or Claude Code's plugin cache) and
exits naming the skill to install when it is missing.

## Gatekeeper CLI

The gatekeeper answers one question, may this change take its next step, from proof on the
forge and the team's policy.

| Verb | Does |
|---|---|
| `check build\|queue\|merge` | whether the change may be built, enter a batching merge queue, or merge |
| `record approval\|verdict\|checks` | records a person's approval, a verifier report as a review, or a check pass on the head |
| `land [--wait]` | every merge proof, then marks the PR ready and merges it, pinned to the head |
| `report [--json]` | reads a verifier report as the gatekeeper does; `--json` prints its facts |
| `batch` | the batching queue's proof for one PR in a batch (today's verb) |

Exit codes, for every verb:

- `0`: allowed, or done.
- `1`: refused, with one line per missing proof.
- `3`: waiting (pending checks, a forge state not computed yet): run it again.

`brief` (a verifier pass's brief) and `release` (removes the assignee the loop added) are
flow operations, not gate decisions, so they are the loop's own script, `loop.py`, which
reads the PR and the issue through the gatekeeper's ports.

## Verifier report

The verifier writes its report once, for people to read. Its facts:

- the head SHA it reviewed;
- verdict counts (`VERDICT: <n> blocker, <n> major, <n> minor`);
- whether the spec is satisfied (`SATISFIED: yes|no`);
- the risk (`Risk: low|high — <reason>`);
- the findings, each under a heading with its severity;
- a question for the owner, when there is one.

`report --json` derives the JSON from that text; the agent never writes the JSON, so the
readable report and the machine one cannot disagree.

## Ports

The gatekeeper and the loop reach outside tools only through ports. An adapter implements
a port for one tool.

| Port | Asked |
|---|---|
| tracker | read an item, comment, set a label or state, its parent, its children, create one |
| forge | the PR for a branch, its head SHA, reviews on the head, checks, mark ready, merge pinned to the head |
| evidence | approvals, verdicts and check passes, keyed by head SHA |
| checks | run `changed`, `check`, `all`: an exit code and a log; no adapter, the commands themselves |
| runner | five runtime seams: `spawn` (start, message, list, close), `await` (child completion or failure wakeup), `watch` (external PR, CI, queue, or timer wakeup), `place` (capability matching against host/cloud offers), and optional `session_url` (generic `LOOP_SESSION_URL` -> `OMNIGENT_SESSION_URL`) |

GitHub implements tracker, forge and evidence (`github`). The runner port has peer
implementations with graceful degradation:

| Seam | Native Claude / T3code (`orchestrating-agents` native) | Plain Herdr (CLI / managed sessions) | Omnigent (host & cloud `omnigent-agents`) |
|---|---|---|---|
| `spawn` | Native background subagents, and another vendor's CLI as a tracked process | Managed multi-harness CLI sessions (Claude Code, Codex, etc.) | Host & cloud sessions across harnesses |
| `await` | In-session subagent turn-end notification (lost if parent exits) | Session peer list / turn completion while host is running | Server-side subscriptions, host and cloud alike: `subscribe: true` on `sys_session_create`, else `sys_session_subscribe` |
| `watch` | Foreground wait or manual resume (a closed local CLI cannot wake hours later) | Local foreground wait or user-triggered resume | Server-side `sys_pr_watch` (checks, labels such as `loop:dequeued`, reviews, merge, close) and `sys_reminder_set` timers |
| `place` | Single local host (matched against `~/.agents/loop.local.yml` `host:`) | Local host(s) managed by Herdr | Capability matching across online hosts (`GET /v1/hosts`; `required_capabilities` on `sys_session_create`) and cloud environments |
| `session_url` | None — cannot satisfy a project policy requiring a session URL | Optional (`LOOP_SESSION_URL` if a hosted wrapper exports it) | Canonical per-session URL (`OMNIGENT_SESSION_URL` / `LOOP_SESSION_URL`) |

## Swappable flow plane

The `flow` plane (`engineering-loop`) is an orchestrator, not a privilege boundary. Two
execution modes share the exact same `enforcement`, `craft`, and `adapters` contracts:

- **Mode A — Conversational lead (`engineering-loop`):** an agent session sequences intent,
  spec, worker, verifier, and land turns, waking on `await` and `watch` through its runner
  adapter.
- **Mode B — External deterministic workflow engine:** a state-machine or DAG workflow
  runner drives the same steps programmatically by calling `gatekeeper` (`check build`,
  `check merge`, `report`, and `land` all emit structured JSON with
  `--json` alongside exit codes `0`/`1`/`3`), passing the `craft` role briefs and
  contracts to `spawn` / `await`, and reacting to forge events directly.

All durable workflow state lives on the forge, never in a runner-local supervisor file: the
proofs the gate reads (approvals, verdicts, check records, holds, labels) under `enforcement`,
and the loop's bookkeeping (claims, `Owner:` and `Waiting on:` records, the issue `Session`
field), which no gate reads, under `flow` (#4679). A team can
move between Mode A and Mode B — or swap runner adapters — without rewriting repo policy,
gates, or `craft` skills.

## Policy keys

The gatekeeper's policy is `.gatekeeper.yml` at the repo root, pure YAML (#4039; the gatekeeper
skill's policy.md has every key):

- the rule sections: `spec`, `levels`, `loop`, `risk`, `verifier`, `plan`, `signoff`, `bot`, `land`, `select`, `timeouts`, `breakglass`, `incubating`, `issue_lint`, `mutate`;
- `checks`: the repo's check commands (`gate`, `steps`, `affected`, `acceptance` and the rest);
- `tracker`: the tracker's labels and board;
- `adapters: {tracker, forge, evidence}`: the adapter for each port.

The loop's operational config (backend, harnesses, cloud workers, placement) is not policy: it is
the symmetrical `loop.yml` and `loop.local.yml` pair (`~/.agents/` for the setup and this machine,
`<repo>/.agents/` for the repo and this checkout, whose local file its linked worktrees read too), which orchestrating-agents' `loop_config.py` resolves
layer first; its `workflow.stage_skills` names the skill for each loop stage (#4681). Where a step may run is no file's list of hosts: a repo declares what a step needs
(`land.needs`), and the loop matches it against each host's generic `capabilities` from Omnigent's
`GET /v1/hosts` (skipping a host with `placement: manual` or the `orchestration` capability unless it
is named), or, without Omnigent, against the `host:` block of `~/.agents/loop.local.yml` (#4040).
`land` itself checks only the environment it runs in, that `host:` block or a cloud session's route, and reads no
host list (#4683). The chief of staff's own supervision values are `cos.yml` in its home folder; it keeps no host table and no
model tiers.

Only the gatekeeper reads the policy, and only the team's file, so a local answer and CI's
agree. Agents read prose instructions, where a person's `CLAUDE.local.md` overrides the
team's: a person who skips a step through their agent skips it on their machine, and CI
still refuses the merge.

## Split manifest

A split stage turns one spec into child items. Its manifest lists each child item with:

- a title;
- its spec;
- what blocks it (the other items it waits for).

The manifest is a JSON file, by default `.scratch/<feature-slug>/split-manifest.json`. Titles are
the items' identities, so `blocked_by` names titles, and a title is unique within the manifest.
The manifest holds no labels, parent or tracker state: whoever applies it adds those.

```json
{
  "version": 1,
  "items": [
    {"title": "Expose account status", "spec": "Return the current account status from the API.", "blocked_by": []},
    {"title": "Render account status", "spec": "Show the account status in the dashboard.", "blocked_by": ["Expose account status"]}
  ]
}
```

The skill that splits only writes this file, so the same file works under the lead, which applies it
through the tracker (github-tracker's github.md, Publish an issue batch), and under a flow engine,
which applies it with its own ceiling and cycle checks. A practice skill decides how to split; it
never writes tracker state, since two writers of one state drift apart.
