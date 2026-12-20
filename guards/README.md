# guards

The pack's guards, a package of their own that **depends on nothing**: not on `gatekeeper`, not on `loop`. They are not
merge decisions, so the gatekeeper ships no guard script (#4756). Two of them (`push_merge_guard`, `hold_guard`) also run
as plain git `pre-push` hooks, for people as much as agents; all of them are Claude Code PreToolUse hooks on Bash
(`hooks/hooks-claude.json`).

| Guard | Refuses |
|---|---|
| `hooks/push_merge_guard.py` | a `git push` of a clean merge of the base into a PR branch |
| `hooks/hold_guard.py` | a push or PR for a held (`loop:hold`) PR or issue; it reads the label itself with `gh api`, importing no `gatekeeper.py` |
| `hooks/heavy_run_guard.py` | a heavy test run in a host session with a cloud route (moves to its own package with #4758) |
| `hooks/secret_env_guard.py` | a command that prints the environment or a secret |
| `hooks/approve_guard.py` | an approval recorded by a worker, verifier or land session |

`hooks/_guard_common.py` is the shell parser and repo discovery they share (stdlib only, Python 3.9+, so git's own hook
runs it with no `uv`).

It is an APM package only (`target: claude`, no Claude Code plugin manifest, no marketplace entry): APM 0.36 and later
send every hook file in a package to every target the package serves and refuse to install hooks that would newly reach
Codex, and a plugin manifest makes apm 0.39 deploy the package as a native plugin, which would skip
`.claude/settings.json`, where these hooks belong. `loop` and, for one release line, `engineering` pull it in; a project
never names it. The hook scripts run on the consumer's own `python3` (macOS ships 3.9).

## Settings: `.agents/guards.yml`

```yaml
ignore_branches: [spike/*]   # branch globs push_merge_guard and heavy_run_guard stand down on; [] in a higher layer clears it
```

Layers, highest first: `.agents/guards.local.yml` (gitignored, this checkout), `.agents/guards.yml` (committed, the
team), then the same two names under `~/`. A file the guards can't read for sure keeps the guards on. The guards read no
`.agents/loop.yml`: `loop.ignore_branches` moved here, and `loop_config.py check` refuses it there, naming this file.

## Scope

- `secret_env_guard.py` runs on every Bash call, in every repo.
- `hold_guard.py` refuses only a push or PR whose PR or issue carries `loop:hold`.
- `approve_guard.py` refuses a command that runs the gatekeeper's `approve` (or `record approval`) while the session's
  `AGENT_ROLE`, or the last one the command assigns (as the shell runs it), is `land`, `worker` or `verifier`; an unset
  role, the owner's shell, passes (#4679). The gatekeeper reads no role, so a person or CI running `approve` is never refused.
- `heavy_run_guard.py` acts in a gated repo whose workers run in the cloud, and skips one whose developer turned the
  loop off. A legacy Markdown-only layout (`docs/agents/gatekeeper.md` or `docs/agents/loop.md` without
  `.gatekeeper.yml`) still fails closed in every guard but the secret one.

## Push guards (`push_merge_guard.py`, `hold_guard.py`)

Two stdlib-only scripts in `hooks/` (Python 3.9+, no `uv`, no PyYAML) guard a push in a gated repo, one with `.gatekeeper.yml` at
its root; outside one they allow everything, except that legacy `docs/agents/gatekeeper.md` or `docs/agents/loop.md`
without `.gatekeeper.yml` refuses, naming the migration (#4188).

- `push_merge_guard.py` refuses a push of a branch tip that is a clean merge of the base (the push destination's default branch)
  into a PR branch: the merge's second parent is on the base and its first is not, they merge with no conflict, and
  the tip's tree is that mechanical merge (#2602). `land` merges each head onto the base itself, and a merge of the
  base changes the head, voiding the verifier's verdict on it. A merge that resolved a conflict, one carrying a
  semantic-conflict fix, and a push of no merge pass. When `land` would fail on the merged tree, prefix the push with
  `LOOP_MERGE_MAIN=<why>`. It skips a push when the developer turned the loop off (the line `Engineering loop: off`
  on its own in `AGENTS.local.md` or `CLAUDE.local.md` at the repo root, or at a linked worktree's main checkout, read
  before anything reaches the network), when `ignore_branches` in `.agents/guards.yml`
  (`.agents/guards.local.yml` or their home layers, the highest that sets it winning) names the destination branch as a
  glob (#4240, also read before the network; an unreadable file keeps the guard on), or when `gh api` answers that no branch the push updates has an open PR into the base (#4238): each destination is
  judged by the commit pushed to it, so a spike destination never exempts a PR branch in the same push, and a merge
  of the base earlier in the same command counts only for the refs it lands on, whatever is checked out after it. A branch it can't name, a repo off
  GitHub, a reply it can't read and a missing or offline `gh` keep it on, since the merge check needs no network.
- `hold_guard.py` refuses a push of a branch whose open PR carries `loop:hold`, or closes an issue that does (or,
  before a PR exists, an issue a pushed commit names, whichever branch is checked out), and a PR created for a held
  issue (#2998). `hold <n>`
  sets the label; the guard reads it on every call, so removing it lifts the hold. A missing or offline `gh` allows.
  Neither the loop opt-out nor `ignore_branches` turns it off (the gatekeeper's policy.md, Three scopes).

Each runs in two modes. With `--git-pre-push` it is git's `pre-push` hook: it reads git's ref rows on stdin (or, under
the `pre-commit` framework, `PRE_COMMIT_LOCAL_BRANCH`, `PRE_COMMIT_REMOTE_BRANCH` and `PRE_COMMIT_TO_REF`), skips a
deletion, clears git's repository-local variables first (so it works in a linked worktree) and exits 1 with the
refusal on stderr. The `pre-commit` framework reads git's rows itself and hands a hook only the push's first ref, so
under it a guard reads the arguments of the `git push` it runs under (its ancestor process, from `/proc` or `ps`) and
works out from them which refs it updates: refspecs (a tag may update a branch; a tag destination is no branch; a
source without `:<dst>` honours configured `remote.<r>.push` mappings), `*`
patterns, `--tags` alone as no branch, and with no refspec `remote.<r>.mirror=true`, the remote's `push` refspecs or
`push.default` (`upstream`
to the branch's merge ref), never treating a remote-tracking branch's cached tip as up to date. Only a push whose refs depend on the remote's (`--all`, `--branches`, `--mirror`, `remote.<r>.mirror=true`, the matching `:`, a `*` wildcard
refspec, multiple explicit refspecs such as `git push origin aaa pr`, or no refspec where the remote's `push` refspec
uses `:`, `*`, or multiple entries, or `push.default` is `matching`, including command-level `-c` push-selection
settings) asks git which refs it updates (`git push --dry-run --porcelain --no-verify`):
the branches it would create, move or force, never one already up to date or a tag; a single named branch push
(`git push origin pr`) is read from the arguments with no probe. That probe passes on only the
ref-choosing options it knows (`--all`, `--force`, `--force-with-lease`, ...) and runs not at all for a push carrying
any other, since one such as `--no-dry-run` would turn it into a real push; with no probe, or the remote unreachable,
the arguments decide. When that push sends just the checked-out branch to its own
name, or no ancestor is a `git push`, pre-commit's one ref is the push. The Claude mode reads the push the same way,
and never probes when an earlier step of the command moved `HEAD` (a `checkout` or `switch`, a branch it creates with
`-b`/`-c` at its start point) or a branch tip (`commit`, `merge`, `pull`, `rebase`, `cherry-pick`, `revert`, `reset`,
`am`). Both judge each ref on the remote it goes to, by the URL it pushes to (git's `<url>` argument or
`PRE_COMMIT_REMOTE_URL`, else the remote's `pushurl`, else its URL): that repo's PRs and that remote's default branch
(a fork's `upstream`, say), asked once a run. Without
`--git-pre-push`, it is a Claude Code PreToolUse hook on Bash: the tool call's JSON on stdin, exit 2 to
refuse, following a merge and a push chained in one command; the Claude Code wiring (`hooks/hooks-claude.json`) runs it so. Anything
either can't read exits 0. Wire the pre-push mode with `pre-commit install --hook-type pre-push` and a local hook per
guard, the path being wherever the project installed this package (APM deploys its hooks under `.claude/hooks/guards/hooks/`):

```yaml
repos:
  - repo: local
    hooks:
      - id: push_merge_guard
        name: push_merge_guard
        entry: python3 .claude/hooks/guards/hooks/push_merge_guard.py --git-pre-push
        language: system
        stages: [pre-push]
        pass_filenames: false
        always_run: true
      - id: hold_guard
        name: hold_guard
        entry: python3 .claude/hooks/guards/hooks/hold_guard.py --git-pre-push
        language: system
        stages: [pre-push]
        pass_filenames: false
        always_run: true
```


## A missing script does not block Bash

Each command in `hooks/hooks-claude.json` checks that its script exists and, when it does not, prints one stderr line
naming it (so a consumer whose install lost a guard knows it runs unguarded) and exits 0; when it does, it runs the
script and passes its exit code through, so a real block (exit 2) still blocks. The command is a
`[ -f script ] || echo ... >&2` warning, a `[ -f script ] || exit 0` test and a plain `python3 script`, with no brace
group or variable: apm 0.39.3 checks every hook command for the script it runs, and drops one it cannot verify.

## Moving from `gatekeeper-hooks` and the gatekeeper's scripts

`apm install` does not remove the entries a package wrote before it stopped shipping hooks, and a
`.pre-commit-config.yaml` keeps naming the old path. The gatekeeper skill's `scripts/hook_sync.py`, which a project's
agent sync runs after `apm install`, rewrites each such entry in the same run: `.claude/hooks/gatekeeper-hooks/hooks/*`
becomes `.claude/hooks/guards/hooks/*`, and a pre-push hook naming the gatekeeper's `scripts/hold_guard.py` or
`scripts/push_merge_guard.py` is moved to `.claude/hooks/guards/hooks/`, never dropped. Run
`python3 .agents/skills/gatekeeper/scripts/hook_sync.py` once after the install. [MIGRATING.md](../MIGRATING.md) has the rows.
