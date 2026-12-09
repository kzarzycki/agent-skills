# engineering-hooks

The PreToolUse hooks on Bash that the `engineering` pack ships (`hooks/hooks-claude.json`): they refuse a heavy
test run in a host session with a cloud route, a command that prints the environment or a secret, and a `git push`
of a merge of the base into a PR that merges cleanly.

They are a package of their own because APM 0.36 and later send every hook file in a package to every target the
package serves, and refuse to install a package whose hooks would newly reach Codex. `engineering` serves both
agents for its skills, so its hooks live here, in a package whose `apm.yml` says `target: claude`: APM deploys them
into `.claude/` and no Codex file, on every APM from 0.30. A project installs `engineering`, which pulls this in;
it never names this package.

It is an APM package only, with no Claude Code plugin manifest and no marketplace entry: Claude Code never loaded
`hooks-claude.json` (it is not the plugin hook file's name), and a manifest makes apm 0.39 deploy the package as a
native plugin, which would skip `.claude/settings.json`, where these hooks belong.

The hook scripts run on the consumer's own `python3` (macOS ships 3.9).

## As a git `pre-push` hook

`push_merge_guard.py` and `hold_guard.py` also run as git's own `pre-push` hook, for an agent with no Claude Bash
hook (Codex, a plain shell). Pass `--git-pre-push`: the script reads git's ref rows on stdin
(`<local ref> <local oid> <remote ref> <remote oid>`), skips a deletion (all-zero local oid) and empty input, runs
the same check as the PreToolUse mode (the `LOOP_MERGE_MAIN=<reason>` bypass and the skip outside a loop repo,
one without `.gatekeeper.yml` at its root, included), prints the refusal on stderr and exits 1 to stop the push. Anything it
can't read, and an offline run (`gh` missing or unreachable), exits 0. It clears git's repository-local variables
first, so it works in a linked worktree.

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: push-merge-guard
        name: push_merge_guard
        entry: python3 engineering-hooks/hooks/push_merge_guard.py --git-pre-push
        language: system
        stages: [pre-push]
        pass_filenames: false
        always_run: true
      - id: hold-guard
        name: hold_guard
        entry: python3 engineering-hooks/hooks/hold_guard.py --git-pre-push
        language: system
        stages: [pre-push]
        pass_filenames: false
        always_run: true
```

Install it with `pre-commit install --hook-type pre-push`. Where a pre-commit release does not hand the ref rows to
the hook's stdin, the guard sees no rows and allows; a plain `.git/hooks/pre-push` that runs
`exec python3 engineering-hooks/hooks/push_merge_guard.py --git-pre-push` gets them from git directly. The Claude PreToolUse mode (JSON on stdin, exit 2) is
unchanged.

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
in `.claude/settings.json` and `.claude/apm-hooks.json`). A consumer that upgraded across the move from `engineering`
0.35.10 or earlier, to the release that moved the hooks here, still holds entries for
`.claude/hooks/engineering/hooks/*.py`: delete them from both files. Releases after the move put no such entry in a
consumer, because their commands skip a missing script.
