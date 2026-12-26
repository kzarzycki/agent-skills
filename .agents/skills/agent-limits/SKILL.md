---
name: agent-limits
description: Cap what coding agents and everything they start can use on a host, at the OS level - the agent-limits launcher (a systemd slice on Linux, background priority on macOS), oom-rerun, which reruns a gate step once when the OOM killer ended it, and heavy, an optional host queue the gatekeeper's checks wait in. Use when a heavy agent run takes a host offline, when parallel gates overload a host, when setting up a machine for agents, or when wrapping a gate run.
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
  - macOS: `taskpolicy -b` (background CPU and disk priority, inherited by children), under a
    watchdog: the child runs in its own process group (never `RLIMIT_AS`, which breaks JVM, Swift
    and Node), and the launcher polls every `AGENT_LIMITS_WATCHDOG_INTERVAL` seconds (default 3).
    Memory pressure `warn` is said once and kills nothing. Pressure `critical`, host swap over
    `AGENT_LIMITS_MAX_SWAP_USED_MB` (default `queue.memory.max_swap_used_mb`), or the group's
    resident memory over `AGENT_LIMITS_MEMORY_MAX_MB` sends the group SIGTERM, SIGKILL after
    `AGENT_LIMITS_KILL_GRACE` seconds (default 10), prints an `agent-limits: oom-kill {json}`
    line, writes it to the file `OOM_RERUN_MARKER` names, and exits 86, which `oom-rerun` reruns once.
  - `AGENT_LIMITS_MEMORY_HIGH` and `AGENT_LIMITS_MEMORY_MAX` override the two sizes (any systemd
    size, `6G` or `75%`); there is no config file.
  - `--show` prints the backend, the limits it would apply and what `agents.slice` holds now, and warns when the host has no
    swap (`MemoryHigh` then frees only file cache, so pressure turns into kills sooner).
  - It does what it is told and nothing else: no detection of sandboxes, containers or other
    limits. With the OS mechanism missing it exits 3 with one line naming the piece, since running
    without limits by surprise is the failure this exists to prevent.
- [scripts/oom_rerun.py](scripts/oom_rerun.py): `oom-rerun <command...>` runs the command and
  reruns it once, saying so in one `oom-rerun:` line on stderr, when it exited 137 and the
  slice's `memory.events` `oom_kill` count rose during the run, or exited 86 with the marker the
  macOS watchdog of agent-limits writes. Any other failure, or a host whose
  `memory.events` is unreadable, is never rerun. A caller wraps a gate run in it; the gatekeeper
  takes no part. `OOM_RERUN_MEMORY_EVENTS` names another `memory.events` file.
- [scripts/heavy.py](scripts/heavy.py): `heavy [--plan] [--needs-mb N] [--] <command...>`, the host queue, off
  unless `~/.agents/resources.yml` sets `queue`, each part on by itself:

  ```yaml
  queue:
    slots: 2                  # at most this many heavy runs at once on the host
    memory:                   # wait while another heavy run runs and memory is past a limit
      min_available_mb: 4096
      max_swap_used_mb: 2048
    lock_dir: /Users/Shared/agent-queue   # optional: one queue folder for every local account
  ```

  - `queue.lock_dir` (an absolute path, `~` expanded) holds the slot and run-marker files in place
    of `${XDG_CACHE_HOME:-~/.cache}/gatekeeper/`, so two OS accounts on one machine share one count.
    It is created mode 1777 when missing, files are opened mode 0666 whatever the umask, and a
    pid that answers `EPERM` to a signal-0 probe is a live process of another account, never stale.
    Every account sets the same `lock_dir` in its own `~/.agents/resources.yml`.
  - On macOS a run also waits while another heavy run holds the queue and the kernel's memory
    pressure is `warn` or `critical` (`sysctl kern.memorystatus_vm_pressure_level`, else
    `memory_pressure -Q`), naming the level and the compressor's size (`vm_stat`) in the wait line.

  - `queue.slots` takes the first free `${XDG_CACHE_HOME:-~/.cache}/gatekeeper/gate.<n>.lock` (the
    files older packs use, so old and new packs on one host share one count), exports
    `LOOP_GATE_SLOT_HELD` and `GATE_JOBS` (the cores over the slots), and waits, saying so every
    minute, while every slot is held.
  - `queue.memory` reads free memory from the nearest cgroup that caps it (from the process's own
    cgroup up to the first whose `memory.max` is not `max`: `agents.slice`, where agent-limits puts
    the cap), else the host's, so a run is never admitted into room the slice would kill it in. A run
    with nothing else running starts at once. Without `slots` it takes no slot.
  - `--needs-mb N` says how much free memory this run needs, such as `heavy --needs-mb 6000 --
    <command>` for a large build: it replaces `min_available_mb` for that run, on a queue with
    `slots` or `memory` set. A run with nothing else running still starts at once.
  - It takes a host child's `LOOP_HEAVY_LOCK` first, runs a command nested in an admitted run at
    once, and becomes the command, so the queue stays held until everything the command started exits.
  - `--plan` prints what the queue would do. The machine keys it replaced (`host.heavy_wrapper`,
    `host.min_available_mb`, `host.max_swap_used_mb`, `host.load_wait_seconds`) are refused with one
    line naming their new home (MIGRATING.md).
  - The gatekeeper runs each check behind `GATEKEEPER_RUN_PREFIX`; `agent-limits` sets it to
    `heavy.py` for the agent it starts when `queue` is set (a prefix already set is kept). Without the
    launcher, set it yourself: `export GATEKEEPER_RUN_PREFIX="python3 <this skill's folder>/scripts/heavy.py"`.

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

A machine whose agents share the slice cap and still run gates in parallel sets `queue` in
`~/.agents/resources.yml` too: the queue's memory check reads the slice's room, so it holds a gate
back before the cap would kill one. That file is outside every repo, so no project sees the change.
