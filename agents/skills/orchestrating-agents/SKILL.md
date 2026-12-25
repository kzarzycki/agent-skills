---
name: orchestrating-agents
description: Start, message, wait on, list and close agents with one command, agents.py, with or without Omnigent - it picks the harness and model from the loop config, and another vendor's CLI runs as a tracked process - with reports as files and questions as files. Use when starting a child agent such as a worker, verifier or lead, waiting on or collecting the agents you started, or choosing which harness, model or backend runs them. Operating or repairing a runner backend itself belongs to that backend's operations skill.
---

# Orchestrating agents

## Five runtime seams

Every orchestration backend implements the same five runtime seams (with honest graceful
degradation where a local runtime lacks an always-on server):

1. **`spawn`** (start, message, list, close): create a child session with its role brief,
   send follow-ups, enumerate live sessions, and close finished ones.
2. **`await`**: deliver a child's completion, question, or failure back to whoever started
   it (this covers both direct `wait` calls and the legacy child-observing `watch` verb in
   existing backend docs).
3. **`watch`**: wake the caller on external events outside any child session (PR checks
   settling, queue evictions, merges, or timers) — distinct from child completion (`await`).
4. **`place`**: match a step's required capabilities (OS, tool, cloud environment) against
   available local, remote, or cloud hosts.
5. **`session_url`** *(optional)*: expose a canonical URL for the running session via
   `LOOP_SESSION_URL` (with `OMNIGENT_SESSION_URL` as the Omnigent-specific export) when
   the runtime hosts durable sessions; local-only CLIs leave it unset.

| Seam | Native Claude / T3code | Plain Herdr (CLI / managed sessions) | Omnigent (host & cloud) |
|---|---|---|---|
| `spawn` | Harness background subagents, and another vendor's CLI as a tracked process | Managed CLI sessions (Claude Code, Codex, etc.) | Host & cloud sessions across harnesses |
| `await` | In-session subagent notification (ends if parent exits) | Live session peer/completion tracking while host runs | Server-side subscriptions, host and cloud alike: `subscribe: true` on `sys_session_create`, else `sys_session_subscribe` |
| `watch` | Foreground wait or manual resume (closed local CLI cannot wake offline) | Foreground wait or user-triggered resume | Server-side `sys_pr_watch` (checks, labels such as `loop:dequeued`, reviews, merge, close) and `sys_reminder_set` timers |
| `place` | Single local host (`~/.agents/loop.local.yml` `host:`) | Local host(s) managed by Herdr | Capability-matched placement across hosts (`GET /v1/hosts`; `required_capabilities` on `sys_session_create`) and cloud envs |
| `session_url` | None — cannot satisfy a policy requiring a session URL | Optional (`LOOP_SESSION_URL` when hosted) | Canonical per-session URL (`OMNIGENT_SESSION_URL` / `LOOP_SESSION_URL`) |

Both a conversational orchestrator (an agent lead) and an external deterministic workflow
engine can drive these same five seams, sharing the same role briefs, enforcement checks,
adapters, and durable forge state (claims, approvals, verdicts, and labels live on the
forge, not in local supervisor files). An always-on server adapter upgrades `await` and
`watch` without changing any caller's workflow or role briefs; a closed local CLI cannot
receive background wakeups hours later, so it falls back cleanly to foreground waits or
resuming on the next user turn.

## Starting an agent

One command, whichever backend runs it. `scripts/agents.py` makes every choice and writes the brief; the backend only runs
the agent. Run it with `python3` (standard library; a `scripts/` path is relative to this skill's folder):

| Command | Does |
|---|---|
| `agents.py start --role <R> [--pr N] [--harness H] [--model M] [--effort E] [--author SIG] [--title T] [--workspace DIR] <brief> <report>` | chooses the harness, model and effort, writes the brief to `<report>.agent-brief.md` and starts the agent, printing its `id`. For your own harness without Omnigent it starts nothing and prints the brief's path and the model: start a native subagent with them |
| `agents.py wait <id> [--timeout S]` | exits 0 with the report, 1 when it failed, 3 with `<report>.question`, 4 while a local agent still runs (call it again) |
| `agents.py message <id> <file or text>` | goes on with the agent's conversation, for a new report: an answer, or a follow-up. A local CLI takes one once it has ended; its earlier report stays as `<report>.<n>` |
| `agents.py list` | the agents started here and not closed |
| `agents.py close <id>` | stops the agent and everything it started |

`<brief>` holds the task's specifics only (a file or the text), since the brief adds the role file, the report and question
paths and the rules on both. `--role` is `lead`, `worker`, `verifier` or `helper`, or a role file. `--author` is the
signature of who wrote what a verifier reads (`<harness>/<model>/<effort>`): the start says when the verifier shares that
family, and refuses it only where the repo's policy requires another.

What it starts comes from the loop config ([references/loop-config.md](references/loop-config.md), read it before changing
that): `harnesses:` is what the developer permits, `agents.<role>` what is preferred, so a preferred harness outside the list
is skipped and a `--harness` outside it refused. The list is checked again before each launch, a message's too.
`scripts/choice.py` is that choice, `scripts/loop_config.py` the config's reader (`from_env.py` beside it tells it the
invoking harness), and `scripts/job.py` starts, inspects and stops a detached run.

## Backend

The backend is the first that holds: a pin in the project's instructions (under the engineering loop, loop.md's line
`Orchestration backend: <name>`); the same line in the developer's personal instructions; the loop config's `backend:`; the
session you run in, read from its environment (`OMNIGENT=1` is omnigent, `HERDR_ENV=1` is herdr); else local. `agents.py`
reads the last three; a pin is yours to read, so where one names another backend than the config, use that backend's own file:

- local: [backends/native.md](backends/native.md). Your own harness is a native subagent, another vendor's a tracked CLI process.
- omnigent: the `omnigent-agents` skill (in the `omnigent` package), for what `agents.py` leaves out: other hosts, watching
  PRs, approving prompts, broadcasts.
- herdr-link: [backends/herdr-link.md](backends/herdr-link.md), with its MCP link tools; `agents.py` refuses there (plain Herdr
  users running Claude Code or other CLIs drive sessions with Herdr's CLI directly under the same five seams above).

What stays different without Omnigent:

| | Omnigent | Local |
|---|---|---|
| Wakes the lead when a child ends | always | only while the lead's session is open |
| Watches PRs and CI | in the background | the lead waits in its turn |
| Runs on | hosts and cloud | this machine; cloud commands through `scripts/claude_cloud.py` |
| Waiting, messaging, closing | `agents.py` | `agents.py` for a CLI process, the harness's own tools for a native subagent |
| You see the agent | web page | the harness's subagent view, or a log file |

Only that line names a backend: an instruction about which CLI or model to use is not one, and never turns a child into a
separate process outside the backend, since nothing then lists, watches or closes it. This skill's
`scripts/omnigent_agent.py`, the Omnigent driver's former path, runs the `omnigent-agents`
skill's for one release line, after a deprecation line on stderr: call that one.

Omnigent's file adds an operation that **approves** a child's pending approval prompt
(`approve`), on whatever authority the project's instructions give, and one that **broadcasts** one
message to many sessions at once (`broadcast`); a short read-only check or setup step on another host runs over SSH through `ssh --why` (never what the rule *Host work* lists), which turns the host's SSH
check into an owner card.

## Rules

- **Reports are files.** An agent writes its report to a file and sends only the path to
  whoever started it, through the backend's message operation, then stops. It writes the
  report path once, at the end: whoever waits takes that file as the final report, so
  progress notes go to another file. Text left in
  its own session reaches nobody. A report names each agent's model, and returns only
  what the next step needs; the agent cleans up what it created first, and only that: a
  process it stops by the pid or process group it saved at launch, or by a pattern holding its
  own worktree path once each match's working directory is checked, never by a `pkill -f` or
  `killall` pattern other agents share, since that kills their runs too.
- **Questions are files.** A child never asks the owner, who is not watching it: it
  writes its question to `<report>.question`, replies with that path and stops. Whoever
  started it answers from the brief, the spec and the owner's stated intent, asks the owner
  only when none of them settles it, and sends the answer to the same child.
- **A wait wakes you, or you stay in the turn.** A harness wakes a session only for its own
  background tasks (Claude Code's `run_in_background` or Monitor, Codex's equivalent), a child's
  turn end through the backend, or a message, never for a process it does not track, and a cloud
  session not even for a native subagent it started. So a long
  build, test, gate or land runs as a harness-tracked background task, whose exit wakes you (not in a claude-cloud session, which no finished background task wakes: it waits in the foreground); or
  detached with a wrapper that tells you when it ends (the `omnigent-agents` skill's `wait-for
  --notify` with `LOOP_NOTIFY` set); or you wait on it in the same turn (`wait-for --log <log>
  --pid <pid file>`, called again on `still running`, or a cloud subagent's result). Never end a
  turn waiting on a bare pid, a log or, in a cloud session, a subagent, since nothing re-invokes
  you when it ends.
- **Whoever starts a child collects it.** Keep a wait or a watch on each child you start,
  read its report before you report yourself, and close it once its report is in; never
  end your own work while one is still out, since its report then reaches nobody.
- **A dead child is resumed, not replaced.** A child that died before its report (a crash, a
  closed terminal, a lost runner) still holds its context and half-done work, the cheapest way
  to finish: resume it in place where the backend keeps its session (Omnigent: `relay
  --unarchive <session> <message>`, the command its failure line names with the session's id),
  and start a fresh child only once that resume fails, or where the backend keeps nothing to
  resume (a herdr-link peer gone from its list). A follow-up pass with a new brief (a fix round,
  a merge of the base) is a fresh child, since its brief changed, not a dead one.
- **A taken result archives its session, at one point.** `run`, `wait` and `reap` all
  finish a session through the script's `finish_delivered`, so none has its own rule. A session stays
  open when it is kept (`--keep`, a `--pr` worker whose PR is open, an open question card, a pending prompt, background work);
  a lead is archived by `reap <session>` from
  whoever started it, once it has its result; a named `reap` also finishes a session carrying `omni.keep`. An unarchive covers a follow-up.
  A run that ended failed, cancelled or errored counts as finished too; an `omnigent.keep` label holds
  nothing, since only an open card keeps a session; and archiving a parent finishes its children, bar one
  that is running, holds a card or is kept.
- **Cloud GitHub writes.** A cloud lead needs the target repo attached to its session with push access (a call to any other repo answers 403 "not enabled for this session"), and the proxy refuses commit-status and `check-runs` writes on every repo: report a gate result in a PR comment or a pushed ref, never a status.
- **Host work.** Builds, tests, gates, lands and `git push` for another host run in a session there or in a cloud session, never over `ssh`.
