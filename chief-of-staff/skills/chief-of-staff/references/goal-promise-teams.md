# Goal & Standing Promise Teams

Long-running agent teams (ensembles) bind directly to **Goal** and **Standing Promise** GitHub issues (#5777, #5781). The issue is the single charter; code drives measurement evaluation and wakeups; the team owns its closed loop and is judged by its **measure**, never by PR volume.

## 1. The GitHub issue is the single charter

Maintain **no second charter file** (no separate markdown charter or duplicated brief prose that drifts from GitHub). A team's startup or restart brief (`scripts/team_brief.py --repo <owner/repo> --issue <n>`) links directly to the Goal or Standing Promise issue.

### Charter fields on the issue

```markdown
- **Owner team:** `<team-name>`
- **Outcome:** <concrete user or system outcome>
- **Measure:** <real automated measurement and how it is computed>
- **Limit:** <strict threshold: `<op> <number>[unit]`, e.g. `<= 200ms`, `>= 99.5%`, `< 10`, `> 0`, `== 0`> <!-- required for Standing Promises; Goals may use `Limit` or `Target` -->
- **Near-limit:** <strict early-warning number: `[<op> ]<number>[unit]`, e.g. `160ms`> <!-- Standing Promise -->
- **End:** <concrete exit condition>                            <!-- Goal only -->
- **Freshness:** <max measurement age, e.g. `24h` or `7d`>      <!-- optional, default 48h -->
- **Ratchet:** `target` | `kept`
- **Decision boundary:** <what the team decides alone vs. what escalates>
```

- **Strict machine-readable threshold format:** `Limit:` (or `Target:` for Goals) must be a single `<op> <number>[unit]` expression (optional surrounding backticks and HTML comments are stripped), where `<op>` is one of `<=`, `>=`, `<`, `>`, `==`, `≤`, `≥`, `<number>` is a plain decimal or comma-grouped number, and optional `[unit]` is a known unit (`%`, `ms`, `us`, `µs`, `ns`, `s`/`sec`/`seconds`, `m`/`min`/`minutes`, `h`/`hr`/`hours`, `d`/`day`/`days`). Free-text prose, negated wording, scale words (`k`/`million`), compound expressions, or time windows in the threshold field are **never** parsed and always evaluate as `unknown` (never `green`). `Near-limit:` accepts the same strict form with an optional leading operator (e.g. `160ms`). Comment-only template lines (e.g. `Limit: <!-- ... -->`) are treated as absent.
- **One owning team per Goal or Standing Promise:** named explicitly on the issue (`Owner team:` or `team:<name>` label).
- **Unowned visibility:** a Goal or Standing Promise with no owning team is surfaced in the shared nightly report (`hygiene_report.py`) as **`unowned / nobody holds this`** — informational visibility for conscious choice, never an error or block.
- **Single source of truth for limits:** keep one machine-readable source of truth for outcome IDs and numeric limits so scripts read limits directly with zero duplicate copies.

## 2. Four explicit measurement states (`unknown` is NEVER `green`)

The nightly report (`gatekeeper`'s `scripts/hygiene_report.py`) reads measurements from `--measurements <path>`, `.gatekeeper.yml`'s `hygiene.measurements_file`, or `.agents/hygiene-measurements.json` when present (passed automatically by `.github/workflows/hygiene-report.yml`), and classifies every Goal and Standing Promise into one of four explicit states:

| State | Meaning | Team behavior |
|---|---|---|
| `green` | Real measurement (`real: true`) ran within its freshness window (and not future-dated) and is safely within `Limit` and `Near-limit`. | Promise team sleeps (zero token cost). |
| `near-limit` | Real measurement crossed the explicit `Near-limit` threshold declared on the issue. | Woken when nightly wake dispatch is configured (see §3); acts proactively before breaching `Limit`. |
| `red` | Real measurement breached `Limit` / `Target` (strict `<op> <number>[unit]` threshold). | Woken when nightly wake dispatch is configured (see §3); repairs back within limit. |
| `unknown` | Check is missing, lacks `real: true` provenance, runs on fakes only, hasn't run within its freshness window, is future-dated, has an unparseable limit/near-limit, or errored. | **Never treated as `green`.** Keeps the team awake with one job: build or fix the real measurement. |

### Measurements JSON format

The measurements file (default `.agents/hygiene-measurements.json`, or configured via `.gatekeeper.yml` `hygiene.measurements_file`) is a JSON object mapping each Goal/Standing Promise issue number (string) to a reading object:

```json
{
  "42": {
    "value": 145.2,
    "measured_at": "2027-01-15T10:00:00Z",
    "real": true,
    "ok": true,
    "fake_only": false,
    "check_missing": false,
    "error": null,
    "freshness_hours": 24
  }
}
```

- `value` (required finite number): latest measured numeric reading compared against `Limit` / `Near-limit`.
- `measured_at` (required ISO 8601 UTC timestamp): when the real check ran; timestamps older than the freshness window or more than 5 minutes in the future classify as `unknown`.
- `real` (required boolean `true`): explicit provenance assertion that the reading came from a real measurement (missing or non-boolean `real`, `real: false`, or `fake_only: true` always classifies as `unknown`).
- `ok` (optional boolean), `error` (optional string), `check_missing` (optional boolean): runner failure or missing-check flags — any failure classifies as `unknown`.
- `freshness_hours` (optional positive number): may only **tighten** (never loosen) the issue's `Freshness` window (or the 48h default); a looser value classifies as `unknown`.

## 3. Two team lifecycles & code-driven wake mechanism

- **Goal team:** works until the Goal's measure is met **and** a recurring or per-release automated check keeps it true, then closes the Goal and hands ownership of that ongoing check to a Standing Promise team.
  - **Prerequisite-gated 1-page plan:** when a Goal is gated on owner prerequisites or external dependencies, write a short 1-page plan before coding (shortest ordered list of owner steps with time/owner first, key trade-offs, clean-environment onboarding gaps, honest fallback), update the Goal issue to match, and parallelize unblocked prep while waiting.
- **Promise team:** sleeps (zero token cost) while `green`; acts whenever `red`, `near-limit`, or `unknown`.
- **Code-driven wake (opt-in setup required):** with default settings, `.github/workflows/hygiene-report.yml` only renders the nightly report and sends no wake messages. To actually wake owning teams each night, wire one of two dispatch paths:
  1. **Supervision-plane scheduler (recommended for Omnigent teams):** schedule `chief-of-staff`'s `scripts/wake_teams.py` (for example on a nightly cron or scheduled task) with:
     ```bash
     uv run chief-of-staff/skills/chief-of-staff/scripts/wake_teams.py \
       --sessions <sessions.json> \
       --cos-session <coordinator-session-id> \
       --repo <owner/repo> \
       [--measurements <path>]
     ```
     - `<sessions.json>` is a JSON object mapping `{team_name: session_id}` kept current by the coordinator (`chief-of-staff`) whenever a team session is started or restarted.
     - `wake_teams.py` runs `hygiene_report.py --json --wake-plan`, sends **exactly one** relay message per non-green team (`red`, `near-limit`, `unknown`) via `omnigent_agent.py relay` (nothing on `green` or `unowned`), and follows the strict wake exit contract: exits `0`, `5` (queued behind a prompt), and `7` (posted, unconfirmed) mean the session is live (`messaged`); only exit `4` (or exit `1` with explicit session-not-found / `WAKE_SESSION_GONE` stderr, or a team missing from `--sessions`) triggers coordinator restart via `--cos-session`; exit `8` (host offline) and all other non-zero exits (including generic exit `1` such as HTTP 503) are reported as `retry_later` (process exits `1`) without starting a duplicate session.
  2. **Policy hooks in `.gatekeeper.yml`:** configure `hygiene.wake_command`, `hygiene.restart_command`, and `hygiene.team_sessions`, which run when `hygiene_report.py --wake` is invoked (passed by `.github/workflows/hygiene-report.yml`) using the same wake exit-code contract above (`0`/`5`/`7` = `messaged`, `4` or explicit session-not-found / `WAKE_SESSION_GONE` on exit `1` = `gone` -> `restart_command`, `8` or any other non-zero exit = `retry_later`).
- **Restart from the issue alone:** if the named team's session is gone, `wake_teams.py` generates a fresh restart brief from the Goal/Promise issue alone (`scripts/team_brief.py --repo <owner/repo> --issue <n> --restart`, reading only trusted maintainer `## Lead state` comments) and hands it to `--cos-session` — acting as the live test that the issue is a complete charter.

## 4. Outcome ratchet (`target` -> `kept`) & no-loosening rule

- Track each outcome as **`target`** (not yet reached) vs. **`kept`** (reached; from then on any miss is a bug prioritized ahead of new work).
- Tighten limits as results improve.
- **Never loosen a limit** to make a red check pass. Loosening a limit requires a feature spec stating the old value, new value, concrete reason, and explicit owner notice.

## 5. Durable resumption state (`## Lead state`)

- Each owning team maintains **one comment** headed `## Lead state` on its Goal or Standing Promise issue, edited in place:
  - current measured numbers and state,
  - work in flight,
  - next 3 items,
  - open risks.
- **No session IDs** in `## Lead state` (session IDs are ephemeral and break takeover). A fresh session must be able to resume cleanly from the issue and its `## Lead state` comment alone after restart or compaction.

## 6. Full team autonomy & closed-loop ownership

- Teams run the closed loop: **`measure -> worst miss -> fix -> merge -> measure`**.
- Each team picks and prioritizes its own work under its Goal/Promise node, writes/specs/delegated-approves sub-issues under its charter, starts/follows/closes its own workers and cross-family reviewers across vendors, and lands through the normal merge gate (never bypassing it).
- Teams are judged by their **measure**, not by PR count.
- The coordinator starts **zero** worker/verifier sessions for them and receives **zero** per-PR reports or idle pings.

## 7. Turn-ending & wakeup discipline

- Set a timer or PR/child watch before ending a turn, and **always end the turn while waiting**.
- Holding a turn open for ~1 hour or more causes incoming messages to expire unread.
- Verify message receipt by an actual reply, never by a queue acknowledgement alone.

## 8. Shared scarce resources & sibling coordination

- **One queue owner per scarce resource:** each shared scarce machine or test queue has one queue owner. Teams send orders directly (team name, full head SHA, exact test targets) under an explicit coordinator-set priority order when teams compete, without preempting an already-running job.
- **Direct sibling coordination:** sibling teams coordinate directly before editing shared scripts or infrastructure, and route gate or landing bugs directly to the owning team.
- **Coordinator scope:** cross-team limits stay with the coordinator — shared host/runner capacity, ordering/priority between competing teams, restarting missing team sessions from their issue, and owner-approval escalations.

## 9. Narrow 4-trigger escalation boundary & bounded auto-heal

Teams escalate to the coordinator (**always with a concrete recommendation**) **only** for:

1. **User-visible or behavioral change** outside an approved spec.
2. **Owner-only boundaries:** production deploys, releases/tags, store uploads, secrets/certificates, money, outward messages, one-way data steps, pass-budget cap, or repo instruction edits.
3. **Unresolved cross-team conflict** (e.g. competing priorities or contested shared ownership).
4. **Outcome state flip** (`red <-> green`).

- **Bounded auto-heal fences:** bound closed-loop self-heal retries (e.g. max 2 attempts per 24 hours per incident, at most 1 active repair per root cause, logged with an explicit undo).
