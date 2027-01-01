# guards-hooks

The Claude Code PreToolUse and PostToolUse hooks on Bash and Read (`hooks/hooks-claude.json`) of the pack's guards. It is an APM package of its
own (`target: claude`) that depends on the `guards` skill package, which ships the push guards' scripts to every target:
APM 0.36 and later send every hook file in a package to every target the package serves and refuse hooks that would
newly reach Codex, so the hooks cannot share a package with scripts a Codex-only project needs for git's pre-push hook.
`loop` and, for one release line, `engineering` pull it in; a project never names it. It has no Claude Code plugin
manifest and no marketplace entry: a manifest makes apm 0.39 deploy the package as a native plugin, which would skip
`.claude/settings.json`, where these hooks belong. The scripts run on the consumer's own `python3` (macOS ships 3.9).

Claude Code is given one command per event and matcher: `hooks/dispatch.py PreToolUse Bash`, `hooks/dispatch.py PreToolUse Read`
(the `Read|read_file` matcher), and `hooks/dispatch.py PostToolUse Bash`. It caches those registrations for a session's life, so they name no guard: `dispatch.py`
reads from disk, on each call, which guards run (its `GUARDS` table) and runs them all at once, each in its own process
with its own time limit. A guard that `apm install` adds, fixes or removes acts on the next call of a running session,
with no `/reload-plugins`. To add a guard, add its file to `hooks/` and its line to `GUARDS`; `hooks-claude.json` stays as
it is unless the guard needs an event or matcher it doesn't list.

| Hook | Refuses / acts on |
|---|---|
| `hooks/push_merge_guard.py`, `hooks/hold_guard.py` | thin wrappers that run the `guards` skill's scripts of the same name |
| `hooks/poll_loop_guard.py` | a hand-written `while`/`until` poll loop or long `sleep` in a gated repo (the shared loader of the wrappers' `guards` skill lookup); the heavy-run hook is the `cloud-run-hooks` package's `cloud_run_guard` since #4758 |
| `hooks/leak_guard.py` | an outbound `gh issue`/`gh pr` post or `gh api` field whose body or title names a home path or a deny-list term (runs the `guards` skill's `leak_guard.py --hook`; `leak_guard: off` in `.agents/guards.yml` turns it off) |
| `hooks/mega_file_guard.py` | a `Read`/`read_file` with no line range of a text file over 100,000 bytes or 2000 lines, naming the `smart_read.py` and line-range reads instead (`mega_file: off` in `.agents/guards.yml` turns it off) |
| `hooks/secret_env_guard.py` | a command that prints the environment or a secret |
| `hooks/secret_output_redact.py` | PostToolUse on Bash: redacts private key blocks and long base64 blobs from Bash output via `updatedToolOutput` (defense in depth; telemetry still captures original output) |
| `hooks/approve_guard.py` | an approval recorded by a worker, verifier or land session |

The hooks find the skill where APM deployed it beside them (`.claude/skills/guards/`, `.agents/skills/guards/` or
`apm_modules/`), or the sibling `guards/` package in this repo; without it each hook prints one stderr line and allows.

## Scope

- `mega_file_guard.py` runs on every `Read` and `read_file` call, in any directory.
- `secret_env_guard.py` and `secret_output_redact.py` run on every Bash call, in every repo.
- `hold_guard.py` refuses only a push or PR whose PR or issue carries `loop:hold`.
- `approve_guard.py` refuses a command that runs the gatekeeper's `approve` (or `record approval`) while the session's
  `AGENT_ROLE`, or the last one the command assigns (as the shell runs it), is `land`, `worker` or `verifier`; an unset
  role, the owner's shell, passes (#4679). The gatekeeper reads no role, so a person or CI running `approve` is never refused.
- `poll_loop_guard.py` acts in a gated repo, and skips one where `poll_loop: off` is set in `.agents/guards.yml` or `guards.local.yml` (the prose line `Engineering loop: off` is no longer read, #4595), or whose branch `ignore_branches` names. A legacy Markdown-only layout (`docs/agents/gatekeeper.md` or `docs/agents/loop.md` without
  `.gatekeeper.yml`) still fails closed in every guard but the secret one.


## A missing script blocks nothing

Each command in `hooks/hooks-claude.json` checks that `dispatch.py` exists and, when it does not, prints one stderr line
naming it and exits 0; `dispatch.py` does the same for each guard. A guard's block (exit 2), its stderr and its JSON answer
pass through, so a real block still blocks, and a guard that crashes or runs out of time turns no other off. apm 0.39.3 checks every hook command for the script it runs, and drops one it cannot verify.

## Moving from `gatekeeper-hooks` and the gatekeeper's scripts

`apm install` does not remove the entries a package wrote before it stopped shipping hooks, and a
`.pre-commit-config.yaml` keeps naming the old path. The gatekeeper skill's `scripts/hook_sync.py`, which a project's
agent sync runs after `apm install`, rewrites each such entry in the same run: `.claude/hooks/gatekeeper-hooks/hooks/*`
becomes `.claude/hooks/guards-hooks/hooks/*`, or is dropped where the installed `dispatch.py` already runs that guard, and a pre-push hook naming the gatekeeper's `scripts/hold_guard.py` or
`scripts/push_merge_guard.py` moves to the `guards` skill's copy, never dropped. [MIGRATING.md](../MIGRATING.md) has the rows.
