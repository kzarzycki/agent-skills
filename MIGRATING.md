# Migrating

One row per moved or renamed key, path or package, newest first. A refusal names the row's replacement.

| Since | Was | Now | What refuses the old one |
|---|---|---|---|
| #4756 | package `gatekeeper-hooks` | package `guards` (depends on nothing) | `hook_sync.py` rewrites `.claude/hooks/gatekeeper-hooks/hooks/*` entries to `.claude/hooks/guards/hooks/*` |
| #4756 | pre-push hook `…/gatekeeper/scripts/hold_guard.py --git-pre-push` | `.claude/hooks/guards/hooks/hold_guard.py --git-pre-push` | `hook_sync.py` moves the entry; the gatekeeper ships no guard script, so a stale path fails loudly instead of the guard going off. A template repo's `_precommit_hooks.yml.jinja` takes the same two path updates (`push_merge_guard.py` likewise) |
| #4756 | `.agents/loop.yml` `loop.ignore_branches` (and `loop.local.yml`) | `.agents/guards.yml` `ignore_branches` (and `guards.local.yml`) | `loop_config.py check` refuses `loop.ignore_branches`, naming `.agents/guards.yml` |
