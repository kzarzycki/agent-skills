# cloud-run-hooks

The Claude Code PreToolUse hook on Bash (`hooks/hooks-claude.json`) of the `cloud-run` package: `hooks/cloud_run_guard.py`
refuses a heavy test or check run on the host (a `pytest` run with no test file named, `mise run test*`/`check*`, `make test`,
`npm test`, `cargo test`, `go test`, `tox`, `approvals.py local-ci --run` and the like) and names the `cloud-run` skill's
`claude_cloud.py run` call that runs that exact command in a Claude cloud session and exits with its code. It is an APM package
of its own (`target: claude`), since APM 0.36 and later send every hook file in a package to every target it serves. It
depends on `cloud-run` and on `guards` (its shell parser), and has no Claude Code plugin manifest or marketplace entry, for
the reason `guards-hooks` has none. It needs neither the loop nor Omnigent. The registered command is `hooks/dispatch.py`,
which runs the guard from disk on each call, so an `apm install` acts in a running session (`guards-hooks`' README).

## Settings

`.agents/cloud-run.yml` (this checkout's `.agents/cloud-run.local.yml` over it, a linked worktree's main checkout's local file next, then the same two files under the home
directory), highest layer that sets a key wins:

```yaml
guard: off                # on by default; off turns the hook off
ignore_branches: [spike/*]  # branches (fnmatch globs) whose heavy runs stay on the host
```

The hook acts in a checkout of a project that opted in: one holding the environment definition
(`.claude/claude-cloud-environment.json`, committed, so a new worktree needs no setup step), or one pinned to an environment,
itself or through its main checkout (`claude_cloud.py setup` writes the pin to the untracked `.claude/settings.local.json`).
It reads files only, so it does not know whether the account has the environment: `claude_cloud.py run` looks it up, and exits
125 naming `setup` when there is none. Any other checkout's run is allowed with one stderr line naming the setup. A value it can't read for sure leaves the guard on. A command, or one
segment of it, prefixed `LOOP_HOST_RUN=<reason>` is the host fallback and always runs. A cloud session (`CLAUDE_CODE_REMOTE`)
is never refused.
