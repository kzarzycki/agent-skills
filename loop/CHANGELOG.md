# Changelog

## Unreleased

New entries are files in [changelog.d/](changelog.d/), one per issue, until a release moves
them here.

## 0.37.254 - 2027-01-02

- Documented that under a standing owner delegation, a coordinator may record `Approved: pass` (`By: owner`) directly with the delegated reason when converging on bounded findings, escalating to the owner when passes are not converging or an owner-only boundary is crossed (#5874).

## 0.37.253 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.252 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.251 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.250 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.249 - 2027-01-01

- Updated `references/hygiene-routine.md` and `issues.md` to bind Goal and Standing Promise teams to their GitHub issue as single charter, documenting `unowned` visibility, the four measurement states (`unknown` never `green`), code-driven wakes, outcome ratchet (`target` -> `kept`), and `## Lead state` resumption (#5781).

## 0.37.248 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.247 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.246 - 2027-01-01

- Added one-page backlog & PR hygiene routine (`references/hygiene-routine.md`) and updated `issues.md` with the three-level `Goal / Standing Promise -> Epic -> Issue` hierarchy (#5777, #5778).

## 0.37.245 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.244 - 2027-01-01

- engineering-loop, verify: a verifier's report says `Door: two-way` or `Door: one-way` beside `Risk:`, and `stamp`,
  `cloud_verifier.py` and `one_shot.py` keep the line. A one-way change takes the owner's own yes on its exact head, never
  a standing instruction (#5774).
- engineering-loop: how a question is shown is the asking tool's decision; no approval needs Omnigent, a card or an id.

## 0.37.243 - 2027-01-01

- engineering-loop: `brief` and `loop.py deviations` read the PR body's `Spec deviations:` line with the gatekeeper's
  `pr_lint.py`, the one parser of a PR body, and refuse exactly what they did (#5775).

## 0.37.242 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.241 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.240 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.239 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.238 - 2026-12-31

- A lead's `Impl:` line and the loop's role files no longer put a private session host on a public repository (#5741): the link is `/c/<session id>` there, which `LOOP_SESSION_URL` now takes too.

## 0.37.237 - 2026-12-30

- `claim` posts no private or tailnet host on a repository the forge does not say is private (#5739): `Session:`, `From:`, `Owner:` and the `Session` field hold `/c/<session id>`, which still matches the claiming session.

## 0.37.236 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.235 - 2026-12-30

- Issue titles are imperative, naming the change to make (`issues.md`, Titles) (#5709).

## 0.37.234 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.233 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.232 - 2026-12-29

- No changes in this package; bumped in lockstep.

## 0.37.231 - 2026-12-29

- No changes in this package; bumped in lockstep.

## 0.37.230 - 2026-12-29

- `loop_metrics.py` says where the week's ready->merged time went (#5659): review, fixing, checks, waiting for a machine, waiting to land and unknown, step runs and minutes per PR, and how often a step ran twice; `--prs` adds a line per PR. A PR landed before this has its phases printed `unknown`.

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

## 0.37.225 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.224 - 2026-12-28

- engineering-loop: a lead closes a finished worker or verifier as soon as it collects its output, by default, rather than at cleanup; a `--pr` worker and a reused verifier stay (#5629).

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

- `engineering-loop`: `loop.py` (`over_budget()` / `brief`) now honours recorded owner `Approved: pass` (`By: owner`) PR comments for strictly one additional pass per recorded go (never unlimited), and `SKILL.md` explicitly bans opening a replacement PR to reset the pass budget (#5566).

## 0.37.216 - 2026-12-27

- engineering-loop: add a concise pre-Pass-1 concurrency and stateful-code checklist to `lead.md` and `worker.md` requiring enumeration and a deterministic test per applicable failure/interleaving ordering (**crash**, **timeout**, **retry**, **disconnect**, **delete**, **two at once**) before Pass 1 verification (#5565).

## 0.37.215 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.214 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.213 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.212 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.211 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.210 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.209 - 2026-12-27

- engineering-loop: reword `Multi-PR merge-check queue` to `Multi-PR merge-gate queue` in `references/cloud-worker.md` so it no longer contains the retired `check queue` landing-path substring (#5539).

## 0.37.208 - 2026-12-27

- engineering-loop: cross-link `cloud-run`'s reusable `agy-cloud` multi-PR merge-check queue brief template and generator helper from `references/cloud-worker.md` (#5506).
- Add an offline test fixture isolation rule and minimal pytest fixture snippet to `engineering-loop`'s `coding-standards.md` so tests isolate `HOME`, XDG cache/config dirs, git config/templates, and `PATH` from host state (#5507).

## 0.37.207 - 2026-12-27

- `verifier_pass.py`: allow an evidence-only Codex re-verify on an unchanged PR head when every Codex verdict on that head has a valid timestamp, the latest ended `SATISFIED: no` (with no `SATISFIED: yes` pass, including `same-family`), and a newly created (`created_at`) trusted non-verifier PR comment carrying an explicit evidence marker (`## Evidence`, `Manual:`, `Evidence:`, or `Proof:`) was posted strictly after every verdict timestamp; keep plain updates, comment edits, `## Verifier question` comments, folded-example overrides, and missing/ambiguous timestamps refused (#5470).

## 0.37.206 - 2026-12-27

- engineering-loop: instruct triage and worker rework to stop stacking point guards and rethink the underlying design when the same class of finding returns in a second review pass (#5508).

## 0.37.205 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.204 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.203 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.202 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.201 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.200 - 2026-12-26

- engineering-loop: replaced stale `levels` and `risk.critical_paths` prose in `SKILL.md` with `risk.levels` (#4815); restored the `scripts/job.py` Linux/macOS phrase in `verifier.md` within its size and line ceilings.
- `engineering-loop`'s `gatekeeper.py` and `approvals.py` entry points now run the `guards` skill's `approve_guard.py --check-role` before forwarding `approve` or `record approval`, refusing worker, verifier, and land sessions outside Claude Code (#5113).
- `engineering-loop`: `loop.py brief` now allows a pass past `workflow.max_passes` (plus its one scoped pass) when the newest pass was satisfied with no blocker or major open and every commit added since is a merge of the base branch (including conflict resolutions), and scopes the brief to the merge (#5116).
- engineering-loop: clarify in `lead.md` (`token-and-impl-lines`) that the PR body's `Impl:` signature line is the one sanctioned place for the model name, and add `no-worker-owner-cards` to `worker.md` and `verifier.md` forbidding direct `sys_ask_user_question` calls (#5167).
- Align the `slow` test marker rule in `engineering-loop`'s `coding-standards.md` with `pyproject.toml`: tests that take seconds carry `@pytest.mark.slow` and the reason, while quick tests that must start a process stay in the PR's gate and state why they cannot use a stub (#5305).

## 0.37.199 - 2026-12-26

- verify: the verifier runs every mutation patch before its verdict, reports each survivor as its own finding, and an unsatisfied report names what it did not read (#944).
- engineering-loop: worker.md says to read the remote branch after a push refused with `Cannot update this protected ref`, since it may have landed (#950).
- engineering-loop: `scripts/verifier_replay.py` scores a candidate `verifier.md` or verifier model before it is adopted, on the project's `.agents/verifier-replay.yml`: past changes that passed review and then broke main, each with a one-line answer, plus clean controls. `run` rebuilds the repo at each reviewed head and runs the verifier command given, `score` prints how many misses it catches and blocks and how often it stops a clean change, and `check` validates the set.
- engineering-loop: `scripts/verifier_metrics.py` counts After-merge failures beside reverts as misses: a line `After-merge failure of #<pr>` in an issue's or a merged PR's body, which the lead writes when a failed After merge check or a red nightly is traced to a PR. A PR counts once a period. The table's last line is now `after no satisfied verdict: reverts <n>, After-merge failures <n>`, and `--json` adds `unmatched_failures`. A verifier whose signature ends on a session link no longer gets a row per session.

## 0.37.197 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.196 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.195 - 2026-12-26

- A cloud VM's verifier pass is waited on with `wait-for --stall 0`, since `claude -p` prints nothing until it ends and
  the 300 s default killed it; a verifier brief with no `verify` skill to name says how to get one (#5301).

## 0.37.194 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.193 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.192 - 2026-12-25

- `references/incubating.md` documents `incubating.stale_days` (default `30`) in place of the former `STALE_DAYS` constant (#1331).

## 0.37.191 - 2026-12-25

- `loop.py brief` now points the verifier at the `verify` skill's `SKILL.md` file path in the checkout and instructs reading it as a file rather than invoking it with the Skill tool (which refuses skills with `disable-model-invocation: true`), and `verifier.md` states the same rule (#5259).

## 0.37.190 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.189 - 2026-12-25

- cloud-lead.md: a worker or verifier a cloud lead creates carries `omni.pr` beside `omni.role` (#5343).

## 0.37.188 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.187 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.186 - 2026-12-25

- The lead records an approval given on its question card with `approve --question-id <id>` (#5304).
- The verifier checks that the head proof ran the PR's end-to-end test and that the test fails without the change, and writes
  `Behaviour change: no (<test>)` on a refactor, where `land.head_proof.test_paths` is set (#5306).

## 0.37.185 - 2026-12-25

- **`adopting.md` names the triggers the approvals workflow needs** to run again when a proof is recorded (#2163).
- The role files ask the owner through `ask.py` and park an issue with `loop:hold`; nobody sets `needs-owner` by hand, and a board move approves nothing (#5286).

## 0.37.184 - 2026-12-25

- `loop.py ask-guard` flags a turn that ends `USER NEEDED` with no open ask (#5285).

## 0.37.183 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.182 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.181 - 2026-12-24

- The verifier docs describe cloud-first cross-family verification (`claude-cloud` and `agy-cloud`) and keep production data out of its VMs (#5219).
- `cloud_verifier.py verify` with no model configured no longer refuses: it passes none, says the harness default is used, and the report names the model the CLI says ran. `seed` stops copying the host's `loop.yml` into the environment and removes an old copy (#5258).

## 0.37.180 - 2026-12-24

- `approvals-and-merge.md`: a `verifier: required` bot lane follows its risk level's `reviewed_by` (#5252).

## 0.37.179 - 2026-12-24

- engineering-loop: a cloud lead's `claude-cloud` children take its permission mode, repository and cloud environment, with the PR branch as the ref, in place of `permission_mode: auto` and the agent's defaults, so a lead that skips approval starts no worker that stops on a prompt (#5250).

## 0.37.178 - 2026-12-24

- **loop:** references show how to declare a `ux` verifier angle, and when a lead may challenge a smaller user-facing spec and takes a UX regression to the owner (#5249).

## 0.37.177 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.176 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.175 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.174 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.173 - 2026-12-23

- engineering-loop: the lead pushes back on a narrow, misplaced or reinvented enhancement of size M or up and checks open-source prior art before speccing it; `loop.py spec-challenge <issue>` names the skill that challenges its spec once before the approval ask, from `.agents/loop.yml`'s `workflow.stage_skills.spec_challenge` (default `spec-challenger`, `none` turns it off) (#5218).

## 0.37.172 - 2026-12-23

- `engineering-loop`: a repo can declare extra, independent verifier passes in `.agents/loop.yml`'s `verifier.angles.<name>`: a skill, and the paths, diff patterns, labels or risk levels that trigger it. `loop.py angles-due <pr>` says which are due, read from the PR's base branch with no model call, and `loop.py brief` and `loop.py stamp` take `--angle <name>`. Every angle is off by default, so nothing changes until a repo turns one on (#5217).

## 0.37.171 - 2026-12-23

- `engineering-loop`: `loop.py brief` no longer counts a pass whose head only takes the base in since the pass before it (a rebase with every commit unchanged, or a clean merge of the base) toward `workflow.max_passes`; that head still needs its verdict (#5173).

## 0.37.170 - 2026-12-23

- `engineering-loop`: `lead.md` declares `tools:` frontmatter. A lead keeps every tool and MCP server only with an `omnigent-agents` from this release; an older one launches it lean and lets `reap --merged` archive it (#5196).

## 0.37.169 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.168 - 2026-12-23

- `approvals-and-merge.md` documents the `patch-id` verdict carry-over and `record verdict --force` (#5198).

## 0.37.167 - 2026-12-23

- `engineering-loop`: citations point at the moved gatekeeper and omnigent-agents files (#5182).

## 0.37.166 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.165 - 2026-12-23

- engineering-loop: a worker self-checks (affected tests, lint, acceptance) before the first verifier pass, hands multi-file reads to subagents and condenses long output (#5183).

## 0.37.164 - 2026-12-23

- The pass budget skips same-family passes that `verifier.cross_family: preferred` holds (#5171).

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

- No changes in this package; bumped in lockstep.

## 0.37.157 - 2026-12-23

- **Breaking:** `cloud_verifier.py` refuses a harness outside `harnesses:` (with no list, any but the invoking one)
  before it launches anything. See MIGRATING.md (#5009).
- A cloud lead starts its verifier only on a harness `loop_config.py harnesses` prints (#5009).

## 0.37.156 - 2026-12-23

- `loop.py claim` and `claim --pr` no longer refuse the claiming session as another one (#5118): a claim is the run's when any of `LOOP_SESSION_URL`, `OMNIGENT_SESSION_URL` or `OMNIGENT_SESSION_LINK` holds its link, not only the first that is set, and a trailing slash on the recorded link is ignored. A link no variable holds is refused as before.

## 0.37.155 - 2026-12-23

- loop: splitting an epic is a stage: the Practice table gains `split` (default `to-tickets`), whose output is a split manifest the lead applies as sub-issues (#617).

## 0.37.154 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.153 - 2026-12-22

- The `lead`, `worker`, `verifier` and `land` role files carry the frontmatter the Omnigent driver reads for a
  session's tools, phase label and one-per-PR rule; `land.md` is new and only labels a session (#1069).

## 0.37.152 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.151 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.150 - 2026-12-22

- The verifier role lists a check its host cannot run, and the PR's gate or posted proof already covers, under `Out of scope:` instead of `Not run:`, so it no longer turns a clean pass into `SATISFIED: no` (#5076).

## 0.37.149 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.148 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.147 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.146 - 2026-12-22

- **A lead arms its own wake (#4290).** `lead.md` and `cloud-lead.md` replace the `Waits:`, `Handback:` and `READY FOR VERIFIER:` lines, which only a supervisor daemon read, with `sys_session_subscribe` (or `subscribe: true` at the create), `sys_pr_watch` (checks, reviews, merge, and `loop:dequeued`) and `sys_reminder_set`. A cloud lead starts its own verifier with `sys_session_create(required_capabilities=...)` from two lines of its brief, `Verifier workspace:` and `Verifier needs:`, else in its worker's VM. The claim reads the session link from the runner's `OMNIGENT_SESSION_URL`, so no command carries an `OMNIGENT_SESSION_LINK=` prefix. After the merge the lead runs `reap --merged --pr <n>` itself, and nothing watches a `Waiting on:` record's deadline but the lead that wrote it.

## 0.37.145 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.144 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.143 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.142 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.141 - 2026-12-22

- In a linked worktree `loop.py` reads the main checkout's gitignored `.agents/loop.local.yml` below the worktree's own,
  key by key, and the loop line tells an agent to read the main checkout's `CLAUDE.local.md`, `AGENTS.local.md` and
  `.agents/loop.local.yml` too. Copy the new line from `SKILL.md` to your `AGENTS.md` (#4991).

## 0.37.140 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.139 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.138 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.137 - 2026-12-22

- No changes in this package; bumped in lockstep.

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

- engineering-loop: briefs give the goal, pass/fail criteria and a stop condition; every role checks another agent's claim before acting on it; Claude effort stays on the harness default unless overridden (#4951).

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

- The loop's switch is `workflow.enabled: false` in `.agents/loop.local.yml` (any `.agents/loop.yml` layer, a boolean, default true); the loop line in `AGENTS.md`, `SKILL.md` and `init_loop.py`'s next step name it instead of the prose line `Engineering loop: off`, which nothing reads (#4595).

## 0.37.122 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.121 - 2026-12-21

- New standalone `verify` skill (`disable-model-invocation: true`): the verification protocol (criteria first, run the checks, probe, mutate, structured verdict) a human runs as `/verify` or a verifier agent's brief calls; `verifier.md` builds on it and `loop.py brief` names it as the protocol, the brief's parameters being its run parameters (#4759).

## 0.37.120 - 2026-12-21

- `scripts/init_loop.py` scaffolds `.agents/loop.yml` and a starter `.agents/loop.md` for rung 2 or 3 of the adoption ladder, additively and fail-closed like the gatekeeper's `init.py` (#4598).

## 0.37.119 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.118 - 2026-12-21

- Depends on the new `cloud-run` and `cloud-run-hooks` packages; `cloud_verifier.py` reads the environments client from the cloud-run skill (#4758).

## 0.37.117 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.116 - 2026-12-20

- The loop's workflow keys live in `.agents/loop.yml`'s `workflow:`: `loop.py` reads `workflow.session_required` and `workflow.session_field_id` there (and `session-field` writes the id there), never the policy, and `cloud_verifier.py env-sync --landed` checks a landing's setup script for the gatekeeper (#4755).
- The verifier pass budget is the loop's: `.agents/loop.yml`'s `workflow.max_passes` (default 3), which `loop.py brief` enforces (one scoped pass past it, ignoring force-pushed and unlandable passes), and which the gatekeeper never reads. The `Cap:` line no longer lands a PR; past the budget the lead narrows, escalates for a go, or parks (#4832).

## 0.37.115 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.114 - 2026-12-20

- engineering-loop holds the loop tooling the gatekeeper had (#4681): `scripts/verifier_pass.py` (the shared Codex pass predicate, which finds the gatekeeper's `folding.py` itself), `scripts/verifier_metrics.py` and `scripts/loop_metrics.py`, unchanged in what they report. `loop.py claim --pr` refuses, writing nothing, while a closing issue has no `## Plan` comment and `.agents/loop.yml`'s `workflow.stage_skills` names a `plan` skill (the check `check build` made on `practice.plan`). The roles name `workflow.stage_skills` where they named `practice`.

## 0.37.113 - 2026-12-20

- Heavy runs go behind the host's queue (#4757): `mutate.py` runs the head and each patch behind `GATEKEEPER_RUN_PREFIX` and has no short lane or host slot of its own; its log's line 3 is `head: exit <n> in <s> s`, and the head run always runs. references/long-runs.md is the host queue, the resources package's `heavy`.

## 0.37.112 - 2026-12-20

- `loop` depends on the `guards-hooks` package (renamed from `gatekeeper-hooks`); the ignored-branches setting is `.agents/guards.yml`'s `ignore_branches`, not `loop.ignore_branches` (#4756).

## 0.37.111 - 2026-12-20

- `.gatekeeper.yml`'s risk settings are one `risk.levels` table: the pre-commit check and the docs follow the gatekeeper (#4753).
- Two-part key renames: part 1 adds `.release-hold` naming its issue and part 2 deletes it, and while it is on main the pack's Release workflow cuts no release, a hand-run one included (references/approvals-and-merge.md) (#4808).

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

- `loop.py` takes over the agent tracking the gatekeeper dropped (#4679), with every record's format unchanged: `claim <issue> [--takeover|--release]` (the early claim), `claim --pr <pr>` (building's claim, assignees and the PR's `Owner:` record, once `check build` passes; refused while another session holds an issue), `record waiting <pr>` and `session-field`; `release` reads them there. lead.md runs `loop.py claim` and `claim --pr`, and references/agent-tracking.md documents the records. lead.md's `release` line sets the session link too, since without it `release` cannot tell the lead's early claim apart and ends none. `claim --pr` reads the PR's base's policy (`loop.session_required`, `loop.session_field_id`), as `check build <pr>` does, not the default branch's.

## 0.37.104 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.103 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.102 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.101 - 2026-12-19

- The lead records an approver's go for a `merge: approval` PR with `approve merge <pr> --head <sha>`, as for `merge: go`, since the gatekeeper no longer verifies a question card (#4678).

## 0.37.100 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.99 - 2026-12-19

- No changes in this package; bumped in lockstep.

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

- engineering-loop: the agy verifier in a Claude cloud VM authenticates through the cloud proxy's network secrets: in an environment whose definition opts in (`"agy_proxy_auth": true`), `cloud_verifier.py` writes a placeholder agy login in agy's own shape, with no refresh token and a far expiry, and its credential-user-scope file, and the VM holds no Google token. `$AGY_OAUTH_JSON` is no longer read; a cloud VM with neither the opt-in nor a login file falls back to a host verifier as before (#4655).

## 0.37.92 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.91 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.90 - 2026-12-18

- No changes in this package; bumped in lockstep.

## 0.37.89 - 2026-12-18

- The skill's cross-family text follows #4632: `preferred` is a developer's loop.yml choice, `required` the repo's hard gate.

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

- `engineering-loop` teaches cross-family verification as opt-in `verifier.cross_family: preferred | required` (#4550); omitted, it asks for no other family, guidance or `Harnesses:` record.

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

- `references/approvals-and-merge.md`'s `bot.<login>` line names `verifier: required` (waivers kept, a satisfied verdict still needed) and `verifier: tag-pin` (no review only for a released tag byte for byte) beside the default `exempt` (#4505).

## 0.37.72 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.71 - 2026-12-15

- `loop.py brief` takes `--pass <n>`, which writes that pass and points `Previous report:` at pass n-1's report where the PR's reviews can't count it, and `--same-family`, which adds the `verifier: same family` line, so a lead running a later pass edits no brief by hand (#2407).
- The lead records a go for a level asking `approval` from its own question card, with `approve merge --question-id <id>` once `sys_read_answer` reads it `answered`, since that level takes only a card-verified go (#4454).
- `nightly.py red` still reports a red night when the last green commit is no longer an ancestor of the red one (main's history rewritten under it): it lists the merges since the newer of the two commits' merge base and the newest commit of the red's history dated on or before the last green, else the red's whole history, and names that fallback in the issue or comment, instead of exiting 2 and posting nothing (#4472).

## 0.37.70 - 2026-12-15

- `loop.py brief` reads the PR body's `Spec deviations:` line in bold or as a bullet, stops at an inline `none` (a list after it is the body's, never a deviation), and each refusal says the line belongs in the PR body and that an amendment the owner re-approved is `none`; `loop.py deviations <pr>` checks the live body as `brief` will. worker.md and lead.md say the line lives in the PR body, kept on a rewrite, measured against the spec as last approved (#3967).
- `cloud_verifier.py thread`'s checkout no longer refuses to start after stopping an earlier attempt in a VM whose PID 1 never reaps orphans (a claude-cloud VM's): the stopped attempt's zombie, which `kill -0` still finds, counts as stopped (#4204).
- engineering-loop's SKILL.md, Scopes, states the three scopes (#4240): hygiene on every branch, the loop's workflow per developer (`Engineering loop: off`) and per branch (`loop.ignore_branches`), and merge authority per base (`.gatekeeper.yml`'s `targets:` and `loop.spec_required`), under which a promoted spike or `project/*` branch is verified and landed with no up-front spec.
- lead.md names the `.proof.log` `claude-cloud-run` prints as the proof log to copy and pass to `loop.py brief --proof`, never the run's report (#4426).
- `loop.py brief` finds a narrowed gate record (#4441): under `checks.affected` the `- Gates:` line reads the record `affected-tests --record` keys against the PR's merge base, as `land` does, before a full gate's, so a head whose one record is the narrowed run no longer reads "no recorded pass".

## 0.37.69 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.68 - 2026-12-15

- `loop` pulls `gatekeeper-hooks`, so a loop install on Claude Code gets the push, hold, heavy-run and secret guards as PreToolUse hooks; Codex and Antigravity get none (#4238).

## 0.37.67 - 2026-12-15

- references/long-runs.md and `mutate.py` name the host gate's slot folder `${XDG_CACHE_HOME:-~/.cache}/gatekeeper/` and say how `host.heavy_wrapper` (`none`, or a command prefix) takes the slot's place (#4239).
- `cloud_verifier.py env-sync` now prints a unified diff between the live cloud environment's `init_script` and the base branch's script before `--apply` (and accepts `--diff`), refuses to suggest or apply an uncustomized incubating template script without `--force`, and honors `cloud.setup_script: null` / `none` as an explicit opt-out (#4309).

## 0.37.66 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.65 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.64 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.63 - 2026-12-14

### Added
- `engineering-loop`: add skill-agnostic `Test` practice stage (`practice.test`) and Lead/Worker/Verifier property-based testing role hooks (#4227).

## 0.37.62 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.61 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.60 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.59 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.58 - 2026-12-14

- Document in `engineering-loop` (`lead.md`, `references/approvals-and-merge.md`) that `land <pr>` defaults to landing only `<pr>` and that `check merge` exit 0 with `merge: gates` against `origin/<base>`'s `.gatekeeper.yml` is standing repo policy authorization to run `land <pr>` without an owner card (#4199).

## 0.37.57 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.56 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.55 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.54 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.53 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.52 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.51 - 2026-12-14

- engineering-loop: `nightly.py red` falls back to `commits/<sha>/pulls` (or direct push) on HTTP 404 when a commit subject ends in an issue number `(#<n>)` rather than a PR number (#1527, #4155).
- `engineering-loop`: forbid silent local OS persistence/entitlement bypasses under network-fake flags, require real storage seam + relaunch round-trips and packaged-artifact smoke checks in `worker.md`, and flag production `#if DEBUG` / test-flag / `inMemory` seam bypasses as major/P1 in `verifier.md` and `one-shot-verifier.md` (#4150).

## 0.37.50 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.49 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.48 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.47 - 2026-12-10

- No changes in this package; bumped in lockstep.

## 0.37.46 - 2026-12-10

- No changes in this package; bumped in lockstep.

## 0.37.45 - 2026-12-09

- Where work runs is matched by capability, not listed by host: engineering-loop's SKILL.md, lead.md, cloud-lead.md and references/{placement,cloud-worker,long-runs}.md say a repo's `land.needs` is matched against each host's generic `capabilities` from Omnigent's `GET /v1/hosts` (a host with `placement: manual` or the `orchestration` capability takes only a run that names it), else the `host:` block of `~/.agents/loop.local.yml`; `placement` is `same machine`, `auto` or `CI`, and `placement.hosts`, `~/.agents/host.md` as fleet config and the `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host` file are gone (`heavy_wrapper` and the admission knobs moved to `host:`). `~/.agents/host.md`'s `Protected:` lines still guard `job.py` (#4040).

## 0.37.44 - 2026-12-09

- The engineering loop's repo files moved (#4039): the policy and the check commands are `.gatekeeper.yml` (`checks:`), the operational settings `.agents/loop.yml` (`backend`, `agents.lead.autocompact`, `cloud.worker`/`gate`/`env`/`verifier`, `placement`), the runbook `.agents/loop.md` (its `## Verifier brief` section still goes into each brief), the coding standards `docs/coding-standards.md`, and the cloud setup script `.agents/scripts/cloud-setup.sh` (`cloud_verifier.py env-sync` reads `cloud.setup_script` from the base's `.agents/loop.yml`); `docs/agents/` is no longer read. `one_shot.py` counts `.gatekeeper.yml` as gate config and `nightly.py` reads its `land.queue`.

## 0.37.43 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.42 - 2026-12-09

- `cloud_verifier.py verify --harness agy` replaces `--harness gemini`, which argparse now refuses as an invalid choice: there is no Gemini CLI harness, the pass runs `agy -p` on the loop config's model for agy (its `fallback` entry on `agy`), and signs the brief `agy/<model>/<effort>`. Its helpers are `agy_route`, `ensure_agy` and `AGY_VAR`. placement.md's Verifier routes section is now Verifier harnesses (lead.md's rule `verifier-harnesses`), and cloud-worker.md's agy verifier in the worker's VM names `--harness agy` (#4038).

## 0.37.41 - 2026-12-09

- `cloud_verifier.py` reads `agents.verifier` through omnigent-agents' `loop_config.py` (the fallback entry on the pass's harness, `by_risk` by the PR's rating) and fails closed: a malformed config, or a VM pass with no model resolved, exits 2 before any CLI runs instead of falling back to the CLI's default. `seed` stores the setup's secret-free `loop_config.py export` in the environment, which the VM writes to `~/.agents/loop.yml`; `seed` and `env-sync` take the environment from `cloud.env` / `cloud.envs.<owner/repo>`, never from a pin (#4037).

## 0.37.40 - 2026-12-09

- engineering-loop: `_installed.py` resolves a sibling skill from the tree the script runs from (an APM install, a Claude Code plugin cache entry with the other plugins of its marketplace, or a git checkout of the pack, whose siblings share its commit), and Claude Code's cache under the home directory only when that tree holds none; the environment variable that let a checkout count (#2485) and the `GITHUB_WORKSPACE` case are gone, and a refusal names the skill to install with no checkout note. `one_shot.py` and one-shot-verifier.md describe the new rule (#4021)

## 0.37.39 - 2026-12-09

- engineering-loop: `cloud_verifier.py` moves an earlier pass's report and question it finds at the brief's path (one not posted yet keeps its number) to `<name>.earlier<n>.md` and its `.question` before the pass, instead of writing over them, and a reused thread checkout sets its earlier files aside instead of deleting them; a report committed on the branch stays where it is (#4018)
- `cloud-setup-lib.sh`'s comments say its direct release fetches (`fetch`, `uv_required`, the `pinned_fetches` hook) and mise preferring offline are for an environment made outside the pack: one the pack makes allows mise's hosts, so a plain `mise install` installs every pin there. This repo's cloud setup drops its `pinned_fetches` and the python-build-standalone release pinned beside the python pin, and leaves its pins to `mise install`; the library keeps them for setups that still define the hook (#4027).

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

- `cloud_verifier.py thread` writes each proof log the brief names into the Codex Cloud thread's checkout before the turn, so the verifier reads the worker's evidence. Before, the logs stayed in the lead's git-ignored `tmp/loop/` and the pass reported them missing (#3954).

## 0.37.28 - 2026-12-09

- engineering-loop: the lead files and specs an issue with `github-tracker`'s `scripts/issue.py` and checks a spec with `gatekeeper.py lint-issue <n>` before asking for approval, keeping the sections its size requires; issues.md names both as the format's check (#3931).

## 0.37.27 - 2026-12-09

- `cloud_verifier.py thread` checks out the PR in the Codex Cloud thread's VM with a detached clone that short execs wait on, up to 15 minutes. Before, one exec ran the clone and the VM killed it after about 10 s with exit 124 and no output, so the pass failed at setup; the empty folder it left made every retry on that thread skip the clone. A folder whose `HEAD` doesn't resolve is now cloned again (#3962).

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

- The worker, proof-run and verifier docs say a proof log's line 1 is the bare `git rev-parse HEAD` SHA and nothing else, and `loop.py brief --proof` calls a log stale only when line 1 is another commit; a labelled or misshapen line 1 is named as unstamped, with what it found and the head it expected (#3835).

## 0.37.20 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.19 - 2026-12-08

- Pins each sibling package at the same release's tag (`ref: <sibling>-vX.Y.Z-dev`) instead of a `^X.Y.Z` range, so a project that pins `loop` alone installs (#2767).

## 0.37.18 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.17 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.16 - 2026-12-08

- loop: `apm.yml` lists `antigravity` in `targets:`, so a project that targets only Antigravity gets its skills in `.agents/skills/` (#3764)
- lead.md runs `approvals.py claim` only when the project's gatekeeper lists it, so a project pinned to an older gatekeeper is not told to run a command it lacks (#3838).

## 0.37.15 - 2026-12-08

- A spec can reuse an acceptance check another issue owns through a symlink in its own `acceptance/<issue>/` folder, now documented in check-rules.md and covered by a test (#3836).

## 0.37.14 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.13 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.12 - 2026-12-08

- The engineering-loop docs no longer assume a commit hook ran lint and state the five-tier gate contract.

## 0.37.11 - 2026-12-08

- `cloud_verifier.py thread` sends a turn's `model` and `collaborationMode` only when a model is set, since Codex Cloud refuses a null and a mode without a model: with no verifier model configured, the thread's own default runs the pass instead of the pass failing (#3815).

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

- The loop line makes reading `CLAUDE.local.md` and `AGENTS.local.md` a step, so the `Engineering loop: off` opt-out works in Codex and agy too, not only in Claude Code (#3791).

## 0.37.3 - 2026-12-08

- `loop.py stamp` refuses a signature with a `?` part, naming `--signature` and the brief's `AGENT_SIGNATURE=` line, instead of stamping `Verifier: ?/?/?` the gate rejects (#3784)

## 0.37.2 - 2026-12-08

- loop: the package's maintainer notes are `loop/AGENTS.md`, not `loop/CLAUDE.md`, so APM's compile no longer imports them into a consumer's `CLAUDE.md`; a re-compile against this release drops the import (#3747)

## 0.37.1 - 2026-12-08

- `engineering-loop`'s SKILL.md quotes the line a project puts at the top of its `AGENTS.md` to turn the loop on, and names `CLAUDE.local.md` and `AGENTS.local.md` as the files for `Engineering loop: off`; this repo's `AGENTS.md` starts with that line, and `tests/test_loop_line.py` keeps the two equal (#3746).

## 0.37.0 - 2026-12-08

- engineering-loop: the Cloud worker reference (`references/cloud-worker.md`) no longer says a start with no `env` falls back to the account's `Default` environment: a `start` refuses a checkout that pins none, and `launch-dir` pins the environment named after the repository, never `Default` (#3751).

## 0.36.70 - 2026-12-08

- `engineering-loop`: detail moved from SKILL.md and lead.md into `references/` (adopting, check-rules, incubating, approvals-and-merge, cloud-worker, long-runs, verifier-routes), so a role loads it only when it needs it; each pointer says when to read its file, and lead.md keeps its Cloud lead section, since a cloud lead's brief inlines only lead.md. New tests check that every "<file>, <Section>" citation of the skill resolves, across the skills' scripts, `docs/agents` and the CI workflows, and cap the files' sizes. Stale statements now match the code (the cap adds no `risk:high`, `verifier.same_family` is a hard gate, a clean catch-up carries the verdict and the go, among others), and the skill declares `metadata.requires: "gh>=2.99.0 uv"`.
- `engineering-loop`: `worker.md` and `verifier.md` now carry every rule their role acts on, about half and two thirds of their former size, and `lead.md` is a quarter shorter; detail a script already enforces is cut in favour of the command. Load-bearing rules are marked `<!-- rule: id -->` where stated and `<!-- ref-rule: id -->` in each role's copy, and a test checks each reaches every role that acts on it, the cloud-inlined worker file included: a rule every venue of a role needs only by its marker in the files that role loads, so words a preamble happens to hold never stand in for a deleted copy.
- `engineering-loop`: a cloud lead's brief now inlines `SKILL.md` with `lead.md`, so it loads the shared rules a host lead loads, and the Cloud lead section moved to `cloud-lead.md`, which only a cloud lead's brief inlines. Inlined role files drop their rule markers. A cloud session's brief names where every engineering-loop file sits in the pack clone. The rule-registry test now fails when a rule's sentence is deleted under its marker.
- `engineering-loop`: `references/verifier-routes.md` joined `references/placement.md` (§ Verifier routes). `references/approvals-and-merge.md`, `long-runs.md` and `check-rules.md` now point to the `gatekeeper` skill's `verbs.md`, `policy.md` and its SKILL.md's Host config for what those state, instead of restating it. `references/adopting.md` adds that `docs/agents/loop.md` holds only what agents act on, since every agent reads it on every step.
- `engineering-loop`: venue-only lines left the role files a venue doesn't need: the claude-cloud foreground wait is stated in `cloud-lead.md` and the cloud preamble, not `lead.md`; a worker's cloud branch, REST and foreground-wait lines are in its cloud preamble, and its `LOOP_HEAVY_LOCK` line in its host-run note. The rule-registry test checks each rule per venue (host and cloud lead and worker), a preamble-stated one by its words, keeps each venue-only rule out of the other venue's role files and preamble (the cloud foreground wait out of a host lead's too), and pins every clause a retired prose test guarded, one word per clause, per copy where copies differ.
- `engineering-loop`: `loop.py stamp <report> --pass <n>` writes a host verifier's `Verifier: <signature>, pass <n>` line and its closing `Head:`, `VERDICT:` and `SATISFIED:` lines from its findings and the checkout, then checks the report as `verdict` reads it; verifier.md tells a host verifier to finish with it. Its lines open the run of closing lines that holds `Risk:`, so a `Scope:` or `Rerun:` written above `Risk:` still follows `Head:`, where `verdict` reads it, with an `After merge:` line and its list, an `Accepted on evidence:` line or a `Not run:` line in any case between them, as `verdict` reads those. It refuses, writing nothing, a pass below 1, a report it can't read, a directory outside a git checkout, and a host without the `omnigent-agents` driver and no `--signature`; a second stamp leaves the report as the first wrote it. `SKILL.md` lists `stamp` with `brief` and `release`.
- `engineering-loop`: lead.md names `check merge`'s levels `gates`, `go` and `approval` (it said `owner`, removed in #3181), and verifier.md says a detached run's end wakes no claude-cloud session, as cloud-lead.md and the cloud preamble do (#2611). `lead.md` no longer carries the cloud clause of its waiting point, which `cloud-lead.md` states.

## 0.36.69 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.68 - 2026-12-07

- engineering-loop: verifier.md has the verifier always write `Caught by:` on a delta-pass major and a `Mutant:` line of the path or name alone, and run `approvals.py report <report> --prior <previous report>` before it finishes (#3725)

## 0.36.67 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.66 - 2026-12-07

- engineering-loop: a cloud lead's verifier is started by the supervisor that follows it, which sends back the report text; the manager runs it only where no verifier host is configured (#3721).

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

Document the `Caught by: repro|test|acceptance|proof` delta-pass exemption and `test` source in `verifier.md` (#3627).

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

- `loop.py release` (parking an issue) also writes the `Released:` record by calling `claim --release`, so another session's `check build` is not refused by the parked issue's early claim; the other sessions' claims are left (#2591).

## 0.36.47 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.46 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.45 - 2026-12-03

- engineering-loop: SKILL.md says a removed policy key is refused only by `check setup` on the working tree, and dropped with an `ignored:` line wherever a step reads the base (#3428).

## 0.36.44 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.43 - 2026-12-03

- `cloud_verifier.py verify` and `thread` refuse a verifier brief with no `- Budget: N tool calls` line, which `loop.py brief` writes, so a pass never starts without its tool-call budget (#2989).

## 0.36.42 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.41 - 2026-12-03

- Document optional `Caught by: review|repro|mutation|acceptance|proof` field in `verifier.md` for exact detection-source metrics (#3521).

## 0.36.40 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.39 - 2026-12-03

- `one_shot.py` runs under `uv run` on a host without PyYAML (inline metadata), finds the gatekeeper skill at `AGENT_SKILLS_GATEKEEPER_DIR` when it is not installed beside it, and a missing gatekeeper names where it looked and how to provide it (#3019).

## 0.36.38 - 2026-12-03

- `cloud_verifier.py verify --no-post` prints the report and the pass's JSON line and posts no PR comment, for a proof run of the verifier itself, so a smoke run leaves no verdict-like comment (#3067).

## 0.36.37 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.36 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.35 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.34 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.33 - 2026-12-03

- `cloud_verifier.py` reads the setup script from the branch origin says is its default now (gatekeeper's `events.default_branch`), not the clone's recorded `origin/HEAD`, which `git fetch` never moves (#3197).

## 0.36.32 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.31 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.30 - 2026-12-02

- `scripts/cloud-setup-lib.sh` is the one sourced shell library a project's cloud setup script uses (`step`, `fetch`, `setup_mise`, `setup_requires`, `setup_pins`): mise comes from npm, each installed skill's `metadata.requires` tool is installed with mise when missing or too old and logged with its seconds, and uv is brought to its `uv.toml` `required-version` by a checksummed release download; `loop.py brief` lists a spec's `Host:` Before merge lines under their own heading, so a cloud verifier leaves them to the lead (#962, #2270).
- `cloud_verifier.py env-sync [--env ID] [--script PATH] [--apply]` compares the cloud environment's `init_script` with the base branch's setup script, prints `in sync` or `environment setup is stale` with the apply command (exit 1), and `--apply` posts it, keeping every other config key, and reads it back (#989).
- `coding-standards.md` § Tests names the speed rules: a fixture repo built once and copied, `git` stubbed where a test does not check it, no sleeps, and the per-test and per-file budgets in `timeouts` (#1400).
- engineering-loop's SKILL.md loop.md row points to the `## Loop settings` block's schema (the gatekeeper's policy.md) instead of listing the lines scripts read, and `loop.py brief` reads `Acceptance tests:` through the gatekeeper's loader, so it reads `acceptance.tests` of the block too (#2830).
- A pack bump may pin a pack's `-dev` tag, the dev line's new name for `-next` (#3334).
- `cloud_verifier.py` removes its `cloud-verifier-` scratch folder when a pass ends, and the setup library's `fetch` removes its download folder, so neither leaves a directory under `$TMPDIR` (#3418).

## 0.36.29 - 2026-12-02

- Roles as agent files: `loop/agents/{lead,worker,verifier}.md` in the Claude Code subagent format, each pointing at its role prose in the `engineering-loop` skill (#1067).

## 0.36.28 - 2026-12-02

- engineering-loop: `loop.py brief` refuses a PR whose body has no `Spec deviations:` line (`none`, or each deviation with a link to the owner's decision), takes the base from the PR's own base branch so a stacked PR gets its real base, and prints a `- Gates:` line saying whether the head's tree has a recorded gate pass, so the verifier reruns the gate only when it has none (#629, #630).

## 0.36.27 - 2026-12-02

- lead.md: on GitHub's merge queue `land <pr> --wait` returns once the PR is enqueued, like `land <pr>`; only the Mergify wait still waits on the queue (#1287).

## 0.36.26 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.25 - 2026-12-02

- issues.md, Assignee, and lead.md say the loop leaves an issue assigned to anyone but the account running it, whoever approved the spec, matching `check build` (#3282).

## 0.36.24 - 2026-12-02

- SKILL.md, Acceptance checks: says how the fallback runner runs a `*.py` check and which files it skips with a `SKIP` line (#3216).

## 0.36.23 - 2026-12-02

- `engineering-loop`'s lead checks existing mechanisms before a spec or an owner trade-off question claims an option needs new infrastructure, and cites what it reuses or the search that found nothing (#3341).

## 0.36.22 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.21 - 2026-12-01

- The `Worker model:`, `Verifier model:` and `Lead model:` loop.md lines and SKILL.md's small/mid/top/frontier tier guidance are gone: models and effort come from `agents.yml` (omnigent-agents' Model and effort). `cloud_verifier.py` no longer defaults a Codex pass to a model and effort: with no `--model` or `--effort` it takes the `verifier` entry of `agents.yml` (`by_risk` by the PR's rating), else the host's Codex config decides (#2979).

## 0.36.20 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.19 - 2026-12-01

- engineering-loop: `cloud_verifier.py`'s repeat-Codex-pass guard (`verify` and `thread`) counts only a real verifier pass, by gatekeeper's `verifier_pass.py`: a review that only quotes or discusses an earlier verdict, or one from an account without write access, no longer refuses a first pass, and the report this script posts is still found (#3003)

## 0.36.18 - 2026-12-01

- lead.md: a hold is the `loop:hold` label, never a message, set by `gatekeeper.py hold` and enforced by engineering-hooks' `hold_guard` on push and PR creation (#2998)

## 0.36.17 - 2026-12-01

- Record the design rule that choices which change often (models, effort, routes, hosts, budgets) live in YAML config, not in skills, in AGENTS.md and engineering-loop's Rules (#2993)

## 0.36.16 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.15 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.14 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.13 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.12 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.11 - 2026-12-01

- engineering-loop's lead.md documents the `Waits: card question_<id>` form (#3225): a lead whose next step is the owner's answer on an open question card names that card, and the supervisor records its deadline until the card closes.

## 0.36.10 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.9 - 2026-12-01

- engineering-loop's SKILL.md states the gatekeeper's new rule for `loop.required: false` (#3218): `check merge` exits 4 on a PR outside the loop, which the project's `loop:approvals` status maps to success, a bare `approved:spec` label is no loop trail, and a risk rule holds an outside PR until a person's `approved:merge` after the head's last push.

## 0.36.8 - 2026-12-01

- engineering-loop's SKILL.md, lead.md and issues.md describe approvals as the label or the go a person writes (#3181): no `loop.owner`, `loop.delegate` or approver setting, `approved:merge` into a feature branch counts when a person added it, a bot never approves, and there is no `--by delegate` or `delegate <pr>`. A consumer deletes `owner:`/`delegate:` from its policy file in the same PR that bumps its pins.
- loop: a lead no longer sets `inherit.work_items` or `omni.role` on its session; the Factory Dashboard finds it from the issue's `Session` field and the PR's `Owner:` comment, which every lead writes, cloud VMs included (#3235).

## 0.36.7 - 2026-12-01

- lead: under Omnigent, a lead records the issue it takes, and later its PR, in its own session's `inherit.work_items` label with `omni.role=lead`. Omnigent copies `inherit.*` labels to the sessions it starts, so its workers and verifiers show on the issue in the Factory Dashboard. A cloud lead starts its worker with `labels={"omni.role": "worker"}` (#3226).

## 0.36.6 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.5 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.4 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.3 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.2 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.1 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.0 - 2026-11-30

- engineering-loop: the lead's guide documents `land.needs` in place of `land.where` and placement by `gatekeeper.py match-hosts`, so a repo declares what a step needs and the launcher picks the host (#3133).

## 0.1.32 - 2026-11-30

- engineering-loop: document environment-driven verifier routes (`verifier_routes`, `verifier_routes_off` in `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host`), automatic unavailability tracking on usage-limit and login refusals, and `verifier.same_family: when_unavailable`, removing the dated same-family override (#3132).

## 0.1.31 - 2026-11-29

- `scripts/job.py` starts, inspects, and stops an agent's long-lived jobs in their own session and process group, holding any `--lock` in a detached guardian until the group and any `setsid`-detached descendants are gone, surviving broken stdio pipes, and refusing `~/.agents/host.md` `Protected:` targets, unrecorded PIDs, and the caller's own group; `verifier.md` moves its detached-run recipe onto it and checks that long-lived processes use it (#3106).
- `SKILL.md` (`## Rules for every role`) makes starting and stopping every long-lived process through `scripts/job.py` every role's rule, with `verifier.md` deferring to it for both the detached-run recipe and the verifier checklist (#3106).
- `scripts/job.py` now forwards to `gatekeeper`'s `scripts/job.py` so `gatekeeper` (layer 2) and `mutate.py` share one implementation of process-group exit waiting without violating package layers (#3128).

## 0.1.30 - 2026-11-28

- `loop.py brief` starts no pass past the cap's one scoped pass without the lead's `Cap: #<issue>` line, and `verifier.md` carries the edge-input checklist line and the sibling rule (#3033).

## 0.1.29 - 2026-11-28

- `loop.py brief` lists the previous pass's `Mutants:` to kill and a repeat count per finding, and prints the design-note requirement for a finding reported twice; a delta pass mutates only those mutants (#3032).

## 0.1.28 - 2026-11-28

- `cloud_verifier.py verify --harness gemini` passes the brief to `agy -p` as its prompt argument, since `agy` ignores stdin and answered that no brief was included (#3052).

## 0.1.27 - 2026-11-28

- A verifier report's major now states what it breaks (an Acceptance line, a repro in documented use, or a standing bar with a concrete path) and, from pass 2, where it came from; `SATISFIED:` follows the counts, and the one-shot verifier's P1 uses the same definition (#3031).

## 0.1.26 - 2026-11-28

- The skill says a report that names an automation change carries its diff: the PR's files page, or an inline unified diff logged with the chief of staff's decision log (#3028).

## 0.1.25 - 2026-11-28

- `engineering-loop`'s R5 says only a failed test the change did not select again is a flake candidate, as `rerun-tests` does (#2966).

## 0.1.24 - 2026-11-28

- One-shot verifier support: `scripts/one_shot.py` builds the review bundle (spec, the gatekeeper's gate record and the raw output of the gate run on the head, rules, nearby code, diff, named cuts) from one git range with rename and copy sources checked, picks gates-only or a review from the policy's build inputs, refuses a second pass on one head, and maps the Codex review's JSON to a report the gatekeeper reads (an unrun check becomes a `.question` with its command and mutation commands), with a 30-call, 2-credit guard (#2996).

## 0.1.23 - 2026-11-28

- `lead.md` hands a size M or larger change to "a worker" and names no model; the tier is `loop.md`'s `Worker model:` line (#1222).

## 0.1.22 - 2026-11-28

- The loop's docs no longer describe a project's own merge queue, `carry_over_main` or `ci: false`; the verifier brief's `- Rerun:` line for a repo with no CI is gone with them. (#654)

## 0.1.21 - 2026-11-28

- `coding-standards.md`: a script's module docstring says what the script is and points to its docs; a rule goes in the docs and in a test, never only in `--help`. A test caps package scripts' docstrings at 4 KB (#2834).

## 0.1.20 - 2026-11-28

- verifier.md states when `SATISFIED:` is `yes` (no blocker or major open, every acceptance line run; open minors alone never make it `no`; a run never made goes on a `Not run:` line), and SKILL.md § The cap names the `Cap:` line for the minors-only case; the landing lines in SKILL.md and lead.md point to § The cap for what the line covers (#2925).

## 0.1.19 - 2026-11-27

- engineering-loop: lead.md has its Cloud lead section back, which #1878 cut by accident: how a `claude-cloud` lead starts a worker, hands the verifier to its manager, waits, keeps its notes in a `## Lead state` PR comment and lands from the VM (#2817, #1601).

## 0.1.18 - 2026-11-27

- A verifier brief lists the changed files and the diff stat, carries a tool-call budget and leaves the PR body's spend lines out; `cloud_verifier.py` runs a Codex pass on Terra at medium effort when none is named and refuses a second Codex pass on a head that already has one (#2870).

## 0.1.17 - 2026-11-27

- `lead.md`'s merge-queue rerun line no longer names #1400 and #1794 as pending, and says a project's queue rerun is narrow only where its own CI calls `rerun-tests` (#2832).

## 0.1.16 - 2026-11-27

- `lead.md`'s Verifier route points to the setup's `verifier:` setting instead of naming Codex as the default and a fixed Gemini model; the fallback rules read in the configured order (#2840).

## 0.1.15 - 2026-11-27

- cloud_verifier: child usage posts to `POST /v1/sessions/{id}/child-usage` on the server `OMNIGENT_SERVER_URL` names (replacing `OMNIGENT_CHILD_USAGE_URL`), with `key`, `harness` and the optional model, token and cost fields, and an `X-Omnigent-Orchestration-Source` header naming the parent; the key is stable per child run, so a retry replaces its entry (#2805).

## 0.1.14 - 2026-11-26

- cloud_verifier: the usage a verifier's `codex` or `agy` prints is posted under its parent session when `OMNIGENT_CHILD_USAGE_URL` is set (#2775).

## 0.1.13 - 2026-11-26

- `cloud_verifier.py verify --harness gemini` now runs the Antigravity CLI (`agy -p`, installed in the VM when missing) instead of the Gemini CLI, on `AGY_OAUTH_JSON` (the base64 of a tar of its two login files, unpacked with mode 0600 and any other tar member refused) in place of `GEMINI_OAUTH_JSON`; with no login it still prints one line and exits 5 (#2756).

## 0.1.12 - 2026-11-26

- `cloud_verifier.py verify --harness gemini` runs the Gemini verifier in the worker's cloud VM on the owner's login (`GEMINI_OAUTH_JSON`), and with no login prints one line and exits 5 so the lead starts a host verifier (#2694).

## 0.1.11 - 2026-11-26

- engineering-loop: SKILL.md says every `land` sweeps the `loop-gate/` record branches, merged by Mergify or a queue too, so a consumer needs no cleanup workflow (#1869).
engineering-loop: a change that can't reach the product runs no product suite (#2175, R2 of #2143). An instructions change's verifier pass runs the `select` checks its layer reaches, and the product's affected tests only for a build input or an unclassified file; PR CI's scope is unchanged here (R1's line stands).
engineering-loop: Adopting the loop gains "Moving a repo onto the rule set" (#2231, part of #2143): the three steps, the `gatekeeper.md` keys a repo states and the table of local copies to delete by kind, so a repo's migration story is a release tag, a config block and one row per deleted file.
engineering-loop: `nightly.py moved tag --nightly <file>` names a consumer's nightly workflow (default `engineering-ci.yml`), and a verb-level test pins that `moved tag` asks for the tagged commit's runs (#2323).
engineering-loop: `affected-tests` always runs `tests/test_one_package_per_skill_name.py`, a sweep of every skill folder that names no script, so a batch can no longer land a file it rejects (#2372).
- engineering-loop: the pre-queue run is the queue's own selection: the worker's proof and the verifier's run are loop.md's `Affected tests:` command, not the changed test files, so a root rule test the PR did not change fails before the PR is queued (SKILL.md, Narrowed mode; lead.md, verifier.md) (#2455).
engineering-loop: one placement rule, "Where work runs" (#2469, part of #2459). All loop work runs in the cloud, lead, worker and verifier alike; a host only when the step needs that machine. The heavy/light split and its "heavy run" definition are gone, "Where heavy steps run" is renamed, and every pointer to it (role files, the heavy-run hook's refusals, omnigent-agents, a lead's brief) names the new section. The launch fallback order is unchanged. A cloud lead's role file names the Omnigent session tools (`sys_session_create` with a `model`, `sys_session_get_history`, `sys_session_close`) for starting its children.
- engineering-loop: its forwarders resolve the installed copy of the pack's skills, never a developer checkout: a checkout (a git tree holding the marketplace file) is searched only where `AGENT_SKILLS_CHECKOUT` is set, as the pack's own tests set it (#2485).
- loop: the pack's own CI finds its scripts in the checkout it runs in: a checkout counts when it is the `GITHUB_WORKSPACE` of the job running there, so main's push run, the nightly and the tag check run `nightly.py moved` again (#2560).
gatekeeper: the deny list (`LOOP_DENY_LIST`) lets an Omnigent session link (`<scheme>://<host>[:port]/c/<32 hex id>`) through, so a listed host name inside one no longer refuses a post, and still refuses the same name anywhere else; `gatekeeper.py`, engineering-loop's `nightly.py` and `omnigent_agent.py` now share the one check in `scripts/denylist.py`, and engineering-loop's public-repo rule says session links may be posted (#2571).
- engineering-loop: lead.md's Verifier route says a lead in a cloud VM cannot start a Gemini verifier and asks its coordinator to (#2572).
- engineering-loop: a fix round or verifier brief sent to a kept cloud worker names `send --pr --wait`, since `send` alone now returns once delivered (#2578).
engineering-loop: SKILL.md says a green cloud gate run is recorded by `approvals.py local-ci --record`, the one writer, with a plain git push and no host credential, and that a project's gate script writes no record of its own (#2579).
- engineering-loop: a claude-cloud session is not woken by a finished background task, so the rule (verifier.md, worker.md, lead.md, orchestrating-agents) and the cloud brief tell it to wait in the foreground, each call under 10 minutes, and never end a turn on a background task (#2593).
- loop: lead.md names the pack's push hook that refuses a clean merge of the base into a PR and its `LOOP_MERGE_MAIN=<why>` bypass (#2602).
- engineering-loop: `affected-tests` runs no test for a change that selects the whole suite (a declared `select.whole_suite` file; `select.checks` still run) when the project's CI is the merge proof (`loop.ci` not false): it records `whole suite selected; CI runs it` as the head's tests pass, and `--local` runs the suite here (#2621).
- engineering-loop: `nightly.py moved` takes `--sha` and `--workflow`, so a `workflow_run` job asks about the CI run's commit and workflow instead of its own (#2678).
- engineering-loop: a PR head always lints its changed files, with no tests and no build, and a gate record skips that only when it shows lint ran on that tree (R1); the role files stop relying on the commit hook for a cloud session (#2687).

## 0.1.10 - 2026-11-24

- R5 and loop.md's settings name the `Test report:` line: a rerun whose report shows zero tests, where the red run had some, did not run (#2277).

## 0.1.9 - 2026-11-24

- loop: SKILL.md and worker.md say an affected-test selector that can't tell exactly which tests a change touches runs the narrowest set it can still name, never nothing: a coarser selection for a selector that can't run, the tests under a test-setup file's directory, the tests that read a file by path, a file's package or directory tests when no test names it, and the whole suite for a build input; zero only for a change of non-product paths, saying `0 selected: <layer>` (#2217).
- loop: in a repo with no CI, `loop.py brief` tells the verifier to start a fresh session that reruns the head's selection with `local-ci --record --rerun` and to name its record on a `Rerun:` line, where gatekeeper.md's `levels` asks a rerun; engineering-loop's rule section points at the option (#2240).

## 0.1.8 - 2026-11-24

- loop: `scripts/nightly.py moved push|schedule|tag` is the R7 check a project's CI calls to skip a tree a merge queue's batch run tested, or a head the last green nightly ran; `push` reads the batches of the policy's `land.queue` (`mergify` or `github`, whose batch runs are `merge_group` events), so a consumer no longer copies the script and `tag` skips the tag check's suites when a green nightly ran the tagged commit (#2261, #2264).
- engineering-loop: R5 names no runner in its rerun-did-not-run case ("a task the head lacks") (#2301).

## 0.1.7 - 2026-11-24

- engineering-loop: lead.md's `claude` verifier route no longer asks for a `--model` other than the author's (#2297).

## 0.1.6 - 2026-11-24

- engineering-loop: R6 names the pack's `approvals.py queue-select [<base>]` as what a queue's batch check runs: the commands it prints for the batch at HEAD, one per line, each to pass (#2279).

## 0.1.5 - 2026-11-24

- loop: R6 states what the merge queue runs: the `select.unkeyed` checks and the cross-change tests, plus the affected tests of a PR with no record of the `Affected tests:` command for its tree (the floor), a refusal when a merge would have neither (the batch check, and the local queue's `land` on a head with no pass record), the fallback to the entry's affected tests without a per-test map, and batching from gatekeeper.md's `land` block (#2178). worker.md names the worker's final-head `affected-tests --record` as its one recorded test run, which the floor reads (#2178).

## 0.1.4 - 2026-11-24

- loop: lead.md says `land <pr> --wait` on a GitHub-queue or Mergify base waits until the queue merges the PR or takes it out, so a lead no longer polls the PR itself (#2101).
- engineering-loop: a test set never runs again on a tree it passed on (#2140, R1). The push hook's affected-test run is the worker's one run; the worker makes the one acceptance run through `local-ci --record` and the verifier reads that record by tree; a ready PR's CI reads the pass record of the head's tree (`tools/pr_head_record.py`), skips its checks when one exists, says which, and still reports success.
- loop: lead.md says a lead holds a PR it must not land with `loop:hold` and a PR comment naming who holds it and why, and removes the label before landing; `loop:dequeued` is no hold (#2162).
- loop: lead.md step 1 says a lead asks the owner its own questions on its own question card (`sys_ask_user_question`), acts only on an `answered` read, and ends `USER NEEDED` with the card open; a question that spans projects goes to the session that started it with no card; while the card is open the lead keeps working on its recommended answer, holding back only what is hard to undo or reaches outside the project (#2170).
- loop: once the owner approves a spec, plan or merge on the lead's own card (`answered`), the lead records it with `approvals.py approve … --by owner` instead of asking the owner to add the label by hand (#2170).
- engineering-loop: SKILL.md states the rule "a check runs only if it can fail because of the change" once: its two conditions (the inputs match a run that passed, and the check is deterministic), its exceptions and R1–R7. worker.md, verifier.md, lead.md and the Flaky tests bullet point at that section instead of restating the rule (#2174).
- engineering-loop: a fix round runs only what its own diff reaches (R4). The worker selects tests against the last head its run passed on, not the PR's base. The lead calls a proof stale when the round changed its inputs, not when its log names another commit. A verifier's later pass reruns only the acceptance checks and repros the round's diff reaches, plus every repro still `NOT FIXED` (#2176).
- loop: SKILL.md's R5 now reruns a red by cause: a fix since the red reruns the failed tests plus what it reaches, no change reruns the red run's own selection once (a pass there is a flake, red again leaves the queue), never the failed tests alone on an unchanged tree, with `approvals.py rerun-tests` as the verb; the flaky fallback follows it, and the queue and `land` lines name the whole rerun as a gap until #1400 and #1794 land (#2177).
- loop: lead.md's Accept step reads the queue's run for a merge whose tree the queue tested, instead of waiting on a push run that tests nothing; SKILL.md's Nightly runs only when the default branch moved since its last green and otherwise skips with that run's link (R7, #2179).

## 0.1.3 - 2026-11-23

- A known-red test is skipped with its issue linked, never listed as an expected failure: the loop skill (Known-red tests, Nightly) and its verifier say so.
- engineering-loop: the merge model. The worker runs only the tests the PR affects, never the whole suite or a gate of record, and writes the e2e tests the verifier proves the change with; the verifier's review is unchanged and its test run is those e2e tests, with no full suite. Without a merge queue a PR merges on the verifier's satisfied record with no gate step; with one, the PR head gets no CI check and the queue's batch check, the one run on the merged tree, runs only the tests the batch affects. The nightly runs the full suite, and a red nightly becomes an issue, a bisect and a fix or revert PR. A selector that can't tell which tests a change touches runs nothing and says so. SKILL.md gains a Merge model section (#1872).
- engineering-loop: in a Claude cloud VM, the pack's scripts come from a clone of its latest release tag, resolved in the VM at run time, or the tag the brief pins with a `Pack:` line, never the checkout's vendored copy (#1987).

## 0.1.2 - 2026-11-22

- engineering-loop: verifier.md and worker.md wait on a long run with one wake, one harness-tracked background `wait-for --budget <the run's expected length>`, never a short `wait-for`, `until grep` or `sleep` loop, since each return re-reads the whole context (#1790).
- engineering-loop: verifier.md runs the suite, or more than a few test files, only through the project's test task, never a bare `pytest`, and a selection of over half the suite as the whole suite (#1798).
- engineering-loop: lead.md says the lead runs no test suite: the worker's gate and the verifier's runs are the runs of record (#1806).
- engineering-loop: the verifier reads the gatekeeper's record of a command on the head's tree (`gate-record`) instead of running the same tests again, and runs only what has no record. A worker's log or report never stands in for it; mutation and repro probes stay the verifier's own runs (#1822).

## 0.1.1 - 2026-11-22

- loop: `brief` prints the findings the previous verifier pass posted, read from the PR, so a cloud verifier needs no host report file (#1591).
- engineering-loop: lead.md says a lead's own long run (a build, a test, a gate, a land) ends in something that wakes it, a harness-tracked background task, a detached run with `LOOP_NOTIFY` or a `wait-for` in the same turn, never a turn ended on a bare pid, a log or a cloud subagent; a step handed back to the manager goes on a `Handback: #<n> <what>` line (#1753).
- engineering-loop: the public-repo rule bans host names and paths on GitHub but no longer session links or ids, which may stay in commits, PR bodies and comments (#1764).
- engineering-loop: update a PR branch by merging its base in (`git merge origin/<base>`, plain push), never by rebasing or force-pushing it, and never with a replacement PR (#1768).

## 0.1.0 - 2026-11-22

- loop: the first release, split out of `engineering`. It holds the `engineering-loop` skill, under its old name, with its lead, worker and verifier roles, and `scripts/loop.py`, which takes over `brief` (a verifier pass's brief) and `release` (removes the assignee the loop added) from the gatekeeper. It depends on `gatekeeper` and `github`; it gains `engineering` when `engineering` drops its dependency on `loop` (#615).
- engineering-loop: SKILL.md § Settings points at the `gatekeeper` skill's policy.md for each key, since the gatekeeper ships its own policy reference; § Approvals and proof stays. `cloud_verifier.py` and `nightly.py` stay with the loop and read the gatekeeper's `folding.py` and `events.py` through the host's install layout (#615).
- engineering-loop: the script paths engineering 0.25.0 shipped in this skill keep working for this release line: `scripts/approvals.py` and `scripts/gatekeeper.py` run the `gatekeeper` skill's gatekeeper.py (`approvals.py brief` and `release` run `scripts/loop.py`), `scripts/acceptance.py` and `scripts/events.py` the `gatekeeper` skill's, `scripts/board.py`, `scripts/labels.py` and `scripts/rulesets.py` the `github-tracker` skill's, and `scripts/browse.py` the `browsing` skill's, with the same arguments, stdin and exit code, after one deprecation line on stderr naming the new path. They go away with the release that drops `engineering`'s dependencies on the packages split out of it (#615).
- engineering-loop: `approvals.py brief` embeds the PR's title and body verbatim, each in a code fence longer than any backtick run inside it, and lists its labels, so a verifier with no GitHub access (a cloud VM) can check a criterion about the PR text without a `Not run:` line. The linked and closing issues were already in its `Spec:` line (#1697).
- engineering-loop: the repo's committed `.claude/settings.json` sets `attribution.sessionUrl` to `false`, so a cloud session stops being told to add the claude.ai session link to its commits and PR bodies. The footer the cloud GitHub proxy appends has no setting; the gatekeeper's footer regex still strips it (#1708).
- engineering-loop: the gate of record runs once, on the head the verifier is satisfied with, and again on any later head; review heads get only the narrow checks (tests and lint for what changed). A gate failure now shows after the verifier, so its fix needs a short re-verify of the delta, and a fix round runs the narrow checks only, with no gate on a review head (#1715).
