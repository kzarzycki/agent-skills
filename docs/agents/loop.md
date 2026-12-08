# Loop facts

The engineering loop's values for this repo. `loop/skills/engineering-loop/SKILL.md`
(Approvals and proof) defines what each setting approves and what still waits for the owner.

Orchestration backend: omnigent

Affected tests: mise run check-affected

Test report: .qualify/junit.xml

<!-- ponytail: `check-affected` is check-fast plus the PR's tests that tools/affected_tests.py selects against the base, the selection test-batch runs: this repo's `affected-tests` selector, which names its own build inputs in gatekeeper.md's `select` (#2232). -->

Lead autocompact: 200k

A lead re-reads its whole context every turn, so a smaller window costs less per turn; its notes
file carries the run's state across a compaction. Raise or remove the line if leads lose track.

## Approvals

Specs and merges are approved by policy, so work doesn't stop on them; the owner sees only
what no automated check can settle. A `risk:high` PR into a feature branch lands on an
approver's `approved:merge`, so dependent work doesn't stall; into main the go is `approvals.py approve merge` on the
head, by a person (never a bot).

`land` hands PRs to the Mergify merge queue (`land.queue: mergify` in gatekeeper.md, `.mergify.yml`): it posts the `land` status and adds `loop:queued` on each landable PR's head and exits, and Mergify tests each batch of up to `land.batch_size` (3) as a draft PR from `mergify/merge-queue/` into main, where `qualify` runs `test-batch` (tools/cross_change_tests.py: the `select.unkeyed` checks, the tests two of the merge's changes both reach, and the affected tests of a PR with no record; else the batch's affected tests, saying why) and a batch merges only on its `queue-run` job, retries a red batch once, splits a batch still red until only the failing PR leaves, and squash-merges the rest on green. A PR head's `qualify` runs only `check-fast` (vendor check, lint, the `.mergify.yml` template drift check), so each tree's tests run once, on its batch. A PR it drops gets `loop:dequeued`, and the next `land` turns it back to draft. No host runs a landing gate.

The `gate` line, `check-fast` (the vendor check, lint and the `.mergify.yml` drift check, no tests, since the tests run on the Mergify batch), is the command the worker's final-head `local-ci --record` runs and a PR head's `qualify` reads by tree; it is `land`'s batch gate only where it lands without a queue: with the Mergify queue set no landing runs it, and it stays the merge check `local-ci` runs. The nightly run covers the rest.

## Cloud worker

Cloud worker: claude-cloud, gate test, env agent-skills-dev

Cloud verifier: worker session, else codex thread

Workers run in an environment that holds one secret, so their compute leaves the owner's
machines: a ChatGPT access token for the verifier, which lasts up to 10 days and carries no
refresh token, so a session can run Codex but cannot renew or replace the login. The verifier
of a cloud worker's PR runs in that worker's kept session, on its checkout and build
(engineering-loop's references/cloud-worker.md, Verifier in the worker's VM). Before starting a worker, run
`loop/skills/engineering-loop/scripts/cloud_verifier.py seed`: it renews the stored
seed login when under 5 days are left, or uses the host's own Codex login (read only, never
refreshed or written) when its access token has at least a day left (`--host-min-days`),
puts the copy into the environment and allows the hosts
Codex needs there: `chatgpt.com`, `*.chatgpt.com`, `auth.openai.com` and `api.openai.com`.
When it says no login is usable, the owner logs in to Codex on the host, or runs its `login` once.

The live-agent suites (`test-engineering-agents`, `test-chief-of-staff-live`) need
logged-in harnesses and Omnigent, so they stay with the host lead. `test-engineering-agents` drives
Claude Code, Codex and agy on the logins the machine already has, with no key or token put anywhere:
Claude Code keeps the user's own config, where its login is, and runs with `--setting-sources project,local
--strict-mcp-config`; Codex gets a copy of `$CODEX_HOME/auth.json` (else `~/.codex/auth.json`) in an isolated
home; agy keeps HOME. A missing login fails saying to log in. It costs paid turns per harness, so the host lead runs it on a PR that changes package targets, the install or the loop line
SKILL.md quotes, and posts its log in the PR. A cloud session clones the
pushed branch, so push before starting a worker. `.claude/claude-cloud-setup.sh` (the older `.claude/cloud-setup.sh` is still read) is the
environment's setup script; the environment keeps its own copy, so `land` runs `cloud_verifier.py env-sync` after a landing that touches it and prints
`environment setup is stale` with the command that applies it: `cloud_verifier.py env-sync --apply`
(a project that keeps the script elsewhere names it on a `Cloud setup script: <path>` line here).
