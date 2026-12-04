# Placement details

Read when a run goes to a host, a cloud launch fails, you place a verifier, or the orchestration backend is native. The rule itself, and its order, is SKILL.md, Where work runs.

## The verifier's machine

The gate and the verifier run on the worker's machine, which shares its checkout and build. loop.md's `Placement:` line sets where the verifier runs: `same machine` (the default when the line is absent), `hosts: <name>, <name>` or `CI`. It replaces the older `Cloud verifier:` and `Verifier hosts:` lines, which keep their meaning where a project still has one; the new line wins. For a host worker the default means that worker's own host. A worker's machine that can't take the verifier (no Codex login, a PR that needs a Claude verifier) sends it to a Codex Cloud thread, then a host. On a host, the verifier reviews in the worker's own worktree when lead.md step 7's shared-worktree conditions hold, else in a detached worktree of its own; in the cloud with `Placement: same machine` it already shares the worker's VM.

## Hosts

An `agy` (`antigravity-native`) session may run on any agy-capable worker host; on the orchestration host (the setup's values file names it as `hosts.orchestration`) only manager roles may start an `agy` session, and verifiers never start there. Apple-tool host limits and load/`min_mb` capacity guards stay as configured. A `start` in a cloud session without `--host` follows `Placement:`: the first online host it names, and a refusal naming `--host` where it names none, never the host the bridge runs on. A run the VM is known not to make goes straight to a host. A child the launcher placed on a host is told to use it, since its placement already chose the host.

## The host-run hook

The engineering pack's PreToolUse hook makes the cloud route the default in a Claude Code session on a host with an Omnigent server configured (`RUNNER_SERVER_URL`): in a repo whose loop.md has no `Cloud worker: none` line, it refuses a test or check command (a pytest suite, `mise run check*`/`test*`, `make test`, `npm test`, `cargo test`, `go test`, `local-ci --run`, and the like), naming the `claude-cloud-run` call for it. Without a server, which the cloud route needs, it lets the run go ahead and says on one line that it stayed on this machine. The prefix `LOOP_HOST_RUN=<reason>` passes it.

## A native backend

Where the orchestration backend is native (no Omnigent), a run's cloud route is orchestrating-agents' `scripts/claude_cloud.py start <task file>`, which pushes the branch and starts the cloud session from any agent's Bash, since a bare `claude --cloud` needs a terminal a subagent lacks. The lead or subagent then waits on the session's results through the branch's PR (`gh pr view`, `gh pr checks`). Where the project's cloud environment is missing, `start` prints one line naming `claude-cloud:setup` and exits 2: the step then runs locally, and the report says so in one line naming `claude-cloud:setup`, since the colleague who has not run it is the one who can fix it.
