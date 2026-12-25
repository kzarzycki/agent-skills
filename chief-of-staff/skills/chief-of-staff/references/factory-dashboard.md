# Factory Dashboard

One page for what runs across the factory: **Needs You Now** (the open asks, with the Owner backlog and board reminders apart), **Active Initiatives** with stage pills and estimated `%` progress (combining deterministic auto-discovery with an optional `initiatives.yml` manifest), and below-the-fold **Ops tabs** (work by repo, claim gaps, backlog, recently completed 48 h, spend and circuit breaker, session tree and hosts). `factory.py` collects and serves it, so nothing but that process keeps it fresh: no agent, no LLM tokens.

    uv run scripts/factory.py --home <setup>           # serve on dashboard.bind:dashboard.port
    uv run scripts/factory.py --home <setup> --once    # collect once, print the JSON
    uv run scripts/factory.py --check                  # offline self-check of the stage & progress rules
    uv run scripts/initiatives.py --home <setup> list  # manage optional initiatives.yml manifest

## Values

The setup's `cos.yml` configures it, so every setup runs the same page:

| Key | What |
|---|---|
| `server` | the Omnigent server; else the session's own (`RUNNER_SERVER_URL`) |
| `board` | the root board whose "Needs the owner" bullets go to the Parked / Reminders drawer (manager boards in `managers[*].board` are read too) |
| `dashboard.repos` | `owner/name: short-name` of each repo on the page; required |
| `dashboard.aliases` | older repo names: a workspace folder name maps to a short name (`old: app`), an `owner/name` to an `owner/name` (`me/old: me/app`) |
| `dashboard.projects` | Omnigent project ids and the repo name of each |
| `managers` | a manager's session (its `session`, or one started in its board's folder) shows the first repo of its `scope`, ahead of `dashboard.projects` |
| `dashboard.redact` | words (regular expressions) shown as `[private]` in every title |
| `dashboard.prometheus` | Prometheus API URL for the spend tables; unset: no Prometheus calls and no such tables |
| `dashboard.initiatives` | optional structured initiatives manifest path (default `initiatives.yml`, beside home); missing file is ignored |
| `dashboard.stale_hours` | hours of unparked silence before an active initiative is marked stale (default `24`) |
| `dashboard.bind`, `dashboard.port` | where it serves, `127.0.0.1:8765` by default; a setup whose titles name private repos keeps 127.0.0.1 |

## Needs You Now

The count is the open asks and nothing else: each is live work blocked on the owner, as the gatekeeper's `ask.py` defines it. A `needs-owner` label, a ready high-risk PR or a board bullet is not counted by itself.

- **Store** (`scripts/factory_asks.py`): the setup folder's loop config picks it, one per setup. With `backend: omnigent` the asks are the open question cards of live sessions; else they are each dashboard repo's ask comments (`ask.py list --repo`).
- **Rows** show the ask's kind (`decision`, `approval`, `owner step`), `urgent` ones first, then the longest waiting, with the time the ask was opened (a card the server gives no time: `time unknown`, listed last). An approval, or a wait on a PR to close, whose PR is merged is dropped at once.
- **Done checks**: the served page checks `approval` asks and asks with a `done_check` every 60 s, doubling to 5 min while nothing closes, and closes the ones that are over (a card is withdrawn, never answered). The issue stays open. `--once` closes nothing.
- **Permission prompts, not asks**: a tool approval that holds a session is listed apart, outside the count.
- **Owner backlog**, outside the count: open issues labelled `loop:hold`, and a held PR only when it closes no issue and every session on it is archived.
- **Parked / Board reminders**: `## Needs the owner` bullets from root `board.md` and `managers[*].board`, in a collapsed drawer. A bullet whose `#N` is closed or merged, or whose session is archived, is flagged `stale` and hidden behind a nested toggle.

## Active Initiatives & Estimated Progress

A 2-layer hybrid guarantees nothing drops even if no manifest is maintained, while allowing coordinators to curate cross-repo or pre-repo initiatives:

1. **Optional manifest (`initiatives.yml`)**: managed atomically via `scripts/initiatives.py` (`upsert`, `pause`, `resume`, `prune`, `validate`). Each entry names `id`, `title`, optional `owner`, `summary`, `label`, `epics`, `issues`, `prs`, `sessions`, `paused`, and `progress_override`. Live GitHub and Omnigent state overlays every entry on each 60 s pass; a `progress_override` older than 48 h or older than the latest live transition automatically decays back to the deterministic rubric.
2. **Deterministic auto-discovery (zero-drop fallback)**: any unclaimed work is automatically grouped by `inherit.initiative` / `omni.initiative` label, active GitHub Epics, owner-interactive / `--direct` sessions (`omnigent.keep`, legacy `omni.keep`, `omni.role=direct`, open cards, or recent `mine` threads — excluding coordinator roots: role `manager`, or a title that is only `CoS`, `Chief of Staff`, `PM` or `Project Manager`), and unattached active leads/PRs. A manifest entry counts as done only when it lists work and all of it is closed or merged.

**Estimated `%` rubric:** `Brainstorm (10%, 15% with open cards) → Spec (25%) → Build (50%) → Verify (75%) → Merge (90%) → Done (100%)`. Multi-item and epic initiatives roll up across closed stories (100%) and open items. A session's `status.progress` label (0–100) or fresh manifest `progress_override` overrides the rubric. Unparked initiatives idle beyond `dashboard.stale_hours` (or with cards unanswered that long) show an amber `stale` badge; explicit `paused` suppresses it.

## Sources

| Source | What | How often |
|---|---|---|
| Omnigent API (`server`) | live sessions, the newest 1,000 sessions with archived ones (about 3 days), hosts, open question cards, scheduled tasks, `/v1/circuit-breaker/status`, `/v1/usage` | every 60 s |
| GitHub GraphQL (`gh`) | issues, PRs, checks, tags of `dashboard.repos`: the newest 100 open issues plus every open epic, approved spec and `loop:hold` issue, however old. About 12 points a repo each refresh, of GitHub's 5,000 an hour | every 5 min while the page was opened in the last 30 min, hourly otherwise; opening the page with GitHub data older than 5 min refreshes it at once |
| Prometheus (`dashboard.prometheus`) | Omnigent's `omnigent_usage_*`: cost and tokens by harness, model, host, project and role (24 h, 7 d) and cost per PR (7 d); burn rate per harness (15 min) and the breaker's own gauges; breaker events (24 h); `omnigent_rate_limit_used_percent` | every 60 s when set, skipped when unreachable |
| the board (`board`) | the board's "Needs the owner" bullets | every 60 s |

The Omnigent client is the installed `omnigent-agents` skill's `omnigent_agent.py`, so the collector needs an `omnigent login` on its host. `gh` needs a login too.

## Stages

Each item's stage comes from what GitHub shows, so nobody keeps a label up to date:

- **Idea**: an open issue without an approved spec.
- **Spec approved**: `approved:spec`, `spec:paths` or `approved:plan`, and no open PR yet. These form the backlog.
- **Building**: a draft PR.
- **Verifying**: a PR out of draft, or a verifier session running on it.
- **Queued**: `queued`/`loop:queued`, `approved:merge`, an approving review, or Mergify's merge-queue check in progress.
- **Shipped**: merged. *Recently completed* lists the stories closed as completed and the PRs merged in the last 48 h, newest first.

An issue takes the stage of its most advanced open PR. An epic takes the stage of its least advanced open story. An epic someone has started shows whether anyone moves it instead: **Needs owner** when an open story carries `needs-owner`, **Active** when an open story is building, verifying or queued or has a running session, **Waiting** when stories shipped but nobody works on the rest (a sub-epic passes its status up). Its line names the next step: how many stories need a spec and how many are ready to build, or closing the epic once every story is done. A session belongs to every item it records: the refs in its `inherit.work_items` label (Omnigent copies `inherit.*` labels to the sessions a session starts), the PR Omnigent links to it, and its `omni.pr` label. A session that records none falls back to a PR or issue number in its title. A lead's own GitHub records also count, because every lead writes them, cloud VMs included: an issue shows the session its `Session` field names, and a PR the session its last `Owner: <link>` comment names. Either way the item also gets every session started under that lead (by `parent_session_id` or the creator label), so its workers and verifiers show without any label. Its role is its `omni.role` label, else a guess from its title; a lead found this way reads "lead".

## Claims and lineage

Each PR and issue in flight (building, verifying or queued) is **claimed** while a live session works on it, **orphaned** when only archived sessions did, and **unclaimed** when no session ever recorded it. An issue also counts the sessions on its open PRs. *Claim gaps* lists the orphaned and unclaimed ones, so work nobody holds shows up. Archived sessions show as struck-through chips that still link to the session.

## Sessions & Hosts

Running sessions, failed ones and **failing scheduled tasks** (active tasks whose last run failed, read by `scripts/factory_sessions.py`) are expanded. **Idle sessions**, **Offline hosts** and the session tree, which repeats every session, are folded, each with its count in the header; what you open or close stays that way in your browser. A session in any other state is listed expanded under *Other sessions*, so none is hidden. A paused task is not listed. The page archives nothing: Omnigent does that.

*Session tree* nests every live session under the one that started it (`parent_session_id`, else the creator label) and names the PRs and issues each records.

## Spend and limits

Omnigent's spend today, over 7 and 30 days; the circuit breaker's mode, thresholds, trips and snoozes; its warn and trip events in 24 h; the burn rate per harness; any rate-limit use; spend grouped by harness, model, host, project or role (a chip picks which); and the costliest PRs over 7 days. A PR's cost is the cost of the sessions Omnigent links to it; a session on several PRs splits its cost evenly.

Every row starts with its kind (Epic, Issue, PR, Draft) before its number, since GitHub numbers issues and PRs in one sequence. The header says how old the session and GitHub data are, and turns amber when either is stale. The page re-reads the data every 60 s.

Token-shaped strings and the `dashboard.redact` words are redacted from every title.

## Hosting

Run it as a service of the account that owns the setup, with `omnigent login` and `gh auth login` done for that account. It binds 127.0.0.1 by default; reach it from elsewhere through something that adds its own login (a tailnet-only proxy), never a public address.
