# Changelog

## Unreleased

New entries are files in [changelog.d/](changelog.d/), one per issue, until a release moves
them here.

## 0.37.115 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.114 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.113 - 2026-12-20

- `heavy`, an optional host queue in the `agent-limits` skill (#4757): `queue.slots` in `~/.agents/resources.yml` caps how many heavy runs a host has at once (the same `gate.<n>.lock` files older packs use) and `queue.memory` holds a run while another one runs and free memory, read from the nearest cgroup that caps memory (`agents.slice`'s `memory.max` minus `memory.current`), else the host's, or swap is past its limit. Each is off when absent. `agent-limits` exports `GATEKEEPER_RUN_PREFIX` naming `heavy` when `queue` is set, so the gatekeeper's checks wait in the queue with no other step.

## 0.37.112 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.111 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.110 - 2026-12-20

- New `resources` package (adapters plane) with the `agent-limits` skill: the `agent-limits` launcher caps what a coding agent and everything it starts can use on a host (Linux `agents.slice` with MemoryHigh 70% and MemoryMax 80% of RAM and CPUWeight=50; macOS `taskpolicy -b`), and `oom-rerun` reruns a command once when the OOM killer ended it. Opt-in per machine; no existing package changes behaviour (#4760).
