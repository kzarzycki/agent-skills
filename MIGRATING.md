# Migrating

One row per moved or renamed key, path or package, newest first. A refusal names the row's replacement.

| Since | Was | Now | What refuses the old one |
|---|---|---|---|
| #4756 | package `gatekeeper-hooks` | package `guards-hooks` (Claude hooks only), which depends on the new skill package `guards` | `hook_sync.py` rewrites `.claude/hooks/gatekeeper-hooks/hooks/*` entries to `.claude/hooks/guards-hooks/hooks/*` |
| #4756 | pre-push hook `.agents/skills/gatekeeper/scripts/hold_guard.py --git-pre-push` (and `push_merge_guard.py`) | `.agents/skills/guards/scripts/hold_guard.py --git-pre-push` (and `push_merge_guard.py`), every target | the gatekeeper ships no guard script, so a stale path fails loudly instead of the guard going off; `hook_sync.py` moves the entry. A template repo's `_precommit_hooks.yml.jinja` takes the same path update |
| #4756 | `.agents/loop.yml` `loop.ignore_branches` (and `loop.local.yml`) | `.agents/guards.yml` `ignore_branches` (and `guards.local.yml`) | `loop_config.py check` refuses `loop.ignore_branches`, naming `.agents/guards.yml` |
