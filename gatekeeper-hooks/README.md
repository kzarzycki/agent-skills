# gatekeeper-hooks

The gatekeeper's Claude Code PreToolUse hooks on Bash (`hooks/hooks-claude.json`): they refuse a `git push` of a merge
of the base into a PR that merges cleanly, a push or PR for a held (`loop:hold`) PR or issue, a heavy test run in a
host session with a cloud route, a command that prints the environment or a secret, and an approval recorded by a
worker, verifier or land session.

The push and hold rules are the gatekeeper's own: `hooks/push_merge_guard.py` and `hooks/hold_guard.py` are thin
wrappers that run the gatekeeper skill's `scripts/push_merge_guard.py` and `scripts/hold_guard.py`, which git's own
`pre-push` hook runs too, for any agent or person (the Push guards section of the gatekeeper skill's SKILL.md). `heavy_run_guard.py`,
`secret_env_guard.py` and `approve_guard.py` use the gatekeeper's shell parser, `scripts/_guard_common.py`. The hooks find the skill
where APM deployed it beside them (`.claude/skills/gatekeeper/`, `.agents/skills/gatekeeper/` or `apm_modules/`), or
the sibling `gatekeeper/` package in this repo; without it each hook prints one stderr line and allows.

The dependency runs one way: this package depends on `gatekeeper`, which depends on nothing, so the gatekeeper stays
usable by people, CI and any agent. It is a package of its own because APM 0.36 and later send every hook file in a
package to every target the package serves, and refuse to install a package whose hooks would newly reach Codex: its
`apm.yml` says `target: claude`, so APM deploys the hooks into `.claude/` and no Codex file, on every APM from 0.30.
`loop` and, for one release line, `engineering` pull it in; a project never names it.

It is an APM package only, with no Claude Code plugin manifest and no marketplace entry: Claude Code never loaded
`hooks-claude.json` (it is not the plugin hook file's name), and a manifest makes apm 0.39 deploy the package as a
native plugin, which would skip `.claude/settings.json`, where these hooks belong.

The hook scripts run on the consumer's own `python3` (macOS ships 3.9).

## Scope

- `secret_env_guard.py` runs on every Bash call, in every repo.
- `hold_guard.py` refuses only a push or PR whose PR or issue carries `loop:hold`.
- `approve_guard.py` refuses a command that runs the gatekeeper's `approve` (or `record approval`) while the session's
  `AGENT_ROLE`, or the last one the command assigns (as the shell runs it), is `land`, `worker` or `verifier`; an unset role, the owner's shell, passes
  (#4679). The gatekeeper itself reads no role, so a person or CI running `approve` is never refused.
- `push_merge_guard.py` acts in a gated repo (`.gatekeeper.yml` at its root) and skips a push when the developer
  turned the loop off (the line `Engineering loop: off` on its own in `AGENTS.local.md` or `CLAUDE.local.md`), or
  when the forge answers that no branch the push updates has an open PR into the base, so a spike branch is never
  nagged and a spike destination never exempts a PR branch pushed beside it.
- `heavy_run_guard.py` acts in a gated repo whose workers run in the cloud, and skips one whose developer turned the
  loop off. A legacy Markdown-only layout (`docs/agents/gatekeeper.md` or `docs/agents/loop.md` without
  `.gatekeeper.yml`) still fails closed in every guard but the secret one.

## As a git `pre-push` hook

Point git's `pre-push` hook at the gatekeeper skill's scripts, not these wrappers: the Push guards section of the
gatekeeper's SKILL.md has the `.pre-commit-config.yaml` entries. The wrappers still take `--git-pre-push` and run the same guard, so
a project wired to `hooks/push_merge_guard.py` keeps working while the gatekeeper skill is installed.

## A missing script does not block Bash

Each command in `hooks/hooks-claude.json` checks that its script exists and, when it does not, prints one stderr line
naming it (so a consumer whose install lost a guard knows it runs unguarded) and exits 0; when it does, it runs the
script and passes its exit code through, so a real block (exit 2) still blocks. The command is a
`[ -f script ] || echo ... >&2` warning, a `[ -f script ] || exit 0` test and a plain `python3 script`, with no brace
group or variable: apm 0.39.3 checks every
hook command for the script it runs, and drops (with a warning, and an install that still exits 0) one it cannot
verify. A PreToolUse hook that exits 2 blocks the call, and `python3 <missing file>` exits 2, so a bare command whose
file a package move deleted refused every Bash call.

`apm install` does not remove the entries a package wrote before it stopped shipping hooks (apm 0.39.1 leaves them
in `.claude/settings.json` and `.claude/apm-hooks.json`), and a `.pre-commit-config.yaml` keeps naming the old path. The
gatekeeper skill's `scripts/hook_sync.py`, which a project's agent sync runs after `apm install`, rewrites or drops
each such entry in the same run: across the rename from `engineering-hooks` its paths move to `gatekeeper-hooks`, and
`engineering` 0.35.10's `.claude/hooks/engineering/hooks/*.py` entries go (#4113). A project whose agent sync predates
it runs `python3 .agents/skills/gatekeeper/scripts/hook_sync.py` (or `.claude/skills/...`) once after its install.
