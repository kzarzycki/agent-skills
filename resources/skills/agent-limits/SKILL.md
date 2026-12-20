---
name: agent-limits
description: Cap what coding agents and everything they start can use on a host, at the OS level - the agent-limits launcher (a systemd slice on Linux, background priority on macOS) and oom-rerun, which reruns a gate step once when the OOM killer ended it. Use when a heavy agent run takes a host offline, when setting up a machine for agents, or when wrapping a gate run.
metadata:
  requires: "python3"
---

# agent-limits

One heavy run (a compiler, a test suite) can take all the memory of a host and put it offline.
The launcher puts a cap in front of the agent command, so everything the agent starts inherits it,
whichever agent CLI it is. It is opt-in per machine: nothing in the pack calls it, and a repo or
host that does not use it behaves as before.

## Files

- [scripts/agent_limits.py](scripts/agent_limits.py): `agent-limits [--show] [--] <command...>`.
  - Linux: `systemd-run --user --scope --slice=agents.slice`, `MemoryHigh` 70% and `MemoryMax`
    80% of total RAM (pressure slows agents before anything is killed), `CPUWeight=50`, set on the
    slice with `systemctl --user set-property --runtime`, so all agents on the host share one cap
    (the last launcher to start sets it, so keep the overrides the same across shells).
  - macOS: `taskpolicy -b` (background CPU and disk priority, inherited by children). No memory
    cap: macOS compresses and swaps instead of killing.
  - `AGENT_LIMITS_MEMORY_HIGH` and `AGENT_LIMITS_MEMORY_MAX` override the two sizes (any systemd
    size, `6G` or `75%`); there is no config file.
  - `--show` prints the backend, the limits it would apply and what `agents.slice` holds now, and warns when the host has no
    swap (`MemoryHigh` then frees only file cache, so pressure turns into kills sooner).
  - It does what it is told and nothing else: no detection of sandboxes, containers or other
    limits. With the OS mechanism missing it exits 3 with one line naming the piece, since running
    without limits by surprise is the failure this exists to prevent.
- [scripts/oom_rerun.py](scripts/oom_rerun.py): `oom-rerun <command...>` runs the command and
  reruns it once, saying so in one `oom-rerun:` line on stderr, when it exited 137 and the
  slice's `memory.events` `oom_kill` count rose during the run. Any other failure, or a host whose
  `memory.events` is unreadable, is never rerun. A caller wraps a gate run in it; the gatekeeper
  takes no part. `OOM_RERUN_MEMORY_EVENTS` names another `memory.events` file.

## Setup

APM installs no command on `PATH` (a pack script is run by its path, as `scripts/gate-slot` is in a
project), so one line per user names the script: in the shell rc file,
`alias claude='python3 <this skill's folder>/scripts/agent_limits.py claude'`, the same for
other agent CLIs; every new shell, tmux pane included, then starts agents with limits. For
`oom-rerun`, put `python3 <this skill's folder>/scripts/oom_rerun.py` in front of the gate command.

| Setup | What to do |
|---|---|
| Plain shell, tmux | the alias above |
| Omnigent | set `host.session_slice.name: agents.slice` and do not wrap the agent: Omnigent already moves its sessions into the slice |
| bwrap | wrap `agent-limits` from outside |
| herdr, t3code | put `python3 <this skill's folder>/scripts/agent_limits.py <agent>` where the tool takes the agent launch command (its own setting; check its docs, since this pack does not ship them) |
| Docker, K8s | do not use it: set `--memory` and `--cpus` or pod limits, since the container runs in the runtime's cgroup, not the caller's |

A machine that takes the cap also turns the loop's host slots off in its own
`~/.agents/loop.local.yml` (`host.heavy_wrapper: none`, memory admission keys unset); that file is
outside every repo, so no project sees the change.
