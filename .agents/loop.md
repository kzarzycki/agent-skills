# Loop notes

What an agent running the loop here needs that no setting says. The policy is `.gatekeeper.yml`, the operational
config `.agents/loop.yml`; this machine's own notes go in the gitignored `.agents/loop.local.md`.

## Cloud workers

Workers run in an environment that holds one secret, a ChatGPT access token for the verifier, which lasts up to 10
days and carries no refresh token, so a session can run Codex but cannot renew or replace the login. Before starting a
worker, run `loop/skills/engineering-loop/scripts/cloud_verifier.py seed`: it renews the stored seed login when under
5 days are left, or uses the host's own Codex login (read only) when its access token has at least a day left
(`--host-min-days`), puts the copy into the environment and allows the hosts Codex needs there: `chatgpt.com`,
`*.chatgpt.com`, `auth.openai.com` and `api.openai.com`. When it says no login is usable, the owner logs in to Codex
on the host, or runs its `login` once. A cloud session clones the pushed branch, so push before starting a worker.

## Live-agent suites

The live-agent suites (`test-engineering-agents`, `test-chief-of-staff-live`) need logged-in harnesses and Omnigent,
so they stay with the host lead. `test-engineering-agents` drives Claude Code, Codex and agy on the logins the machine
already has, with no key or token put anywhere: Claude Code keeps the user's own config and runs with
`--setting-sources project,local --strict-mcp-config`; Codex gets a copy of `$CODEX_HOME/auth.json` (else
`~/.codex/auth.json`) in an isolated home; agy keeps HOME. A missing login fails saying to log in. It costs paid turns
per harness, so the host lead runs it on a PR that changes package targets, the install or the loop line SKILL.md
quotes, and posts its log in the PR.
