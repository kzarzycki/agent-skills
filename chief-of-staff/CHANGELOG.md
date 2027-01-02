# Changelog

## Unreleased

New entries are files in [changelog.d/](changelog.d/), one per issue, until a release moves
them here.

## 0.37.254 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.253 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.252 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.251 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.250 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.249 - 2027-01-01

- Bound long-running Goal and Standing Promise teams to GitHub issues as their single charter (`references/goal-promise-teams.md`, `scripts/team_brief.py`, `scripts/wake_teams.py`), including single-issue startup/restart briefs, trusted-author `## Lead state` resumption without session IDs, code-driven team wake relay and coordinator restart dispatch, outcome ratchet (`target` -> `kept`), turn-ending/wakeup discipline, shared queue coordination, and the narrow 4-trigger escalation boundary (#5781).

## 0.37.248 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.247 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.246 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.245 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.244 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.243 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.242 - 2026-12-31

- `queue_trends.py`'s read of a job log no longer fails on a log holding terminal escape sequences under `gh` 2.108 and later: it passes `--allow-escape-sequences`, and drops it for an older `gh` that does not know it (#5768).

## 0.37.241 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.240 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.239 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.238 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.237 - 2026-12-30

- `hygiene.py` asks its server about a claim recorded as `/c/<session id>` (#5739); a session it does not know stays `unknown`, since it may be another server's.

## 0.37.236 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.235 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.234 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.233 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.232 - 2026-12-29

- No changes in this package; bumped in lockstep.

## 0.37.231 - 2026-12-29

- No changes in this package; bumped in lockstep.

## 0.37.230 - 2026-12-29

- No changes in this package; bumped in lockstep.

## 0.37.229 - 2026-12-29

- No changes in this package; bumped in lockstep.

## 0.37.228 - 2026-12-29

- No changes in this package; bumped in lockstep.

## 0.37.227 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.226 - 2026-12-28

- **One approval rule (#5619).** An approval is the owner's word, for one change or in advance for many. The agent
  records it and says what it rests on (`--reason`); a standing instruction covers what its words cover,
  critical-risk merges included, while deploys, publishing, sends, deletes, money and secrets stay out unless named.
- **The coordinator reference is split.** Delegated approvals and steward mode are in `references/delegation.md`, backend
  neutral; the tree of coordinators and its decision log are in `roles/pm.md`. The default `owner_only` list drops
  `production-or-trading-path` and `risk-critical-paths`: a setup that wants either adds it to its values file.

## 0.37.225 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.224 - 2026-12-28

- chief-of-staff: a coordinator archives a finished worker, verifier or helper session as soon as it collects its report, by default; active leads and kept or pinned sessions stay open (#5629).

## 0.37.223 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.222 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.221 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.220 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.219 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.218 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.217 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.216 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.215 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.214 - 2026-12-27

- `chief-of-staff`: upgrade decision log (`scripts/decisions.py`, `scripts/digest_html.py`, `cos-ops`) to monthly-rotated structured JSONL (`decisions-YYYY-MM.jsonl`) with validated `actor`/`kind`/`scope`/`refs`, grouped markdown and HTML morning digests across month boundaries, read-only fallback to legacy `decisions.md`, automatic `kind: "policy"` audit emission from `rules.py` prunes and `cos_rules_update`, and guidance in `SKILL.md` / `roles/pm.md` to stop routine PR/issue double-logging (#5495).

## 0.37.213 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.212 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.211 - 2026-12-27

- Add backend-agnostic file-based role routing directory (`scripts/role_directory.py` with `get`, `list`, `set`, `resolve`) and single-step atomic `takeover` command updating `roles.json`, `board.md`, and Omnigent `rebind` with graceful fallback ([#5500](https://github.com/kzarzycki/agent-skills/issues/5500)).

## 0.37.210 - 2026-12-27

- `chief-of-staff`: add typed rule ledger (`rules.yml` + `scripts/rules.py check|active|prune`) with scope inheritance, read-time expiry filtering, mechanical pruning of expired temporary rules and closed `until_closed` workarounds, stale permanent rule review surfacing, board sprawl detection, `hygiene.py` integration, and `cos_rules_list` / `cos_rules_active` tools in `cos-ops` (#5494).

## 0.37.209 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.208 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.207 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.206 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.205 - 2026-12-27

- `chief-of-staff`: added a standing **Compaction hygiene** rule in `SKILL.md` (cross-referenced from `roles/pm.md`) keeping durable state in `board.md`/repo files, capping `/compact` focus to a ~5–10 line pointer without verbatim summary preservation, and specifying the 3-way compaction choice by role (`shake` -> capped `handoff` for long-lived coordinators; `shake` -> native `summarize` mid-problem and `handoff` at phase/task boundaries for single-task leads) (#5490).

## 0.37.204 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.203 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.202 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.201 - 2026-12-26

- `chief-of-staff`: exclude `idea`-labelled sub-issues from parent epic `stories` and `progress` counts in `factory.py` and `factory_work.py` so they appear only in the folded Ideas section and do not count as remaining epic work (#5464).

## 0.37.200 - 2026-12-26

- `chief-of-staff`: tightened **Delegate, don't investigate** in `SKILL.md` and `references/starting-leads.md` to delegate multi-file, log, session-list/history, and bulky report lookups (>~10 KB or >2 reads) to a `research` subagent or the owning PM/worker (#5168).
- `chief-of-staff`: exclude `idea`-labelled issues (case-insensitive) from active counts, epics, owner backlog, ready queue, and pipeline stages in the Factory Dashboard (`factory.py`, `factory_work.py`, `factory.html`), collecting them into a collapsed-by-default `Ideas (N)` `<details>` section that is omitted when empty (#5457).

## 0.37.199 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.197 - 2026-12-26

- chief-of-staff: the dashboard shows work queued behind another open PR (a stacked PR) or an open `blocked_by` issue as `Waiting for <repo>#<n>`, linked, with its own filter and count, instead of Stalled (#5412).

## 0.37.196 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.195 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.194 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.193 - 2026-12-25

- chief-of-staff: the dashboard reads every open issue and open PR of a repo, 50 a page, instead of the newest 100 and 60; the cap note shows only past 1,000 (#5389).

## 0.37.192 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.191 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.190 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.189 - 2026-12-25

- The factory dashboard reads every PR of a session's `omni.pr` label, not only a label holding one (#5343).

## 0.37.188 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.187 - 2026-12-25

- Factory Dashboard, Active Initiatives (#5337): a chat of the owner's that nobody used for `dashboard.standalone_moving_days` (5), nor any session under it, folds into Other work as `Your idle chats`, oldest first, and returns when used; one that runs or has an open question stays. A project manager's card marks the initiative of the item it names (`blocked_ref`), or, naming none, the one initiative that holds every issue and PR its question links.

## 0.37.186 - 2026-12-25

- Factory Dashboard, Active Initiatives (#5331): a PR or session joins an issue only by a claim, a closing reference or a `Part of #N` line, so a coordinator's children, a plain `#N` and an equal number in another repo no longer merge unrelated work into one row. Alerts and one-off runs (`alert: …`, `job: …`) show in Other work, a plugin or system prompt is no row summary, and an ask that names no item marks the initiative of the session that asks. `migrate_needs_owner.py` counts such an ask as its session's items' own instead of opening a second one.

## 0.37.185 - 2026-12-25

- `migrate_needs_owner.py` moves `needs-owner` items to asks and `loop:hold`, writing nothing until `--apply` names an approved dry run; intake skips an item with an open ask (#5286).
- **Factory Dashboard.** Active Initiatives lists started epics and standalone work only, with a state from real progress (needs you, moving, all stories done, stalled); parked and all other work is folded below with counts, every list sorts both ways, and a note names repos past the read cap. `dashboard.epic_moving_days` and `dashboard.standalone_moving_days` set the windows; `dashboard.stale_hours` is read by nothing (#5287).
- **Factory Dashboard.** The Claim Gaps tab is gone: an untouched PR shows as stalled in Active Initiatives, or in Other work (#5296).
- **Factory Dashboard.** The Backlog tab is now **Ready to build**: approved specs nobody works on, by epic, bugs first, sorted by the wait since approval. Its epic's row counts and links them instead of listing them (#5297).
- **Factory Dashboard.** Sessions & Hosts keeps running and failed sessions and failing scheduled tasks expanded, and folds idle sessions, offline hosts and the session tree under headers with their counts (#5300).
- **Factory Dashboard.** A project manager's session and cards show its own repo, from the `managers` entries of `cos.yml`, instead of the chief of staff's. A card's waiting time is the `created_at` the server gives it; a card with none shows `time unknown` and is listed last, instead of taking its session's last activity (#5322).

## 0.37.184 - 2026-12-25

- **Factory Dashboard.** Needs You Now counts open asks only, urgent first; parked `loop:hold` issues are listed as the Owner backlog outside the count; asks that are over close themselves (#5285).
- Factory Dashboard: a session kept with `sys_session_keep` is read as kept, and its row carries the
  redacted reason as `keep_reason` (#5302).

## 0.37.183 - 2026-12-25

- `notify-owner` (`scripts/notify_owner.py`, send and setup): a title-and-link push to the owner's phone through a mode-0600 Apprise config file, with or without Omnigent (#5294).

## 0.37.182 - 2026-12-24

- Factory Dashboard UX (#5272): **Needs You Now** splits quick approvals, grouped question cards and a
  collapsed drawer of board reminders; **Active Initiatives** shows state and estimated `%` progress,
  from auto-discovery plus an optional `initiatives.yml` managed by the new `scripts/initiatives.py`
  (`dashboard.initiatives`, `dashboard.stale_hours`); the other views moved to tabs below.

## 0.37.181 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.180 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.179 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.178 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.177 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.176 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.175 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.174 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.173 - 2026-12-23

- chief-of-staff: the chief of staff and the project manager act as assertive product owners on a feature ask (push back, prior art first, YAGNI), and pass a clear bug or a small fix on as asked (#5218).

## 0.37.172 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.171 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.170 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.169 - 2026-12-23

- `chief-of-staff`: `state_handoff.py` checks a `STATE.md` handoff (at most 8 KiB, three required sections) and whether a long-lived session may compact or rotate: a 150,000-token floor, post-compaction headroom and a cooldown (#5197).

## 0.37.168 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.167 - 2026-12-23

- `chief-of-staff`: `SKILL.md` is a short index; its text moved verbatim to `references/`, loaded on demand. `roles/pm.md` declares `tools:` (#5182).

## 0.37.166 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.165 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.164 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.163 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.162 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.161 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.160 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.159 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.158 - 2026-12-23

- `hygiene.py --wip` no longer reports a bot's draft PR (Renovate, Dependabot) as stalled with no active lead (#5138).

## 0.37.157 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.156 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.155 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.154 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.153 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.152 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.151 - 2026-12-22

- The project manager role is now an agent file, `agents/pm.md`, so a session can start as one; its rules stay in the skill's `roles/pm.md` (#1068).

## 0.37.150 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.149 - 2026-12-22

- A project manager and a live lead no longer both post an owner card for one PR: `roles/pm.md` says the lead posts its own, and the manager only when it owns the step or the lead cannot post cards (#5071).

## 0.37.148 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.147 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.146 - 2026-12-22

- **The chief of staff follows leads by subscription (#4290).** The supervisor left `omnigent_agent.py`, and with it the `Supervisor [act]` posts, the automatic nudges and revives and the repo-wide stall and nightly alarms. The skill now reads Omnigent's own notices (`quiet_seconds` keeps them few) and sends the one nudge or revive itself. `intake_dispatcher.py` still finds approved specs, bugs and dequeued or red PRs from GitHub.
- **`portfolio.py`, optional.** It keeps the `<registry stem>.state.json` and `.events.jsonl` that the page, the cos-console mod and `cos_registry_list` read, and only reads sessions. The small-model triage and the standing-decision reader moved here from `omnigent_agent.py`.
- **`queue_trends.py`** keeps the merge queue's flake and rejection trends, as a one-shot report for a daily scheduled task. `portfolio.py` flags a lead that sat idle 2 hours on one wait.
- **Adopt:** run `portfolio.py --registry <file> --adopt` where `supervise --console` ran. `direct_idle_minutes` and `verifier_local_checkout` in `cos.yml` still load and are read by nothing.

## 0.37.145 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.144 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.143 - 2026-12-22

- `hygiene.py --wip` closes its blind spots: it reads up to 10 pages of PRs, issues and board items before it reports a repo as truncated; reports a partly done epic whose every open sub-issue is stalled; reports at once a claim or `In progress` item whose session is archived or gone (looked up at the setup's `server`, or by `--session-status-cmd`); and links a PR to an issue only by a closing keyword, so `Refs #n` no longer hides an orphaned claim. New opt-in watchdog checks report an earlier hygiene report over 36 hours old (`--report-file`) and a paused or missing standing scheduled task (`--require-task`). The skill and the project manager role now say to fix the system behind each bug, drop or inefficiency too (#5035).

## 0.37.142 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.141 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.140 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.139 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.138 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.137 - 2026-12-22

- The `chief-of-staff` skill and its project manager role carry five coordinator rules every setup had to copy by hand: look for the goal under an ask and prefer a general redesign to a patch; leave a lead alone until it lands or asks; break a design discussion out to a `--direct` lead; place work at the narrowest layer that reaches its readers and merge new rules into the ones they touch; and weigh a design's per-call overhead (#4995).

## 0.37.136 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.135 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.134 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.133 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.132 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.131 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.130 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.129 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.128 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.127 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.126 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.125 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.124 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.123 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.122 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.121 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.120 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.119 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.118 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.117 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.116 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.115 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.114 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.113 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.112 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.111 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.110 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.109 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.108 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.107 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.106 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.105 - 2026-12-20

- intake_dispatcher.py's note names engineering-loop's `loop.claim_holder`, where the claim records' reader moved from the gatekeeper (#4679).

## 0.37.104 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.103 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.102 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.101 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.100 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.99 - 2026-12-19

- `pin_update.py` marks a pack pin that moves by a major, or by a minor under 1.0, with `LABEL: risk:critical`, a `Label: risk:critical` commit trailer and a relay line, so the PR carries `risk:critical` and waits for an approval (#4674).

## 0.37.98 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.97 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.96 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.95 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.94 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.93 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.92 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.91 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.90 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.89 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.88 - 2026-12-17

- No changes in this package; bumped in lockstep.

## 0.37.87 - 2026-12-17

- No changes in this package; bumped in lockstep.

## 0.37.86 - 2026-12-17

- No changes in this package; bumped in lockstep.

## 0.37.85 - 2026-12-17

- No changes in this package; bumped in lockstep.

## 0.37.84 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.83 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.82 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.81 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.80 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.79 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.78 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.77 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.76 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.75 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.74 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.73 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.72 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.71 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.70 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.69 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.68 - 2026-12-15

- `cos_registry_list` returns only the state file's open `cards` and `attention` by default, so a sweep no longer overflows the MCP result with the `events` history; pass `include_history: true` for the whole file. `cos_start_gate_check` also sends `OMNIGENT_RUNNER_TOKEN`, the token a restricted session holds, on `GET /v1/hosts`, so it no longer gets HTTP 401 there ([#4400](https://github.com/kzarzycki/agent-skills/issues/4400)).

## 0.37.67 - 2026-12-15

- chief-of-staff: add stateless forge-driven GitHub intake and event dispatcher (`scripts/intake_dispatcher.py`) with swappable Seam 2 runtime port, deterministic cooldown deduplication, `--bootstrap`, `--dry-run --json`, and optional `managers[].session` in `cos.yml` (#4327).
- `cos-ops` finds its GitHub token in `GITHUB_COS_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN`, then gh's own hosts file (`GH_CONFIG_DIR`, else `$XDG_CONFIG_HOME/gh` or `~/.config/gh`), so a stdio MCP server whose runner exports no token still authenticates; a `cos_tracker_issue` write with no token anywhere refuses with what to set instead of sending a request GitHub answers 401. It still starts no process, so a token gh keeps in the OS keyring is named in the refusal, not read ([#4351](https://github.com/kzarzycki/agent-skills/issues/4351)).

## 0.37.66 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.65 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.64 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.63 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.62 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.61 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.60 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.59 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.58 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.57 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.56 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.55 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.54 - 2026-12-14

- Move `cos.role.yaml` and `pm.role.yaml` into `chief-of-staff/skills/chief-of-staff/contracts/` so role capability contracts referenced by `SKILL.md` are deployed with the installed skill package (#4177).

## 0.37.53 - 2026-12-14

- `chief-of-staff`: add generic `--wip` / `--wip-cmd` / `--wip-json` WIP-hygiene checks to `scripts/hygiene.py` detecting stalled draft PRs, orphaned claims/started issues, stale or closed `In progress` board items, and open epics with 100% closed sub-issues (#4153).

## 0.37.52 - 2026-12-14

- `chief-of-staff`: codify the 3-step interactive Weekly Audit & Planning ritual and `--direct` planning thread brief shape in `SKILL.md` (#4151).

## 0.37.51 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.50 - 2026-12-13

- Add standalone, shell-less `cos-ops` MCP server and CLI (`chief-of-staff/cos-ops/`) providing typed, path-jailed board, decisions, values, start-gate, registry, on-duty pointer, and optional read+issue-only tracker operations (#4141).

## 0.37.49 - 2026-12-13

- Add portable CoS and PM role capability contracts (`chief-of-staff/contracts/{cos,pm}.role.yaml`) and multi-target adapter compiler (`render_adapter.py`) targeting Omnigent, standalone native Claude Code, `antigravity-native` (`agy`), and Codex (#4140).

## 0.37.48 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.47 - 2026-12-10

- No changes in this package; bumped in lockstep.

## 0.37.46 - 2026-12-10

- No changes in this package; bumped in lockstep.

## 0.37.45 - 2026-12-09

- The values file is `cos.yml` in the setup's home folder (`--file` or `$COS_VALUES` still names any path, an older `cos-values.yml` too). `models.tiers` and every `hosts.*` key (`table`, `owner_requested_only`, `owner_requested_except`, `orchestration`) are gone and refused naming where they live now: agent models in loop.yml `agents:` (`loop_config.py`), host capabilities, `placement: manual` and `max_load` in Omnigent's host registry (`GET /v1/hosts`). `start_gate.py` reads that registry (the setup's `server` through `omnigent_agent.py hosts --json`, or `--hosts-json <file>`; exit 2 when it cannot): it refuses a `placement: manual` host unless `--owner-requested`, and on a host with the `orchestration` capability any verifier and any `agy` start outside a manager role, and keeps the `managers` registry check. `hygiene.py` scans the registry's hosts for pack lag (an offline one is not reached; `--hosts-json` too) and no longer judges `models.tiers` end dates (#4040).

## 0.37.44 - 2026-12-09

- `hygiene.py restate` scans a repo's `.agents/loop.md` and `docs/coding-standards.md` beside `CLAUDE.md` and `AGENTS.md`, in place of `docs/agents/*.md` (#4039).

## 0.37.43 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.42 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.41 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.40 - 2026-12-09

- chief-of-staff: `cos_page.py` and `pin_update.py` load the shared `_installed.py` from their folder instead of their inline resolvers, so they use the `omnigent-agents` skill of the tree they run from, else Claude Code's cache; SKILL.md states the rule (#4021)

## 0.37.39 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.38 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.37 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.36 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.35 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.34 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.33 - 2026-12-09

- A script that needs another package's skill and finds none, run from a git checkout of the pack, now says the checkout counts only with `AGENT_SKILLS_CHECKOUT=1`. Before, it said to install the package that ships the skill, though the skill sat beside it and only the checkout rule (#2485) had skipped it (#3600).

## 0.37.32 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.31 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.30 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.29 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.28 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.27 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.26 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.25 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.24 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.23 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.22 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.21 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.20 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.19 - 2026-12-08

- Pins each sibling package at the same release's tag (`ref: <sibling>-vX.Y.Z-dev`) instead of a `^X.Y.Z` range, so a project that pins `chief-of-staff` alone installs (#2767).

## 0.37.18 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.17 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.16 - 2026-12-08

- chief-of-staff: `apm.yml` lists `antigravity` in `targets:`, so a project that targets only Antigravity gets its skills in `.agents/skills/` (#3764)

## 0.37.15 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.14 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.13 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.12 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.11 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.10 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.9 - 2026-12-08

- Every dependency on a sibling package of the pack now selects its skills by name (`skills: [...]`), so apm 0.39 deploys `gatekeeper` loose into `.claude/skills` and `.agents/skills` like every other package, instead of as a native Claude plugin in `.agents/plugins/`, which is reported not to load in git worktrees or `claude -p`; apm 0.30 still deploys the same skills. A consumer that lists `gatekeeper` itself in its `apm.yml` adds `skills: [gatekeeper]` to that entry, since an unselected declaration makes apm install the whole plugin again (#3786).
- Each skill's `scripts/` ships a `.gitignore` holding `__pycache__/` in place of the `__pycache__` marker file, which apm 0.39 no longer deploys into a skill: the bytecode a script run or an import writes into an installed skill stays out of the consumer's `git status`, and apm leaves it out of the lock (#428). `gatekeeper.py` sets `sys.dont_write_bytecode` before it loads its sibling modules, so a gatekeeper run writes bytecode for none of them (#3786).

## 0.37.8 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.7 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.6 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.5 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.4 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.3 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.2 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.1 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.0 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.36.70 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.36.69 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.68 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.67 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.66 - 2026-12-07

- `cos_values.py`: add `verifier_host`, `verifier_checkout` and `verifier_local_checkout` (strings, default none) for the supervisor-started verifier, so the values check accepts them (#3721).

## 0.36.65 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.64 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.63 - 2026-12-06

- No changes in this package; bumped in lockstep.

## 0.36.62 - 2026-12-06

- No changes in this package; bumped in lockstep.

## 0.36.61 - 2026-12-06

- No changes in this package; bumped in lockstep.

## 0.36.60 - 2026-12-06

- No changes in this package; bumped in lockstep.

## 0.36.59 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.58 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.57 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.56 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.55 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.54 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.53 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.52 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.51 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.50 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.49 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.48 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.47 - 2026-12-03

- `hosts.owner_requested_except` (repo -> hosts) in `cos-values.yml` lets a setup say a host in `hosts.owner_requested_only` needs no per-start owner ask for one repo (a standing owner rule); `start_gate.py` honours it and `cos_values.py check` refuses an entry whose host is not in `owner_requested_only` or not in the repo's `hosts.table` row (#2699).
- `cos_values.py`: `direct_idle_minutes` now defaults to `240` (was `10`) so the direct-idle wakeup means a direct thread looks abandoned (#3580).

## 0.36.46 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.45 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.44 - 2026-12-03

- The hygiene scan's `restate` check now reads every Markdown file of a skill (role files such as `roles/pm.md` included, not only `SKILL.md`) and scans the `AGENTS.md` and `CLAUDE.md` in each `managers` entry's board folder, so a manager node file that copies a role sentence is reported (#2701).

## 0.36.43 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.42 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.41 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.40 - 2026-12-03

- The scripts that import `cos_values` (`cos_values.py`, `start_gate.py`, `decisions.py`, `hygiene.py`, `pin_update.py`) now carry a PEP 723 block naming PyYAML, so the `uv run <script>` the loader's error message tells people to run installs it (#2698).

## 0.36.39 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.38 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.37 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.36 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.35 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.34 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.33 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.32 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.31 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.30 - 2026-12-02

- The pin updater moves a pin on a `-dev` tag, or on an old `-next` tag, to the newest tag of either suffix, so a `-next` pin follows the `-dev` tags that replace it (#3334).
- No changes in this package; bumped in lockstep.

## 0.36.29 - 2026-12-02

- Role as an agent file: `chief-of-staff/agents/chief-of-staff.md` in the Claude Code subagent format, pointing at the `chief-of-staff` skill (#1067).

## 0.36.28 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.27 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.26 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.25 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.24 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.23 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.22 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.21 - 2026-12-01

- The values file's optional `verifier:` block (`route`, `model`, `fallback`) is gone: those keys are `verifier` entries of `agents.yml` now, so a file that still has the block fails `check` as unknown (#2979).

## 0.36.20 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.19 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.18 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.17 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.16 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.15 - 2026-12-01

- Factory Dashboard: claimed, orphaned or unclaimed on every in-flight PR and story with a *Claim gaps* list, a *Session tree*, and *Spend and limits* (Omnigent spend, circuit breaker status and events, burn rate per harness, spend by harness, model, host, project or role, cost per PR) (#3295)

## 0.36.14 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.13 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.12 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.11 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.10 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.9 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.8 - 2026-12-01

- **The chief of staff's spec, plan and merge records are a person's (#3181).** `approve ... --by` (removed) and `loop.delegate`/`loop.delegate_spec` are gone from the gatekeeper, and no setting names who approves: a card asking for a go is answered with `approve ...` from the account the chief of staff runs as (a person's account, never a bot's), and the "project's opt-out" paragraph is removed, since a policy can no longer narrow who approves. A consumer repo that set `owner:` or `delegate:` deletes the keys in the same PR that bumps its pins.
- chief-of-staff: `scripts/factory.py` serves the Factory Dashboard for any setup. It reads `server`, `board` and the new `dashboard.*` keys (repos, aliases, project ids, redaction words, optional Prometheus, bind address and port) from `cos-values.yml`, and binds 127.0.0.1 by default (#3238).

## 0.36.7 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.6 - 2026-11-30

- `cos_values.py`: add `queue_duty` (list of `owner/name`, default unset: every watched repo) for `supervise`'s repo-wide watches (#3180).

## 0.36.5 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.4 - 2026-11-30

- `cos_values.py`: add `direct_idle_minutes` (default `10`, non-negative number; `0` disables) for direct-session idle wakeups (#3195).

## 0.36.3 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.2 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.1 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.0 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.1.12 - 2026-11-30

- `pin_update.py` keeps `-next` pins on the `-next` line (`newest_tag(next_line=True)` selects only `-next` tags instead of promoting to stable tags); moving a `-next` pin back to stable remains a manual edit (#3157).

## 0.1.11 - 2026-11-28

- `cos_values.py` restores `hosts.orchestration` and `start_gate.py` enforces per-host-role `agy` start rules: worker hosts allow `agy` starts under the existing table and `owner_requested_only` guards, while the orchestration host refuses verifiers and allows `agy` only for `role=manager` (#3091).

## 0.1.10 - 2026-11-28

- `decisions.py log --diff <file|->` stores a unified diff under the entry as a fenced `diff` block, cut at 80 lines with the rest kept in a file beside the log; `digest` prints it under the entry. The skill says an automation change reaches the owner as a diff (#3028).

## 0.1.9 - 2026-11-27

- The values file takes an optional `verifier:` block (`route`, `model`, `fallback`), the setup's default verifier, checked by `cos_values.py` (#2840).

## 0.1.8 - 2026-11-27

- `pin_update.py` follows a pin's own line: a `-next` pin moves to the newest newer tag of either line and never down to stable, a stable pin ignores `-next` tags, and every dependency pinned to a tag of the pack's repo moves by its own package prefix (#2772).

## 0.1.7 - 2026-11-26

- `pin_update.py` also runs `apm update` (transitive packages too) and `apm audit`, rolls back an install that removes a skill, and commits with a compare link per moved pin; hygiene's pack-lag check reads every package of a lock (#2706).
- `pin_update.py` also runs when only a sibling package has a newer release (#2706).

## 0.1.6 - 2026-11-26

- chief-of-staff: the pin updater reads the new release's `bump-from.yml` and, for a pin older than its `oldest`, refuses the jump and names the release to bump to and land first (#2709).

## 0.1.5 - 2026-11-26

- chief-of-staff: one values file, `cos-values.yml` in a setup's home folder, and `scripts/cos_values.py`, the loader every pack script imports: it checks each key, names an unknown or missing one, and gives a setup with no file the pack defaults (#2484).
- chief-of-staff: `cos_page.py` resolves the installed copy of `omnigent-agents`, never a developer checkout of the pack: a checkout (a git tree holding the marketplace file) is searched only where `AGENT_SKILLS_CHECKOUT` is set, as the pack's own tests set it (#2485).
- chief-of-staff: `scripts/decisions.py`, the decision log and morning digest: `log` appends a decision and refuses one with no undo line, `digest` drafts the morning digest from the log and the board's `## Needs the owner` and sends nothing, `sent` records the hand send; it reads `decisions.*` and `cos_session` through the values file (#2486).
- chief-of-staff: `scripts/start_gate.py`, the start gate: `check --repo --host` refuses a host the values file's `hosts.table` does not list for the repo, an `hosts.owner_requested_only` host the owner did not ask for, and a repo in a `managers` scope started outside its manager's registry; with no table it allows any host (#2487).
- chief-of-staff: `scripts/hygiene.py`, the nightly hygiene scan: it reports a board over 4 KB without rewriting it, archives a reaped lead's report after 14 days (never one a registry or state file still names), names `budget`, `parked` and `models.tiers` entries past their end date, any package behind the pack's latest release on each host, and a setup file that restates a pack sentence, and ends with the hosts and repos it did not reach; it reads `hygiene.repos` (the retention, board limit and authors are fixed) (#2488).
- chief-of-staff: `scripts/pin_update.py`, the pin updater: moves a consumer repo's pack pin to the newest `pin.tag_prefix` release tag, installs it and relays an `ACTION NEEDED:` line to `cos_session`; it skips on uncommitted edits to the lock or deployed files, rolls back a failed install, commits nothing and refuses the pack's own checkout (#2489).
- chief-of-staff: `roles/pm.md`, one project-manager role template for a tree of coordinators, with each hard limit and its reason; a project's scope, registry and board come from `managers` in the values file, its own limits from its node's instructions (#2490).
- chief-of-staff: the skill gains the generic rules both setups kept outside the pack: steward mode (replaces "an approval prompt stays the owner's"), a refusal is not a stop, cards only for the owner, card-first asking where a card tool exists, stopping and cleanup by verified id, ops go to hygiene, fall-back for an experimental agent kind, and a section for aligning with another setup on the issue or PR (#2491).
- chief-of-staff: the values loader drops the keys the owner's scope sweep removed (a values file that sets one fails as an unknown key), the sample files no longer set them, and the decision log names the CoS session from `cos_session` only (#2554).
- chief-of-staff: the pack's own CI finds its scripts in the checkout it runs in: a checkout counts when it is the `GITHUB_WORKSPACE` of the job running there, so main's push run, the nightly and the tag check run `nightly.py moved` again (#2560).
- chief-of-staff: the hygiene restate check also reads the board's `## Standing decisions` section, and a values file that sets no hosts no longer reports the local hostname as "not reached" (#2459).

## 0.1.4 - 2026-11-24

- chief-of-staff: the `USER NEEDED` row covers only a lead with no card open: a lead's own question goes back to it to ask on its card, and one that spans projects goes on the chief of staff's own card (#2170).
- chief-of-staff: a `card-waiting` event (a lead's card unanswered past 4 hours) is answered only under the owner's standing decision to act in their name; otherwise nothing is sent (#2170).
- chief-of-staff: Authority says a lead records an approval the owner gave on its own card, and a brief never tells a lead not to run `approve` (#2170).

## 0.1.3 - 2026-11-23

- `chief-of-staff`: owner-approval delegation is an optional mode the owner turns on and off on the root board, under which each project manager answers its own project's question cards and the chief of staff its own leads' and cross-project ones, through the card, logged with its undo, with the owner-only kinds left on the card and `loop.delegate_spec: false` as a project's opt-out; and a tree of coordinators (nodes, one writer per board, cards as the owner channel, asks down and reports up, the decision log) is described once in the skill, with the board's dated archive (#2044).

## 0.1.2 - 2026-11-22

- chief-of-staff: a lead takes one request or epic; a new, unrelated item goes to a fresh lead, never to one that is running or done (#1830).

## 0.1.1 - 2026-11-22

- chief-of-staff: the one-writer rule names a lead that merges, not rebases, in a shared checkout (#1768).

## 0.1.0 - 2026-11-22

- chief-of-staff: the first release, split out of `engineering`. It holds the `chief-of-staff` skill and, under `cos-console/`, the cos-console mod, still its own plugin so it stays enabled only in the chief of staff's home. It depends on `loop` and `omnigent`; `cos_page.py` finds `omnigent_agent.py` in the `omnigent-agents` skill wherever the host installed it (#615).
