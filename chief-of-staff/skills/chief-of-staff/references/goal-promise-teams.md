# Goal & Standing Promise Teams

Long-running agent teams (ensembles) bind directly to **Goal** and **Standing Promise** GitHub issues (#5777, #5781). The issue is the single charter; code drives measurement evaluation and wakeups; the team owns its closed loop and is judged by its **measure**, never by PR volume.

## 1. The GitHub issue is the single charter

Maintain **no second charter file** (no separate markdown charter or duplicated brief prose that drifts from GitHub). A team's startup or restart brief (`scripts/team_brief.py --repo <owner/repo> --issue <n>`) links directly to the Goal or Standing Promise issue.

### Charter fields on the issue

```markdown
- **Owner team:** `<team-name>`
- **Outcome:** <concrete user or system outcome>
- **Measure:** <real automated measurement and how it is computed>
- **Limit:** <hard SLO/ceiling, e.g. `<= 200ms` or `>= 99.5%`>   <!-- Standing Promise -->
- **Near-limit:** <explicit early-warning number, e.g. `160ms`> <!-- Standing Promise -->
- **End:** <concrete exit condition>                            <!-- Goal only -->
- **Freshness:** <max measurement age, e.g. `24h` or `7d`>      <!-- optional, default 48h -->
- **Ratchet:** `target` | `kept`
- **Decision boundary:** <what the team decides alone vs. what escalates>
```

- **One owning team per Goal or Standing Promise:** named explicitly on the issue (`Owner team:` or `team:<name>` label).
- **Unowned visibility:** a Goal or Standing Promise with no owning team is surfaced in the shared nightly report (`hygiene_report.py`) as **`unowned / nobody holds this`** — informational visibility for conscious choice, never an error or block.
- **Single source of truth for limits:** keep one machine-readable source of truth for outcome IDs and numeric limits so scripts read limits directly with zero duplicate copies.

## 2. Four explicit measurement states (`unknown` is NEVER `green`)

The nightly report (`gatekeeper`'s `scripts/hygiene_report.py --measurements <path>`) classifies every Goal and Standing Promise into one of four explicit states:

| State | Meaning | Team behavior |
|---|---|---|
| `green` | Real measurement ran within its freshness window and is safely within `Limit` and `Near-limit`. | Promise team sleeps (zero token cost). |
| `near-limit` | Real measurement crossed the explicit `Near-limit` threshold declared on the issue. | Woken by nightly report; acts proactively before breaching `Limit`. |
| `red` | Real measurement breached `Limit`. | Woken by nightly report; repairs back within limit. |
| `unknown` | Check is missing, runs on fakes only, hasn't run within its freshness window, or errored. | **Never treated as `green`.** Keeps the team awake with one job: build or fix the real measurement. |

## 3. Two team lifecycles & code-driven wake mechanism

- **Goal team:** works until the Goal's measure is met **and** a recurring or per-release automated check keeps it true, then closes the Goal and hands ownership of that ongoing check to a Standing Promise team.
  - **Prerequisite-gated 1-page plan:** when a Goal is gated on owner prerequisites or external dependencies, write a short 1-page plan before coding (shortest ordered list of owner steps with time/owner first, key trade-offs, clean-environment onboarding gaps, honest fallback), update the Goal issue to match, and parallelize unblocked prep while waiting.
- **Promise team:** sleeps (zero token cost) while `green`; acts whenever `red`, `near-limit`, or `unknown`.
- **Code-driven wake:** the shared nightly report script (`hygiene_report.py`, pure code) compares each real measurement against the issue's `Limit` and `Near-limit` numbers and sends **exactly one message** to the team named on the issue whenever state is `red`, `near-limit`, or `unknown` (sending nothing on `green` or `unowned`).
- **Restart from the issue alone:** if the named team's session is gone, the coordinator starts a fresh session from the Goal/Promise issue alone (`scripts/team_brief.py --repo <owner/repo> --issue <n> --restart`), which also acts as the live test that the issue is a complete charter.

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
