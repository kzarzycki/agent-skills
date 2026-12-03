# Host slots

- **One heavy gate per host slot.** Leads on one host share its cores, and gates run at
  once slow every one of them several times over and starve new sessions of the capacity
  to start. So the project's test part runs behind a host-wide slot that every worktree
  shares: the template's `scripts/gate-slot`, or, in a project without it, a lock on a file
  of the same set, `${XDG_CACHE_HOME:-~/.cache}/engineering-loop/gate.<n>.lock`, around its heavy check (a lock
  frees itself however the run exits). The host has `<N>` slots, `gate.1.lock` to `gate.<N>.lock`: `GATE_SLOTS`
  when it is a whole number from 1; else, where loop.md states what one run of its heaviest gate costs, `Gate cost:
  <cores> cores, <GB> GB` (optional `, reserve <GB> GB`, by default a quarter of the host's total memory, at least
  4 GB), the smaller of the cores ÷ the cost's cores and (total memory − reserve) ÷ the cost's GB, at least 1, since
  a gate that starts a database runs out of memory before cores; without the line, a third of the cores, at least 1.
  Total memory, never available memory, so the count never moves between runs and a waiter never waits on a slot
  that no longer exists. `approvals.py heavy --plan` (the template's `gate-slot --plan`) prints the count and the
  limit that set it, and a wait for a slot says the same line. A run takes the first
  free one and waits, saying so once, only when every one is held; `GATE_SLOTS=1` keeps one heavy gate on the host
  at a time, for a project whose gate needs the whole host, and `GATE_SLOTS=off`, for a person alone on a machine
  of their own, runs every command with no lock. A parallel runner takes the `GATE_JOBS` it exports (the
  cores free at start), never `-n auto` or a fixed count, and never more than the host's cores divided by `<N>`,
  since `<N>` gates load the host at once and a larger share each would oversubscribe it.
  A land's gate step holds the landing lock while it waits, which stops every other land, so it takes a freed slot
  ahead of a waiting PR gate: a waiting land holds a shared lock on `gate.land.lock`, and a PR gate that finds it
  takes no slot until no land waits. A project's own wrapper takes the same care: it skips its lock when
  `LOOP_GATE_SLOT_HELD` names any `gate.<n>.lock` of that directory, not only `gate.1.lock`, since a gate under slot 2
  would otherwise hold two; one that waits in a plain blocking `flock` is woken by the kernel ahead of a polling
  gate, so a project that wants a land to go first has its wrapper take its slot the way `approvals.take_slot` does
  (this repo's `tools/gate_slot.py`). With one slot a land blocks in the kernel too, so it competes evenly with a
  wrapper's `flock`.
  The cost of polling is that a gate waiting in a plain `flock` on the same file is woken by the kernel ahead of a
  `local-ci` or `mutate.py` run that polls, so on a host shared with a project whose wrapper blocks that way, its
  runs go first; a project that minds has its wrapper take its slot as `take_slot` does.
  `test:changed` while iterating and the lint parts stay outside the slot. `approvals.py`'s
  `local-ci` and `land` take a slot's lock around each gate step they run and set
  `LOOP_GATE_SLOT_HELD` to its path, as `mutate.py` does (both through one function, `approvals.take_slot`), so a wrapper under them that finds
  the variable naming its lock takes none, since it would wait on its own parent.
  Beside it runs a short lane, a lock on `${XDG_CACHE_HOME:-~/.cache}/engineering-loop/gate.short.lock`, which
  a job expected to finish within the policy's `short_seconds` (Settings, default 120) takes instead of the
  heavy one, so a two-minute job waits only for another short job, never behind a long gate: at most one heavy
  and one short job load a host at once. A short-lane run that goes past `short_seconds` prints one overrun
  line, so a job wrongly declared short shows in its log; `short_seconds: 0` turns the lane off and every job
  takes the heavy slot. `mutate.py` measures rather than declares: it runs the tests once on the unmutated head
  in the short lane and keeps the patches there only when that run passed within `short_seconds`.
  The slot limits how many heavy steps run at once; the heavy wrapper limits what each takes. A host turns it on with
  one line in `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host`, a `heavy_wrapper = <prefix>` line (`key = value` lines, so later host settings share the file), a command prefix (`systemd-run --user
  --scope --quiet --slice=loop-heavy.slice -p CPUQuota=400% -p MemoryMax=6G --`), and every heavy step then runs under
  it: each gate step of `local-ci` and `land`, the `pre_land` check, `mutate.py`'s test runs, and any command run as
  `uv run <gatekeeper>/scripts/approvals.py heavy <cmd>` (which also takes a host gate slot, exports
  `LOOP_GATE_SLOT_HELD` so nested `heavy` calls reuse it, and holds the slot until the command's process group exits via
  `scripts/job.py`). The same host config also supports `orchestration_host = true` (makes `heavy` and `heavy --check`
  refuse with `machine_exit` unless `--override <reason>` is passed and logged), `max_load_1m` (waits while 1-minute
  load exceeds the ceiling), `min_available_mb` and `max_swap_used_mb` (gates a second concurrent job when another slot
  is held, never holding back a single job on an idle host), and `load_wait_seconds` (bounds the wait, freeing the slot
  and exiting with `machine_exit`). Without the file every step runs as before; a prefix
  that can't run (its command not on `PATH`, or `<prefix> true` failing) prints one line and runs the step unwrapped,
  so the gate never fails for it, and a wrapped step carries `LOOP_HEAVY_WRAPPED=1`, so a heavy call under it adds no
  scope of its own. Limits given on the scope cap each step alone; `systemctl --user set-property loop-heavy.slice
  CPUQuota=… MemoryMax=…` caps all of them together. A database server's backend runs in the server's own cgroup,
  so wrapping its client caps only the client.
