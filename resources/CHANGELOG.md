# Changelog

## Unreleased

New entries are files in [changelog.d/](changelog.d/), one per issue, until a release moves
them here.

## 0.37.113 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.112 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.111 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.110 - 2026-12-20

- New `resources` package (adapters plane) with the `agent-limits` skill: the `agent-limits` launcher caps what a coding agent and everything it starts can use on a host (Linux `agents.slice` with MemoryHigh 70% and MemoryMax 80% of RAM and CPUWeight=50; macOS `taskpolicy -b`), and `oom-rerun` reruns a command once when the OOM killer ended it. Opt-in per machine; no existing package changes behaviour (#4760).
