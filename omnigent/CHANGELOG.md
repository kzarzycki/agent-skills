# Changelog

## Unreleased

New entries are files in [changelog.d/](changelog.d/), one per issue, until a release moves
them here.

## 0.37.254 - 2027-01-02

- Allowed Codex (`gpt-6.3-astra`) as cross-family verifier in `.agents/loop.yml` with `gpt-6.2-sol` as the default fallback (#5858).
- Excluded frontier `astra` from tier `newer_generation()` checks in `omnigent_agent.py` (#5866).
- Walked session lineage in `ask_store_adapter.card_status()` and added `OMNIGENT_QUESTION_SESSION_ID` override support (#5870).

## 0.37.253 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.252 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.251 - 2027-01-02

- No changes in this package; bumped in lockstep.

## 0.37.250 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.249 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.248 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.247 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.246 - 2027-01-01

- Added `hygiene` settings forwarding in `loop_config.py` for `.gatekeeper.yml` policy reads (#5777, #5778).

## 0.37.245 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.244 - 2027-01-01

- No changes in this package; bumped in lockstep.

## 0.37.243 - 2027-01-01

- omnigent-agents: `loop_config.py check` knows `.gatekeeper.yml`'s `pr_lint` section (#5775).

## 0.37.242 - 2026-12-31

- The queue-failure record's read of a job log no longer fails on a log holding terminal escape sequences under `gh` 2.108 and later: it passes `--allow-escape-sequences`, and drops it for an older `gh` that does not know it (#5768).

## 0.37.241 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.240 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.239 - 2026-12-31

- No changes in this package; bumped in lockstep.

## 0.37.238 - 2026-12-31

- A lead's `AGENT_SIGNATURE` line says `· Session: /c/<session id>` where the server's host is private and GitHub does not say the workspace's repository is private (#5741).

## 0.37.237 - 2026-12-30

- A cloud session reports its `gh_quota.py counts` tally only in its final session message or local report file, never in a GitHub PR comment, review body or issue comment, since the tally names the VM, command lines and sessions (#5733).

## 0.37.236 - 2026-12-30

- `loop_config.py check` accepts the one `spec` grammar `.gatekeeper.yml` takes, and refuses `spec.auto` with `spec.default` (#5711).

## 0.37.235 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.234 - 2026-12-30

- No changes in this package; bumped in lockstep.

## 0.37.233 - 2026-12-30

- The nightly's `harnesses:` property test makes each example's folder and config cache afresh and cheaply, so its cost
  no longer grows with the number of examples or with the run's temp root (#5697).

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

- No changes in this package; bumped in lockstep.

## 0.37.225 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.224 - 2026-12-28

- omnigent-agents: archiving finished worker and verifier sessions on report collection is the documented default, with its exceptions (#5629).

## 0.37.223 - 2026-12-28

- `omnigent_agent.py start`: a cloud child on a harness other than `claude-cloud` (such as `agy-cloud`) no longer
  inherits its starter's permission mode, so a `bypassPermissions` session can start it (#5628). A
  `--permission-mode` flag for it is now refused.

## 0.37.222 - 2026-12-28

- No changes in this package; bumped in lockstep.

## 0.37.221 - 2026-12-28

- **`omnigent_agent.py start` no longer adopts a session after a refused create** (#5621): an HTTP 503 capacity refusal
  (`max_running_sessions`, `max_load`), a 4xx or a 500 fails the start at once. Only a create lost in transit (timeout,
  connection error, 502, 504) still looks for the session and briefs it.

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

- No changes in this package; bumped in lockstep.

## 0.37.213 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.212 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.211 - 2026-12-27

- Support `role:<name>` routing targets in `omnigent_agent.py` (`relay`, `send`, `status`, `report`, `broadcast`, `resolve-role`) resolving via Omnigent native role aliases with fallback to file-based role directories (`roles.json` / `roles.yml`), plus `Omnigent.rebind_role` ([#5500](https://github.com/kzarzycki/agent-skills/issues/5500)).

## 0.37.210 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.209 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.208 - 2026-12-27

- No changes in this package; bumped in lockstep.

## 0.37.207 - 2026-12-27

- `omnigent_agent.py`: allow `start --role verifier` to launch a fresh Codex pass on an unchanged PR head when every earlier Codex session on that head is archived, every recorded Codex verdict on that head has a valid timestamp with the latest ending `SATISFIED: no` (never `SATISFIED: yes`, including `same-family`), and a newly created (`created_at`) trusted non-verifier PR evidence comment (`## Evidence`, `Manual:`, `Evidence:`, or `Proof:`) was posted strictly after every verdict timestamp and strictly after every earlier completed session's valid `created_at`, failing closed on missing/invalid session timestamps or incomplete/unreadable PR metadata (#5470).

## 0.37.206 - 2026-12-27

- No changes in this package; bumped in lockstep.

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

- omnigent-agents: cloud sessions state one PR per session in the preamble (`CLOUD_ONE_PR`); `start`/`run`/`send`/`wait` refuse a second `--pr`, `send --pr` refuses a different PR for a cloud session already labelled with one, a local `--pr` start from a working-tree checkout sends the PR's head branch as `cloud_ref`, and `wait`/`watch` refuse a `DONE:` or `READY` line whose SHA isn't the PR's open head, naming the branch holding it (#947).
- Pin explicit `Report path: <report>` directive in non-cloud verifier briefs so verifiers write to the exact path passed to `omnigent_agent.py start` instead of falling back to `<workspace>/tmp/loop/` (#4783).
- Stub `pack_behind` in `omnigent/tests/conftest.py` so omnigent tests never fail on a rebased branch whose upstream still holds a pre-rebase commit modifying `omnigent_agent.py` (#4825).
- `omnigent`: ignore `PermissionError` in `test_omnigent_agent_stall.py`'s `fast` fixture teardown so macOS uncollected zombie process groups do not fail the teardown (#5122).
- omnigent-agents: explicitly forbid `sys_ask_user_question` in worker and verifier `PREAMBLE` and `PR_PREAMBLE`, routing questions to the starting session via `<report>.question` or the report (#5167).
- omnigent-agents: admit cloud starts joining an already-running shared runner (`shared_runner_running` or `shared_worker: true` in `GET /v1/hosts`) on `SHARED_CLOUD_MIN_AVAILABLE_MB` (100 MB, override `OMNIGENT_SHARED_CLOUD_MIN_AVAILABLE_MB`) instead of 250 MB, and honor per-host `OMNIGENT_CLOUD_MIN_AVAILABLE_MB_<HOST>` and host-record `cloud_min_mb` while keeping 250 MB when a new runner must start (#5423).

## 0.37.199 - 2026-12-26

- omnigent-agents: `start` and `run` with `--author` and no `--role` take the `verifier` role and print the role file, so the report carries the lines the gate reads (#948).
- omnigent-agents: `status` and `watch` print the time of a session's latest item before its last message, so an old message beside a running turn does not read as its state (#953).
- omnigent-agents: a cloud session without `--pr` is told to push its branch and hand its issue or PR text to its parent when GitHub's API stops answering, instead of stopping (#957).
- omnigent-telemetry: SKILL.md says the 180 s usage timeout applies to each of six attempts, about 20 min in all (#1082).
- `start` refuses a name shared by agent copies whose downloaded specs differ in `permission_mode`, naming each copy's id, version and mode, instead of silently taking one (#2982). On a server with no download route, it starts the newest and says the modes were not compared.
- `ask_store_adapter.py selected` now selects Omnigent when `backend` is unset in `loop.yml` and Omnigent is active (inside an Omnigent session, `OMNIGENT_SERVER` set, or `~/.omnigent/config.yaml` present), while an explicit non-Omnigent `backend:` still opts out (#5420).

## 0.37.197 - 2026-12-26

- No changes in this package; bumped in lockstep.

## 0.37.196 - 2026-12-26

- `loop_config.py check` accepts `.gatekeeper.yml`'s top-level `min_pack` and refuses a value that is no release (#5246).

## 0.37.195 - 2026-12-26

- A cloud session's brief has its VM clone the pack release the starting driver was installed from, not the newest tag, so the scripts match the role text it carries; a `Pack:` line also takes a `-dev` tag (#5283).
- A cloud session's preamble and nudge tell it to add `--stall 0` when waiting on a `cloud_verifier.py verify` run (#5301).

## 0.37.194 - 2026-12-25

- `omnigent-agents`: a cloud start or wait that fails on a vendor's spent daily quota cools that cloud pool down, so
  later pool starts fail over to another vendor; with every pool cooling down the start fails listing each expiry.
  `omnigent_agent.py pool-cooldown show|clear [pool]` lists and lifts the cooldowns (#5379).

## 0.37.193 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.192 - 2026-12-25

- `loop_config.py`'s `GATEKEEPER_SCHEMA` accepts `incubating.stale_days` (integer) to match `gatekeeper.py`'s `SCHEMA` (#1331).
- omnigent-agents: `wait-for --log --pid` ends only on a `loop-exit <pid> <n>` line matching that run's pid while the process is alive, so a command whose output contains a bare `exit 0` line no longer ends the wait early; once the pid is gone, a final bare `exit <n>` line still counts for logs written by the old recipe (#1607).
- `loop_config.py` and `omnigent_agent.py` add vendor-generic `cloud.pools.<name>` multi-cloud load balancing across lead, worker, and verifier starts, selecting the least-loaded eligible pool under its `soft_cap` while respecting `priority`, `weight`, `roles`, `enabled`, `harnesses:`, and `verifier.cross_family` (`preferred` / `required`), with explicit `--harness` overrides and automatic spillover for positional cloud agents (#5357).

## 0.37.191 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.190 - 2026-12-25

- `loop_config.py` reports a config file that isn't UTF-8 as a config error naming it, not a traceback (#5010).

## 0.37.189 - 2026-12-25

- `omnigent_agent.py start` and `run` refuse a verifier for a PR without `--pr`, so its session always records the PR as `omni.pr`; `send --pr` adds the PR to a worker or verifier started before it existed, a start keeps the PRs a session already lists, and the readers of `omni.pr` (`replaced`, the activity telemetry's `--pr`) take several PRs. A cloud session's brief says to link the PR it opens with `sys_session_link_pr` (#5343).

## 0.37.188 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.187 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.186 - 2026-12-25

- `ask_store_adapter.py card <id>` reads a question card's status and `session` says whether an Omnigent session runs the process, which the gatekeeper's `approve` asks for (#5304).
- `loop_config.py check` accepts `land.head_proof.test_paths` and `land.head_proof.exempt_paths`, lists of globs (#5306).

## 0.37.185 - 2026-12-25

- No changes in this package; bumped in lockstep.

## 0.37.184 - 2026-12-25

- **Omnigent ask store.** `ask_store_adapter.py` makes `ask.py` hold asks as question cards where `backend: omnigent`; `watch` flags a turn that ends `USER NEEDED` with nothing open (#5285).

## 0.37.183 - 2026-12-25

- **`loop_config.py check` accepts `tracker: local`** in `.gatekeeper.yml`, the gatekeeper's local-ticket setup (#5284).

## 0.37.182 - 2026-12-24

- No changes in this package; bumped in lockstep.

## 0.37.181 - 2026-12-24

- `agy-cloud` is a verifier harness: a Claude author's PR can be verified on `agy-cloud` and an agy author's on `claude-cloud`, with host harnesses as the fallback. An `agy-cloud` verifier needs a model above the light tiers, and an agy author now counts as the Gemini family (#5219).
- A cloud environment no longer carries a copy of the host's `~/.agents/loop.yml`: `claude-cloud-env` and `claude_cloud.py setup` remove the retired variable and `loop_config.py export` is gone. In a cloud VM the allowed harnesses are `claude` plus those whose login was seeded. `claude-cloud-run` with no model configured passes none and says the harness default is used (#5258).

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

- `claude-cloud-run` sends its brief without the `[Message from session …]` line, so the cloud session takes the
  command as its own task; the brief still counts as agent-posted, never as the owner's words (#5234).

## 0.37.174 - 2026-12-24

- omnigent-agents: a worktree launch dir's HEAD carries the remote branch's own name instead of a local `launch/<folder>` branch the cloud can't clone, and a cloud start whose branch or upstream the forge remote lacks is refused at once, naming it (#3713).

## 0.37.173 - 2026-12-23

- omnigent: `workflow.stage_skills` accepts `spec_challenge`, the skill that challenges a larger enhancement's spec once, or `none` (#5218).

## 0.37.172 - 2026-12-23

- `omnigent-agents`: `loop_config.py check` accepts `verifier.angles` in a repo's committed `.agents/loop.yml` and refuses it in any other file, and accepts `angles` on a `.gatekeeper.yml` `risk.levels` row (#5217).

## 0.37.171 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.170 - 2026-12-23

- `omnigent-agents`: a Claude session `start` or `run` creates with a role (a top-level lead included) gets `OMNIGENT_ROLE` and `AGENT_ROLE`, through its `--settings`; other harnesses get neither. Only `worker` and `verifier` sessions launch lean and are finished by `reap --merged`, whatever another role's `tools:` frontmatter says (#5196).

## 0.37.169 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.168 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.167 - 2026-12-23

- `omnigent-agents`: `SKILL.md` is a short index; its text moved verbatim to `references/`, loaded on demand (#5182).

## 0.37.166 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.165 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.164 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.163 - 2026-12-23

- `omnigent-agents`: `agy` is recognised as an invoking harness (`$ANTIGRAVITY_AGENT`), so with no `harnesses:` list an
  agy session may start agy agents, and a refusal of another harness names the list to add. A `claude-cloud` verifier
  with no resolvable effort is now refused before its session is created, not after (#5170).

## 0.37.162 - 2026-12-23

- `omnigent_agent.py start` and `run` subscribe the calling session to the child they start, so a sub-agent that
  starts one hears its turn ends and prompts; `--no-subscribe` opts out, and a failed subscribe only warns. A caller
  that is already the child's parent is not subscribed again (#5158).

## 0.37.161 - 2026-12-23

- `test_no_session_is_created_outside_the_resolved_list` fits the 30s test budget under the nightly Hypothesis profile
  with coverage: it builds the driver's command line and reads the role files once, not per example, with the same
  strategies and example count (#5156).

## 0.37.160 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.159 - 2026-12-23

- `operating-omnigent` runs a bounded privileged command with `osudo` (`omnigent-sudo-gate`, one tap, no password) where it is installed and allowlisted, and falls back to a session terminal only where it is not or the step needs prompts, a TUI or 2FA (#5144).

## 0.37.158 - 2026-12-23

- omnigent-agents: `start`/`run claude-cloud --cloud-env` passes over a host that doesn't have the workspace instead of
  placing the session there, and an explicit `--host` without it is refused before any session exists (#5089).

## 0.37.157 - 2026-12-23

- **Breaking:** `omnigent_agent.py` starts a session only on a harness `harnesses:` allows (`claude`, `codex`, `agy`;
  `loop.local.yml` or `~/.agents/loop.yml`, never the committed file), else only on the invoking harness. A verifier
  with none configured takes the list in its order, not `codex`, `agy`, `claude`. `loop_config.py harnesses` prints the
  list. See MIGRATING.md (#5009).
- A cloud VM's `$AGENTS_LOOP_YML` is written to `~/.agents/loop.yml` by `loop_config.py show`, `harnesses` and `export` too, not only by a
  `cloud_verifier.py` pass, so a cloud lead sees the developer's list (#5009).

## 0.37.156 - 2026-12-23

- No changes in this package; bumped in lockstep.

## 0.37.155 - 2026-12-23

- omnigent: `workflow.stage_skills` accepts `split`, naming the skill that splits an epic (#617).
- `claude-cloud-run` no longer asks its session to check the repo's policy against the newest pack release, so a
  command runs on a repo whose policy that release can't read. Building sessions still check. (#5085)

## 0.37.154 - 2026-12-22

- A verifier start with `--harness` of the family `--author` names is refused unless `--same-family` is given, as
  `--harness claude` for Claude-written code was marked same-family silently. A start with no `--harness` still falls
  back to the author's family where the loop config's candidates do (#1070).
- A start says how much memory it needs on its host and is admitted when that much is free: 250 MB for a cloud
  start (was 1200), 1536 MB for a local agent. `--needs-mb N` on `start`, `run` and `claude-cloud-run` replaces it.
  On macOS, memory pressure warn now refuses only a start that needs more than 512 MB. A `claude-cloud-run` refused
  for capacity says to retry it and offers no host fallback. (#4985)

## 0.37.153 - 2026-12-22

- `omnigent-agents` holds no role list of its own: a role is a skill folder's `<role>.md` whose frontmatter says
  `role: <role>`, and its `tools`, `phase`, `one-per-pr`, `reviews` and `label-only` keys are what the driver does
  with it. The layer exceptions from `omnigent-agents` to `engineering-loop`, `demo` and `pr` are gone (#1069, #631).

## 0.37.152 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.151 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.150 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.149 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.148 - 2026-12-22

- **A revive waits out a transient 503 (#5052).** `send` and `relay` to a reaped session, and `wait` resuming a crashed child, retry the revive after 15 s and 30 s when the server answers HTTP 503 (a cold-starting runner not yet initialized), and stop early once the runner is online. Any other error still fails at once.

## 0.37.147 - 2026-12-22

- `operating-omnigent`: a `sudo`, login or 2FA prompt goes to a session terminal where the owner types
  only the secret, instead of a command handed over to copy-paste (#5060).

## 0.37.146 - 2026-12-22

- **A lead starts and is heard with no supervisor (#4290).** `omnigent_agent.py` no longer holds the polling supervisor: `supervise`, `wait-on`, `end-on`, `handback` and `direct`, the `--registry`, `--after`, `--leads <file>` and `--no-heartbeat-check` flags, `OMNIGENT_SUPERVISE_REGISTRY` and the brief's `OMNIGENT_SESSION_LINK=` line are gone. `start --top-level` always subscribes the root of the caller's session tree on Omnigent's server, `--direct` (a lead the owner drives) subscribes nobody, and SKILL.md's *Waiting on a PR or a time* names `sys_pr_watch` and `sys_reminder_set`. `broadcast --leads` reaches the live sessions labelled `omni.role=lead`, `report` takes its path, and an archived session is resumed with `send --unarchive`. The silent-stall watch #5039 added to `supervise --console` ends with it; its archive guard stays.
- **Adopt:** needs an Omnigent server with `sys_session_subscribe` on cloud sessions, `sys_pr_watch` and `required_capabilities` on `sys_session_create`. Before you update a host that runs the supervisor as a service, stop and remove it with the version you have (`supervise --registry <file> --uninstall`): the new script has no such command, so a unit left behind restarts and fails (agent-hygiene names it; `systemctl --user disable --now 'omnigent-supervise-*'` ends it). Leads that already run were subscribed by nobody: subscribe to each once.

## 0.37.145 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.144 - 2026-12-22

- `supervise --console` nudges a lead that has sat idle on a `STILL WORKING` for 2 hours with no progress, once, and
  escalates it to its manager when it is still idle on the same wait 10 minutes later. An open PR no longer hides the
  stall. `--silent-stall-seconds` or `$OMNIGENT_SUPERVISE_SILENT_STALL_SECONDS` sets the time, 0 turns it off (#5039).
- `reap`, `sweep` and every other finish keep a session that still holds an issue claim or a draft PR, naming each, until
  it is handed off or released; `reap --force <session>` archives it anyway, a lead with an open labelled PR included (#5039).

## 0.37.143 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.142 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.141 - 2026-12-22

- `loop_config.py` and every start read the main checkout's gitignored `.agents/loop.local.yml` in a linked worktree,
  below the worktree's own file, key by key, on this host or another; `show` names the file each value came from. A
  launch dir made from the main checkout reads that file instead of getting a copy (#4991).

## 0.37.140 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.139 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.138 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.137 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.136 - 2026-12-22

- A `loop.yml` still holding `loop.cap` or `loop.ignore_branches` no longer stops `omnigent_agent.py start`: an ordinary
  read skips it with an `ignored:` line naming its new place; `loop_config.py check` still refuses it (#4964).

## 0.37.135 - 2026-12-22

- A lead's start reads `land.needs` from a base branch's `.gatekeeper.yml` that still holds the pre-#4755 keys, instead of refusing it (#4948).

## 0.37.134 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.133 - 2026-12-22

- On macOS, leftover swap no longer refuses a start while memory pressure is normal: swap in use counts only when the pressure level cannot be read or `OMNIGENT_MAX_SWAP_MB` is set (#4973).

## 0.37.132 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.131 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.130 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.129 - 2026-12-22

- No changes in this package; bumped in lockstep.

## 0.37.128 - 2026-12-21

- `omnigent-agents`: `start` and `claude-cloud-run` accept a versioned Claude model ID (`claude-sonnet-5-6`) on a
  harness that lists only the family alias, and send the alias. Where the list names the model the alias resolves
  to, another version is refused (#4633).

## 0.37.127 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.126 - 2026-12-21

- `omnigent_telemetry.py` follows every page of `/v1/usage/telemetry` (`next_cursor`, or `has_more` with `offset`; a single-page server still works) and fails loudly: when a source answers HTTP 422, times out or dies, the report still prints what answered, names the missing sections, prints an `ERROR` banner on stderr and exits 1 instead of dropping them silently (#4932).

## 0.37.125 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.124 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.123 - 2026-12-21

- `loop_config.py` validates `workflow.enabled` as a boolean in every layer (default true) and `check` exits 1 on the retired prose line `Engineering loop: off` with one line naming `workflow.enabled`, `.agents/guards.local.yml` and MIGRATING.md (#4595).

## 0.37.122 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.121 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.120 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.119 - 2026-12-21

- No changes in this package; bumped in lockstep.

## 0.37.118 - 2026-12-21

- `claude_cloud.py` and `claude_environments.py` move to the new `cloud-run` package; `omnigent_agent.py` and `agy_cloud_token.py` find them there (#4758).

## 0.37.117 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.116 - 2026-12-20

- omnigent-agents: `match-hosts` judges the host rows with its own `fleet` and `matching`, which moved here from the gatekeeper; its output is unchanged. The gatekeeper no longer runs `host-rows` (#4683).
- `loop_config.py` takes `.agents/loop.yml`'s `workflow:` (`stalled_after_hours`, `session_required`, `session_field_id`) and refuses each old `.gatekeeper.yml` key with its replacement, as the gatekeeper does; the supervisor passes `workflow.stalled_after_hours` to `check stalled --stalled-after-hours` (#4755).
- `loop_config.py` accepts `workflow.max_passes` and refuses `verifier.max_passes` and `loop.cap` in the policy file, naming it; `loop.cap` in a loop.yml says it moved there (#4832).
- `omnigent_agent.py`'s `capacity()` and `far_capacity()` read a macOS host's 1-minute load, available memory (`vm_stat` free, inactive and speculative pages), swap in use and kernel memory pressure through one probe (`sysctl`, `vm_stat`) and refuse or wait on low memory, swap over `OMNIGENT_MAX_SWAP_MB` (default 4096) or memory pressure at warn or critical, naming the measured values, instead of starting unchecked; a remote Mac is read over one `ssh` round-trip; Linux `/proc` reads are unchanged (#4857).

## 0.37.115 - 2026-12-20

- omnigent-agents: the `--console` supervisor runs `own-pr` for the PR's lead on a `waiting` `land` event and `reap --merged --pr <n>` on an `ok` one, once per event ref and state, in place of `land` starting them detached (#4682).

## 0.37.114 - 2026-12-20

- `loop.yml` gains a `workflow:` section whose `stage_skills` names the skill for each loop stage (#4681), validated as `.gatekeeper.yml`'s `practice:` was (`test` a skill name or a list); `loop_config.py check` refuses `practice:` in the policy file naming the new key, and runs the PBT PR CI check (#4225) the gatekeeper's `check setup` ran, on `workflow.stage_skills.test`. `stage_skills(config)` resolves it per stage. `omnigent_agent.py` loads the Codex pass predicate from engineering-loop.
- The supervisor's wedged-turn watch re-reads the session before it posts and stands down when the session has moved since the poll, so a lead whose foreground call just returned is no longer told to be reaped (#4773).

## 0.37.113 - 2026-12-20

- `.gatekeeper.yml`'s pre-commit check reads a risk level's `reviewed_by` (`verifier`, `person`, `either` or `none`), as the gatekeeper does (#4754).
- `loop_config.py check` refuses `host.heavy_wrapper`, `host.min_available_mb`, `host.max_swap_used_mb` and `host.load_wait_seconds` in `~/.agents/loop.local.yml`, and `.gatekeeper.yml`'s `checks.cost` and `loop.short_seconds`, with one line naming each one's new home (#4757); a host child's brief puts its lead lock in front of `$GATEKEEPER_RUN_PREFIX`.
- `omnigent_agent.py` places only a session that may land (a lead, or one given `--needs`) by the repo's `land.needs`, so a verifier or worker child in such a repo starts where it would without the policy; a verifier session that never received its brief no longer blocks the next Codex pass on its head, and the refusal names the harness the earlier session ran; a host that had to wait for capacity takes a start only on two readings with room in a row, and `start`'s retry after a missed brief waits for capacity first (#4778).

## 0.37.112 - 2026-12-20

- `loop_config.py check` refuses `loop.ignore_branches` in an operational file or `.gatekeeper.yml`, naming `.agents/guards.yml`, where the guards now read it; `ignored_branches` and `branch_ignored` are gone with it (#4756).

## 0.37.111 - 2026-12-20

- `.gatekeeper.yml`'s risk settings are one `risk.levels` table: the pre-commit check and the docs follow the gatekeeper (#4753).
- `loop_config.py` reads a `loop.yml` key it has never heard of as a newer pack's: every read but `check` skips it with one stderr line per process naming the file and the key, so a repo's `loop.yml` that gains a key no longer stops machines on an older pack (#4790). `check` (pre-commit's `lint:loop-config`) still refuses it with its did-you-mean, and a removed or moved key (a policy key, a misplaced `setup:` or `host:`, `placement.hosts`) is still refused on every read, naming what replaced it.
- The supervisor's direct-idle watch no longer tells the manager to push a session whose last turn ends on its owner's open card; the answer is the next step (#4802).

## 0.37.110 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.109 - 2026-12-20

- Test fixtures and the omnigent-agents docs name Gemini Helium (`gemini-helium-{low,medium,high,xhigh}`) in place of the retired model ids (#4767); effort, signature and quota-group parsing are unchanged.

## 0.37.108 - 2026-12-20

- omnigent-agents holds the host rows and gate placement the gatekeeper had (#4680): `host-rows` prints Omnigent's host rows checked (`LOOP_HOSTS_JSON`'s file, else `GET /v1/hosts` with `OMNIGENT_SERVER` or `~/.omnigent/config.yaml`), which the gatekeeper's `land.needs` check and host admission read; `match-hosts` and `place-gate -- <command>` (the gatekeeper's `local-ci --place`) keep their output and exit codes.

## 0.37.107 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.106 - 2026-12-20

- No changes in this package; bumped in lockstep.

## 0.37.105 - 2026-12-20

- The supervisor sets an issue's `Session` field through the gatekeeper's GitHub adapter, and its notes name engineering-loop's `loop.py claim` and `record waiting`, which write the claim, `Owner:` and `Waiting on:` records it reads (#4679). The lead preamble tells a lead to put its `OMNIGENT_SESSION_LINK` before engineering-loop's `loop.py claim`, `claim --pr` and `release`, no longer before `approvals.py check build` and the deleted `approvals.py claim`.

## 0.37.104 - 2026-12-19

- `omnigent_agent.py`'s `question` subcommand is gone: its only reader was gatekeeper's question-card check, which #4678 removed (#4733).

## 0.37.103 - 2026-12-19

- No changes in this package; bumped in lockstep.

## 0.37.102 - 2026-12-19

- The `approved:spec` watch no longer raises an issue carrying `loop:hold`, holding a standing `Assigned:`/`Handover:` claim, or whose spec approval or claim names a `Session:` on another Omnigent server, even when this server has no active lead, so two supervisors on one repository no longer dispatch the same build twice (#4721).

## 0.37.101 - 2026-12-19

- No changes in this package; bumped in lockstep.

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

- `supervise_registry`: an open owner card on the manager no longer silences a leaf lead's waiting-on-manager turn end unless the lead's wait names that card, or a PR or issue it covers, or asks the owner; coordinators keep waiting on any open card (#4675).

## 0.37.94 - 2026-12-18

- omnigent-agents: the supervisor no longer tells an archived session or raises an `[act]` alert inviting `relay --unarchive` for it, and an archived session's relay note never lists its parent or the supervisor's notify session as a sub-agent (#4519).

## 0.37.93 - 2026-12-18

- agy proxy auth for Claude cloud verifiers: a `.claude/claude-cloud-environment.json` with `"agy_proxy_auth": true` gets agy's two Google hosts (`daily-cloudcode-pa.googleapis.com`, `www.googleapis.com`) allowed, and the new host refresher `agy_cloud_token.py --checkout <checkout>...` (an Omnigent scheduled task every 30 minutes on the host holding the agy login) refreshes that login when it nears expiry and replaces the bearer network secret on both hosts in each opted-in environment, one per host, never printing the token or pushing a stale one. `--harness agy` from a cloud VM names the opt-in instead of `$AGY_OAUTH_JSON`. The refresher reads agy's nested login (`token.access_token`, `token.expiry`) and resolves each checkout's environment as `claude-cloud-env` does (the loop config's `cloud.envs.<owner/repo>` or `cloud.env` first), and applying an opted-in definition drops the old `AGY_OAUTH_JSON` variable (#4655).

## 0.37.92 - 2026-12-18

- The supervisor no longer nudges, revives, raises no-progress or suggests reaping a lead parked on an open owner card, including one its manager or creator holds; `waiting on owner's card` and `waits on card <id>` read as owner asks (#4661).

## 0.37.91 - 2026-12-18

- `claude_cloud.py setup` sends a network secret as the raw token, since the cloud proxy puts the value on the request as it is and an upstream refuses the base64, and replaces a host's existing secrets by the live listing's `credential.host_constraint` and `credential.id`, so a re-run leaves one secret per host instead of adding another (#4654).

## 0.37.90 - 2026-12-18

- A `claude-cloud` start honors `OMNIGENT_PERMISSION_MODE` when it names `auto` or `bypassPermissions` and no `--permission-mode` is given, so an unattended coordinator's cloud children no longer start in `auto` and stall on a prompt; the flag still wins, and any other value still warns and is not sent (#4642).

## 0.37.89 - 2026-12-18

- `agents.verifier.cross_family: preferred` (#4632) in a developer's loop.yml tries another model family first among the harnesses that file names and falls back to the author's own silently; without it a verifier start keeps the configured order, and no `Harnesses:` proof is asked of the gate.

## 0.37.88 - 2026-12-17

- omnigent-agents: a remote `claude-cloud --pr N` start (`--host <bridge>`) sends the PR's current branch as `cloud_ref` (an explicit `--cloud-ref` still wins), and any `claude-cloud --pr N` start puts the PR's head SHA in the brief for the session to check, so a PR branch that moved no longer starts on a stale commit; unresolved PR metadata refuses the start (#4623)

## 0.37.87 - 2026-12-17

- No changes in this package; bumped in lockstep.

## 0.37.86 - 2026-12-17

- `omnigent_agent.py` start preflight reads `agy` as the `antigravity-native` harness, so a host reporting the legacy `agy: needs-auth` beside a ready `antigravity-native` is no longer refused (#4611).

## 0.37.85 - 2026-12-17

- No changes in this package; bumped in lockstep.

## 0.37.84 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.83 - 2026-12-16

- `omnigent_agent.py question <id>` reads `GET /v1/sessions/<sid>/questions/<id>`, the route Omnigent serves (the session from `--session`, else `$OMNIGENT_SESSION_ID`), instead of a `/v1/questions/<id>` that answered 404 (#4529).
- `refuse_stale_workspace` runs its remote HEAD check for a remote start without `--self-worktree`, which the early return `self_worktree or remote` made dead code; a remote verifier start still passes `self_worktree=True` and skips it (#4577).

## 0.37.82 - 2026-12-16

- `omnigent-agents`: a Codex verifier start is no longer refused by an earlier verifier session on the same PR head that ran on another harness (a Claude fallback pass); only an earlier session on the same harness, or one whose harness can't be read, still refuses it (#4566).
- `claude_cloud.py setup` no longer crashes on `headers()` handing both login tokens to `Out.hide` in one call: it now hands each token over on its own (#4570).

## 0.37.81 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.80 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.79 - 2026-12-16

- `omnigent_agent.py start --role verifier` on another `--host` (or with `--self-worktree`) starts in the remote main checkout without a worktree pre-made over SSH: its brief tells the verifier to make a detached worktree at `Reviewed head:`, verify there and remove it; a local start keeps the `HEAD == Reviewed head:` check (#4545).

## 0.37.78 - 2026-12-16

- `omnigent_agent.py start` refuses, before creating a session, a host whose `configured_harnesses` reports the requested harness as `needs-auth`, `binary-missing` or `false`, exiting non-zero with a `run omni setup on the host` remediation instead of leaving a dead session; a host that names no harnesses, or not this one, starts as before (#4537).
- `supervise` no longer reads the hex of a `question_<id>` card id in a turn's wait as a session id (it is a card wait), so a lead waiting on a card raises no "no progress" event (#4542).

## 0.37.77 - 2026-12-16

- `omnigent-agents` supervise: the `direct-idle` alert stays quiet while a direct session's last turn ends on a wait that holds: `parked`, an `until` time still ahead, or a `Waits:` naming a session that is still alive. It fires as before with no wait, once the time has passed, or once the waited-on session has ended (#4303).
- **omnigent-agents:** a Codex usage limit that says `try again at Dec 19th, 2026 2:26 PM` is now read as a reset (in the host's local zone), so the verifier launcher skips Codex until then instead of re-recording a one-hour cooldown (#4532).

## 0.37.76 - 2026-12-16

- No changes in this package; bumped in lockstep.

## 0.37.75 - 2026-12-16

- `omnigent_agent.py supervise-registry`: a followed lead idle on a `STILL WORKING` that names no session but says it waits on sessions it started ("waiting on two cloud workers") is woken when one of the unfollowed workers its `leads=` registry lists ends a turn, as it already was for its children, so a claude-cloud worker that can message no one still wakes it. Its deadline is held off, not spent, while one of those sessions shows life; once all are quiet the quiet counts from the last of them, and the stall reaches `--notify` keyed on the wait and those sessions, once more after 4x the deadline, as a named wait's does (#4521)

## 0.37.74 - 2026-12-15

- `omnigent_agent.py start … --harness claude-cloud` sends the checkout branch's upstream (`branch.<b>.merge`) as the cloud session's ref whenever one is set, not only for a `launch/` branch, so a local `fix/…` branch tracking a differently named remote branch starts its session on the remote's name. A branch with no upstream that its forge remote does not hold (one `git ls-remote`) is refused before any session exists, naming the `git push -u` to make; nothing is pushed for the caller (#4511).

## 0.37.73 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.72 - 2026-12-15

- No changes in this package; bumped in lockstep.

## 0.37.71 - 2026-12-15

- `omnigent_agent.py question <id>` prints an owner question card as Omnigent's `GET /v1/questions/<id>` holds it, as JSON, exiting 1 with one line when it can't be read, for the gatekeeper's card-verified go (#4454).
- `loop_config.py check` reads `bot.<login>.verifier` (`exempt`, `required` or `tag-pin`) as the gatekeeper does and refuses any other value (#4459).
- `omnigent_agent.py supervise`: the login watch no longer asks the owner to log in when `omnigent login-status --live` fails to reach the server (`network_error`, a TLS reset, a timeout, a DNS or connection failure); like a server 5xx, it keeps the last state and looks again after `LOGIN_RETRY`. A refusal or an expired grant still asks for a login (#4468).
- `omnigent_agent.py claude-cloud-run`: a command that writes a gate record runs at `agents.worker`'s Claude model (its own, else its `fallback` entry on a Claude harness), no longer at `agents.helper.model`, which a setup may make its small model, the one that refuses a record (#4377). An explicit `--model` is kept unless it is the helper's own model; a command that records nothing still takes the helper; with no worker model the helper runs it as before (#4482).

## 0.37.70 - 2026-12-15

- `loop_config.py` validates `.gatekeeper.yml`'s `targets:` (each entry's sections by the top-level validators; any other section or a nested `targets:` refused even on a lenient read) and `loop.spec_required`, and takes `loop: {ignore_branches: [<glob>...]}` in every `loop.yml` layer, refusing any other `loop.` key there as the repo policy's (#4240). New API: `target_for`, `target_policy` and `deep_merged` resolve a policy for a base branch, `ignored_branches` and `branch_ignored` read and match the ignore list; `land.needs` placement reads the default branch's `targets:` entry.
- `claude-cloud-run` writes a proof log beside its report, `<report>.proof.log`, stamped with the head on line 1 and the command on line 2, then the `EXIT:` line and the log tail, and prints its path, so `loop.py brief --proof` takes a cloud run's proof without a hand edit; the report keeps opening with `EXIT:` (#4426).
- `supervise`'s `approved:spec` watch no longer raises an issue a PR already builds: a merged PR that closes it (or `Implements` it, left open for its sign-off), or an open PR, a draft included, linked to it by text or by hand, read from the issue's timeline only for an issue about to be raised (`pr_builds`); and `issue_refs` reads every issue a multi-issue lead title lists (`o/r#101 & #102`, `#101/#102`, `#101, #102`, `<repo name>#101`), a bare `#N` continuing the list a ref of the repo opened (#4431).
- `omnigent_agent.py start`: a verifier session that was stopped no longer keeps its worktree "in use", so a rerun starts in the same worktree; a verifier whose turn still runs there, and any live lead or worker, still hold it (#4442).

## 0.37.69 - 2026-12-15

- `wait --pr` (and `run --pr`) warns when a cloud worker's `claude/…` branch is not its PR's head branch and holds commits the head lacks: a cloud session pushes only to `claude/*`, so on a `loop/…` or `fix/…` head its fix round landed beside the PR and the lead waited on a head that never moved. The warning names the branch, its tip, the head and the fast-forward command, or the merge where they diverged (#4392).
- `claude-cloud-run` no longer asks a recording run's session to judge a forge write: the brief of a command that records a gate says the command pushes its own record, asked for by the caller, where it said "push nothing"; and after the run exits 0 the caller reads the forge for a record on HEAD's tree, warning when there is none (#4393).

## 0.37.68 - 2026-12-15

- `supervise` keeps `<registry>.heartbeat` fresh through a slow poll: a daemon thread rewrites it each minute while a poll runs, up to 30 minutes, so a `queue-rejects` sweep reading a week of job logs no longer makes a working supervisor read as dead and block `start --top-level --role lead`; a poll past the cap, or a loop that stopped polling, still goes stale (#4410).

## 0.37.67 - 2026-12-15

- `loop_config.py check` takes `host.heavy_wrapper` as `none` or a command prefix a shell can split, and refuses a blank, non-string or unclosed-quote value naming the key; `gate_slot_folder()` and `gate-host` read the gatekeeper's slot folder, `${XDG_CACHE_HOME:-~/.cache}/gatekeeper/` (#4239).
- `loop_config.py check` also refuses `host.heavy_wrapper` set with no value (`heavy_wrapper:`, `null`, `~`), `''`, `'' --flag` and a NUL byte, as the gatekeeper does (#4239).
- omnigent-agents: skip `epic` container issues (by `epic` label or `sub_issues_summary`) in `approved_specs` sweeps, and add optional `delivery` (`steer` | `queue_on_idle`) support to `Omnigent.send` and `send`/`relay` CLI flags (#4327).
- A `claude-cloud-run` brief tells the cloud session to run the gatekeeper's record tooling (`gatekeeper.py`, `approvals.py`, `local-ci`, `gate-record`) from the checkout or the pack clone, never a copy preinstalled in the VM's environment (#4329).
- `claude-cloud-run` now has the cloud session copy the command's last 200 log lines verbatim into its report and prints them before the result line, so a failed run's output reaches the lead as printed, not as a model's summary; a report with no such block says so on stderr ([#4337](https://github.com/kzarzycki/agent-skills/issues/4337)).
- `omnigent_agent.py` reads antigravity-native's `skip` permission mode as `bypassPermissions`, so a `claude-cloud` child started by a skip-mode antigravity session without `--permission-mode` gets bypass instead of being cut down to `auto` and its permission prompts ([#4362](https://github.com/kzarzycki/agent-skills/issues/4362)).
- A cloud session's brief that runs the pack's newest release has it run `gatekeeper.py check policy` in the target checkout before any build, and stop `USER NEEDED` when the release can't read the repo's policy, instead of learning it from `land` after a build and a verifier pass; a brief that pins a release with a `Pack:` line runs that release unchecked ([#4364](https://github.com/kzarzycki/agent-skills/issues/4364)).
- `claude-cloud-run` runs a command that writes a gate record (`--record`, a gatekeeper `record`) at the configured `agents.helper.model` whatever `--model` says, with one warning naming the ignored model, since a small model refuses the recording; and a report with no `EXIT:` line now prints its last lines under the failure, so a refusal or a question is shown instead of read as a flaky route and retried ([#4377](https://github.com/kzarzycki/agent-skills/issues/4377)).

## 0.37.66 - 2026-12-14

- Harden the `omnigent_agent.py` supervisor's restart: it replays no `loop:dequeued` comment of a merged or closed PR, re-seeds a lead's progress and idle clocks from its live history, and ignores a worker that ended days earlier; it rewrites `<registry>.heartbeat` each poll, which `start --top-level --role lead` now requires fresh (exit 2 otherwise; `--no-heartbeat-check` for tests and debugging); and it reloads when the script's content hash changes, keeping any unposted line in `<registry>.state.json` so a stuck post never blocks an upgrade (#4263).

## 0.37.65 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.64 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.63 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.62 - 2026-12-14

- `loop_config.py`: validate `.gatekeeper.yml` `practice.test` as a non-empty string or non-empty list of non-empty strings (#4225).

## 0.37.61 - 2026-12-14

- Add `land.auto_land` to the `.gatekeeper.yml` schema `loop_config.py check` validates, so a policy file that sets it is no longer refused as an unknown key and the two schemas name the same keys again; a blank `auto_land:` is refused there as the gatekeeper refuses it (#4256).

## 0.37.60 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.59 - 2026-12-14

- No changes in this package; bumped in lockstep.

## 0.37.58 - 2026-12-14

- Clarify in `omnigent_agent.py`'s `LEAD_PREAMBLE` that a `gatekeeper.py check merge <pr>` exit-0 pass with `merge: gates` against `origin/<base>`'s `.gatekeeper.yml` is standing repo policy authorization to run `gatekeeper.py land <pr>` without asking on an owner card (#4199).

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

- No changes in this package; bumped in lockstep.

## 0.37.50 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.49 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.48 - 2026-12-13

- No changes in this package; bumped in lockstep.

## 0.37.47 - 2026-12-10

- `omnigent-agents`: `--console` supervisor `wait_news` wakes followed leads on the next tick when a waited-on session is already `idle`, `stopped`, `cancelled`, `failed`, or `archived: true` (including multi-session prose waits and unreadable archived histories), includes the worker's final status/summary, and deduplicates across subsequent ticks (#4105).

## 0.37.46 - 2026-12-10

- No changes in this package; bumped in lockstep.

## 0.37.45 - 2026-12-09

- `omnigent_agent.py` places sessions and gates by Omnigent's generic host records (`GET /v1/hosts`: `capabilities`, `placement: auto|manual`, `max_load`): automatic placement (`start` by `land.needs`, which it reads from `.gatekeeper.yml` through `loop_config.py` instead of running `gatekeeper.py match-hosts`; a cloud caller's `start` without `--host`; `gate-host`) picks only an online host that is not `placement: manual`, carries no `orchestration` capability and offers every need, and fails closed naming why each host was passed over; an explicit `--host` is taken whatever its placement but must offer the needs; the built-in `claude-cloud` route offers `os:linux` and `env:loop-work`. A record's `max_load` beats `OMNIGENT_MAX_LOAD_<HOST>` and the `HOST_LIMITS` row, and the orchestration host is the one with the `orchestration` capability. The new `hosts --json` prints the rows (`name`, `host_id`, `status`, `capabilities`, `placement`, `max_load`) for the gatekeeper. `gate-host` picks only with `placement: auto` and takes `--needs`. The setup's values file is `cos.yml` (`$COS_VALUES` still names another), read with one YAML reader; `hosts.orchestration` there, the `~/.config/engineering-loop/host` reader and `placement: {hosts: [...]}` are gone. `loop_config.py` validates a machine-only `host:` block in `~/.agents/loop.local.yml` (`name`, `capabilities`, `placement`, `max_load`, `min_available_mb`, `max_swap_used_mb`, `load_wait_seconds`, `heavy_wrapper`), refuses it in any other file, accepts `placement: auto`, refuses a `hosts` list with what replaced it, and refuses `.gatekeeper.yml`'s `loop.gate_exclude_hosts` on a strict check (#4040).

## 0.37.44 - 2026-12-09

- `loop_config.py check` validates the repo's `.gatekeeper.yml` too (`GATEKEEPER_SCHEMA`: unknown keys, wrong types, a value outside its choices, a required key left out, a key set twice, an operational key in the policy file), and pre-commit runs it; `load_gatekeeper` reads it from `origin/<base>`. `.agents/loop.yml` gains `backend`, `placement`, `cloud.gate`, `cloud.verifier` and `ledger.path`, and refuses `checks`, `mutate` and `verifier` as policy keys. `omnigent_agent.py` reads placement, worker and verifier tools, the lead's autocompact and the cloud worker from the loop config alone: loop.md's `Placement:`, `Worker tools:`, `Verifier tools:`, `Lead autocompact:` and `Cloud worker:` lines and its `## Loop settings` block are no longer read. The cloud environment's setup script is `.agents/scripts/cloud-setup.sh` (or `cloud.setup_script`) (#4039).

## 0.37.43 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.42 - 2026-12-09

- A verifier start picks its harness from the loop config's `agents.verifier` alone: its `harness` with its model and effort, then each `fallback` entry with its own (`codex`, then `agy`, then `claude` where none is set), skipping a candidate recorded unavailable (a usage limit or login refusal in `verifier-harnesses.json`, agy's `gemini` or `partner` quota bucket by its model) or, for agy, one this host can't run without `--host`, each with its reason, and never passing one harness's model or effort to another. `--verifier-route`, `$OMNIGENT_VERIFIER_ROUTE`, the host config's `verifier_routes` / `verifier_routes_off` and the `gemini` route are gone: `--harness <codex|agy|claude|claude-cloud>` runs one candidate. Each start writes `<report>.harnesses` (`Harnesses: codex/<m>=unavailable (usage limit, ...); agy/<m>=selected; claude=available`), which `record verdict` carries for the gate's `same_family: when_unavailable` (#4038).

## 0.37.41 - 2026-12-09

- One resolver for the loop's operational config, `loop_config.py` (`show`, `check`, `export`): the setup's `~/.agents/loop.yml`, this machine's `~/.agents/loop.local.yml`, the repo's `.agents/loop.yml` and the checkout's `.agents/loop.local.yml`, then flags, resolved layer first, strictly validated (unknown keys with the nearest one, repo policy keys refused, YAML 1.2 booleans). It replaces `agents.yml` and its hand-rolled parser: the uniform `agents:` block names each role's `harness` (`claude`, `claude-cloud`, `codex`, `agy`; `start auto` starts it), `model`, `effort`, `autocompact`, `tools`, `session` and `fallback: [{harness, model, effort}]`. Cloud environments come from `cloud.envs.<owner/repo>` / `cloud.env` (else loop.md's line), never from a `.claude/settings.local.json` pin read back; `start` and `run` take `--harness`, `--env` (alias of `--cloud-env`) and `--setup`, and `claude-cloud-run` takes `--model`/`--effort`/`--env`/`--setup` and refuses to run with no model (#3757); `export` keeps long model ids and drops prefixed or untagged tokens; `claude-cloud-env` puts the setup's export in the environment; `supervise` restarts on a valid edit of the setup's two files (#4037, #3039).

## 0.37.40 - 2026-12-09

- omnigent-agents: `omnigent_agent.py` loads the shared `_installed.py` from its own folder instead of its inline resolver and its own-script exception; `supervise --install` still refuses to run a service from a checkout of the pack, naming Claude Code's installed copy when there is one (#2761, #4021)

## 0.37.39 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.38 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.37 - 2026-12-09

- The daily sweep and the supervisor no longer count a session's own compaction (its `/compact` command and `[sys_compact resume]` prompt) as the owner talking, and the sweep skips card answers as the supervisor already did, so an agent-driven session is no longer put on the owner's card or flagged owner-driven (#4022).

## 0.37.36 - 2026-12-09

- A claude-cloud environment the pack makes or updates (`claude-cloud-env`, `claude_cloud.py setup`) with the VM's default hosts also allows the hosts mise needs (`claude_environments.MISE_HOSTS`: mise.run, mise.jdx.dev, mise-versions.jdx.dev, mise-java.jdx.dev, tuf-repo-cdn.sigstore.dev), so `mise install` of aqua:, github: and java tools (actionlint, zizmor, ghalint, java) exits 0 in a fresh VM; the default hosts refused them and api.github.com answers 403 for repositories outside the session (#4013).

## 0.37.35 - 2026-12-09

- omnigent-agents: the supervisor's `context-bloat` alert fires on a lead's live context (`omnigent.last_context_tokens` at 60% or more of `omnigent.last_context_window`) or its turn count, no longer on cumulative cache-read tokens, which grow every turn whatever the context's size and made a coordinator rotate a healthy lead (#3995)

## 0.37.34 - 2026-12-09

- omnigent-agents: the --console supervisor follows a lead's moved report: when its ending names another existing `Report:` path, the lead's registry line (report and `.brief`, a missing brief copied) follows it, with one `report-moved` fyi, so a watch never reads a stale report (#3980)

## 0.37.33 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.32 - 2026-12-09

- omnigent-agents: the supervisor's approved:spec watch leaves an issue to the registered lead whose session, or one in its tree, recorded its spec approval or holds its claim, so the coordinator no longer dispatches a second build of an issue a lead approved for itself (#3970)

## 0.37.31 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.30 - 2026-12-09

- The supervisor's `retry-storm` warning counts only `claude-cloud-run` sessions whose report names no `EXIT: <n>` (the run never ran, gave no result or hit a limit). Before, it counted every run under 10 tool calls, so a lead's short proof and gate runs, each with a report, raised a storm (#3944).

## 0.37.29 - 2026-12-09

- The supervisor's and `wait-for`'s `checks` wait reads only the newest run of each check on a PR's head. Before, a run that a re-run or a newer run replaced (often cancelled) stayed in GitHub's list, so a head whose newest runs all passed was reported as "checks red" (#3956).

## 0.37.28 - 2026-12-09

- omnigent-agents: `supervise --console` raises a retry storm, a start-failure burst or a child finishing under an archived lead only for sessions its own registry holds, so a second supervisor on the account is no longer woken for runs it cannot act on (#3945)

## 0.37.27 - 2026-12-09

- No changes in this package; bumped in lockstep.

## 0.37.26 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.25 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.24 - 2026-12-08

- omnigent-agents: `supervise` reads every PR its leads' waits name in a repository in one GraphQL call a poll, where it spent a REST call per PR a minute; an empty bucket is read once until its reset, and PR reads slow to one per 5 minutes while under 10% of the GraphQL bucket is left (#3939)

## 0.37.23 - 2026-12-08

- `omnigent_agent.py start` takes the `claude` and `codex` aliases in any case (`Codex` works), and an unknown agent's error lists the names it knows (#3837).

## 0.37.22 - 2026-12-08

- omnigent-agents: `--notify` with `$LOOP_NOTIFY` unset tells the session the command runs in (`OMNIGENT_SESSION_ID`, or `OMNIGENT_TERMINAL_LAUNCH_SESSION_ID` in a Claude pane) instead of doing nothing, so the detached-run recipe in the verifier role really wakes a verifier when its run ends; outside a session nothing is sent (#3872).
- `supervise` reads a session's own reminder (a user message opening `[Reminder set for <date> <time> UTC]`) as an agent's post, never the owner's, so a lead woken by its reminder is not taken for one the owner drives and its DONE reaches the manager. A DONE the owner drives also reaches the `--notify` session when that session's own last turn waits on the lead (#3883).

## 0.37.21 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.20 - 2026-12-08

- omnigent-agents: `wait-for` counts a zombie run as ended and `kill_group` stops at a group of zombies instead of escalating to SIGKILL, so a container whose PID 1 never reaps no longer looks like a run that will not die (#3867)

## 0.37.19 - 2026-12-08

- Pins each sibling package at the same release's tag (`ref: <sibling>-vX.Y.Z-dev`) instead of a `^X.Y.Z` range, so a project that pins `omnigent` alone installs (#2767).

## 0.37.18 - 2026-12-08

- `supervise`'s PR-stall watch raises, in a repo with queue duty, only a PR the loop owns: opened by the account running the loop (the login `check build` trusts), or owned by a lead or worker of this setup. A teammate's PR is skipped, with one log line while the skipped set holds. Without the gatekeeper package or a `gh` login it raises no PR and logs why (#3868).

## 0.37.17 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.16 - 2026-12-08

- omnigent: `apm.yml` lists `antigravity` in `targets:`, so a project that targets only Antigravity gets its skills in `.agents/skills/` (#3764)

## 0.37.15 - 2026-12-08

- A failing run of the `match_hosts` launcher test now shows the gatekeeper's stderr, so an intermittent exit 2 says why (#3887).

## 0.37.14 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.13 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.12 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.11 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.10 - 2026-12-08

- `supervise` re-executes itself in place when its values file (`$COS_VALUES`, else `cos-values.yml`) changes, as it does when its own script is replaced, so a setting such as `direct_idle_minutes` takes effect without a hand restart. It writes its state first and waits for a quiet poll. A values file whose settings a fresh start would refuse is logged once, and the running supervisor carries on (#3844).

## 0.37.9 - 2026-12-08

- Every dependency on a sibling package of the pack now selects its skills by name (`skills: [...]`), so apm 0.39 deploys `gatekeeper` loose into `.claude/skills` and `.agents/skills` like every other package, instead of as a native Claude plugin in `.agents/plugins/`, which is reported not to load in git worktrees or `claude -p`; apm 0.30 still deploys the same skills. A consumer that lists `gatekeeper` itself in its `apm.yml` adds `skills: [gatekeeper]` to that entry, since an unselected declaration makes apm install the whole plugin again (#3786).
- Each skill's `scripts/` ships a `.gitignore` holding `__pycache__/` in place of the `__pycache__` marker file, which apm 0.39 no longer deploys into a skill: the bytecode a script run or an import writes into an installed skill stays out of the consumer's `git status`, and apm leaves it out of the lock (#428). `gatekeeper.py` sets `sys.dont_write_bytecode` before it loads its sibling modules, so a gatekeeper run writes bytecode for none of them (#3786).

## 0.37.8 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.7 - 2026-12-08

- `supervise`'s approved:spec watch raises only an issue the loop may build: assigned to the account running the loop alone (`check build`'s own rule, read from the gatekeeper package), or unassigned and opened by it. Others' approved issues raise nothing and get one log line naming them. An open PR that names the issue anywhere in its title or body, or an active lead whose brief or report names it, counts as in progress. Each issue is raised once, and again only after its build stopped while it is still open and approved (#3824).

## 0.37.6 - 2026-12-08

- A `claude-cloud` child started with no `--permission-mode` takes its starter's mode: `bypassPermissions` stays, any other named mode gives `auto`, none named sends none. A lead in bypass no longer starts a cloud child that stops on a permission prompt (#3812).

## 0.37.5 - 2026-12-08

- `supervise --registry --console` raises one `start-failure` alarm to the chief of staff when two or more sessions on one host fail to start (`native_terminal_start_failed` or `native_terminal_ensure_failed`) within 15 minutes, naming the host, the sessions and the newest error line; an outage alarms once, and a new burst after a quiet window alarms again (#3805).

## 0.37.4 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.3 - 2026-12-08

- `omnigent_agent.py signature`: an agy (`antigravity-native`) session, whose Omnigent record holds `model` but no `llm_model` or `model_options`, now signs `agy/<model>/<effort>` instead of `?/?/?` (#3784)

## 0.37.2 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.1 - 2026-12-08

- No changes in this package; bumped in lockstep.

## 0.37.0 - 2026-12-08

- omnigent-agents: a `claude-cloud` start from a checkout that pins no environment (its own `.claude/settings.local.json`, its main checkout's, the loop.md `Cloud worker:` line's `env`, or `--cloud-env`) now refuses before any session exists or its head moves, naming `--workspace <launch dir>`, `launch-dir` and a pin written by hand, instead of landing in the account's `Default` environment; no environment lookup (`launch-dir`, `claude_cloud.py start`) falls back to `Default` any more (#3751).

## 0.36.70 - 2026-12-08

- `omnigent-agents`: a cloud brief's pack line says where engineering-loop's `references/` files are (`$HOME/pack/loop/skills/engineering-loop/references/`), since an inlined role file cites them and the checkout may not hold them. Citations of engineering-loop sections that moved into `references/` now name their file.
- `omnigent-agents`: a lead's brief carries engineering-loop's `SKILL.md` with `lead.md`: inlined for a cloud or far-host lead (a cloud lead's also inlines `cloud-lead.md`), and named beside `lead.md` for a host lead, which until now was told to read `lead.md` alone. Inlined role files drop their rule markers, and a cloud brief's pack line names where every engineering-loop file sits in the pack clone.
- `omnigent-agents`: venue-only role lines moved into the brief of the venue that needs them. A host child's host-run note now tells a worker with a `LOOP_HEAVY_LOCK=<path>` line to put that line in front of each test run (worker.md no longer says it, so a cloud worker never reads it), and a cloud worker's PR preamble says resolving a review thread is GraphQL only, so it leaves that to the lead.
- `omnigent-agents`: `omnigent_agent.py handback <n> <what>` prints the `Handback: #<n> <what>` line, and `handback <n> --ready --head <sha>` the `READY FOR VERIFIER: PR #<n> head <sha>` line, refusing a malformed one, as `wait-on` and `end-on` do for theirs. `--head` is required with `--ready`, since a cloud lead's checkout is not the PR's head, and `cloud-lead.md` passes it. It refuses PR `0`, a `<what>` with `--ready` and a `--head` without it, which would drop silently, and prints a multi-line `<what>` as one line.

## 0.36.69 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.68 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.67 - 2026-12-07

- No changes in this package; bumped in lockstep.

## 0.36.66 - 2026-12-07

- omnigent-agents: the supervisor starts a followed cloud lead's verifier itself when its turn ends `READY FOR VERIFIER: PR #<n> head <sha>`, once per head, on the host and checkout the setup's values file names (`verifier_host`, `verifier_checkout` on that host, and optionally `verifier_local_checkout`, the supervisor's own clone used for the origin probe and the brief, else the same path), and sends the lead the report text; with neither set the line is handed back to the manager as before. The cloud lead's brief and the lead role say so (#3721). A report an offline lead could not take is sent again at each poll and, after three, handed to the manager, never dropped.

## 0.36.65 - 2026-12-07

- omnigent-agents: a session the owner drives (`direct`, or one the owner's newest message still drives) that sits idle past `direct_idle_minutes` now goes to its manager as an `act` event that quotes its last turn's ending and says to push it forward, instead of offering to archive it (#3719)

## 0.36.64 - 2026-12-07

- omnigent-agents: the supervisor wakes a lead whose own `Waits: until` time has passed even after the owner has messaged its session (a card answer no longer counts as the owner driving it, and the owner's message mutes only the turn that answers it) (#3716)

## 0.36.63 - 2026-12-06

- Add deterministic supervisor recovery and alerts for dead coordinator/lead runners, free host/lock waits, active-lead archive guards with archived-parent child-finish wakes, wedged queued-input turns, cloud-run retry storms, and lead context bloat (#3697).

## 0.36.62 - 2026-12-06

- omnigent-telemetry: add chronological auto-bucketed activity timeline (`--timeline-bucket-minutes`), `time_to_first_code` & chronological per-session summary table, `>= 15m` idle-gap breakdown (consuming structured `wait_kind` when present with deterministic fallback inference), per-turn usage/context-growth consumption, and fix `infer_role()` precedence so lead/lane titles mentioning `pass N` are not misclassified as `verifier` (#3696).

## 0.36.61 - 2026-12-06

- No changes in this package; bumped in lockstep.

## 0.36.60 - 2026-12-06

- No changes in this package; bumped in lockstep.

## 0.36.59 - 2026-12-05

Tighten `_blank_code_spans` right-padding and drop redundant adjacency guard (#3633); add regression tests for `repoint()`/`launch_dir()` git config handling (#3652) and placed remote cloud report paths (#3653).

## 0.36.58 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.57 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.56 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.55 - 2026-12-05

- omnigent-agents: refuse a placed remote cloud `start`/`run` whose report path lies inside the remote `--workspace` (instead of crashing on local `mkdir`) and turn report-directory `OSError` into a clean refusal before any session is created (#3605).

## 0.36.54 - 2026-12-05

- `omnigent-agents`: scope `claude-cloud-run` launch directories by repository and verify remote identity before reuse (disambiguating same-basename repos across orgs), pass `--cloud-env` from the caller checkout to prevent cross-repo environment pin bleed, and record upstream branches for linked-worktree `launch/*` branches so `launch/*` is never sent as `cloud_ref` (#3598).

## 0.36.53 - 2026-12-05

- `omnigent_agent.py` `signature()`, `running_signature()`, `start()`, and `agy_session()` now resolve `acp` / `acp:agy-cloud` cloud agents via their agent name (`agy`, `cc`, `codex`, `omp`) instead of `?`, preventing false same-family blocks in gatekeeper `kindred()` (#3609).

## 0.36.52 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.51 - 2026-12-05

- `omnigent-agents`: recognize CommonMark multi-backtick inline code spans (tight and one-side-padded double-backtick spans containing backticks, and `N >= 3`-backtick inline spans quoting double backticks) in `omnigent_agent.py start()` while still refusing real empty `` `` `` spans from unquoted heredocs (#3617).

## 0.36.50 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.49 - 2026-12-05

- No changes in this package; bumped in lockstep.

## 0.36.48 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.47 - 2026-12-03

- `supervise`: `direct-idle` now defaults to 240 minutes (was 10) and its alert says the direct session looks abandoned, so an owner back-and-forth with gaps under the threshold wakes the coordinator zero times; `approved-spec` alerts are unchanged (#3580).

## 0.36.46 - 2026-12-03

- omnigent-agents: the cloud-session section now says a lead needs its target repo attached with push access, and that the proxy refuses commit-status and `check-runs` writes on every repo, so gate state goes in a PR comment or pushed ref (#2935).

## 0.36.45 - 2026-12-03

- omnigent-agents: `start` refuses a Codex verifier on a PR head that an earlier verifier session (running, finished or archived) already took, linking the first session; a verifier session now carries the head it was started on as an `omni.head` label, and a new head still starts (#2987).

## 0.36.44 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.43 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.42 - 2026-12-03

- omnigent-agents: a report at an absolute path inside the session workspace that answers 404 relative now retries the absolute path with `base=host` before reporting it not found (#2786).

## 0.36.41 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.40 - 2026-12-03

- Fix shell wrapper compound splitting when `bash -c` is followed by outer commands and support wrapped or comment-stripped detached test-poll probes (#3523).

## 0.36.39 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.38 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.37 - 2026-12-03

- omnigent-telemetry: add opt-in `--activities` breakdown (`scripts/activity_telemetry.py`) with hierarchical `role x category.sub + command` classification, compound shell and REPL dominance weighting, local read-through item cache, active vs. blocking-wait vs. idle vs. calendar-span time metrics, exact LLM/Tool split where timestamps support it, distinct uncached vs. cache-read token attribution, top command sinks, activity flags, and zero-JS offline HTML bars and drill-down (#3514).

## 0.36.36 - 2026-12-03

- omnigent-telemetry: report uncached (`input_tokens + output_tokens`) and cache-read (`cache_read_input_tokens`) tokens separately in split tables and tree JSON, list any unpriced session with recorded tokens regardless of harness/agent under "Tokens with no price", and remove the stale Claude-tokens note from `SKILL.md` (#3512).

## 0.36.35 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.34 - 2026-12-03

- omnigent-agents: `wait-for` run in a `code-mode` session (as in a claude-cloud one) tells `$LOOP_NOTIFY` how the run ended even without `--notify`, since a finished background shell does not re-invoke either; with `LOOP_NOTIFY` unset it warns on stderr. The supervisor's nudge for an unwakeable wait names code-mode too (#3453).

## 0.36.33 - 2026-12-03

- No changes in this package; bumped in lockstep.

## 0.36.32 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.31 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.30 - 2026-12-02

- `gate-host` names where a gate goes among loop.md's `Placement: hosts:`: the host with a free gate slot and the lowest load, judged by the same `host_capacity` a `start` uses, with the policy's excluded hosts never chosen; `gate-run --host` runs a command there (#1139).
- `omnigent_agent.py` reads the placement, lead autocompact, role tools and cloud worker from loop.md's `## Loop settings` block through the gatekeeper package's loader (a block with that package or PyYAML absent fails the start, naming why), and from the old lines as before where there is no block (#2830). In a `tools` block only the scalar `full` means every tool; a list names additions to the lean set, as the old comma list does, so an MCP server named `full` is forwarded by `[full, WebFetch]` as by `Worker tools: full, WebFetch` (#2830).
- omnigent-agents: the idle sweep's `owner_talked` no longer counts a scheduled run or an agent-started session as one the owner talked to (#3338). A stored message carries no origin mark, so the session's own marks decide: in a session with a `parent_session_id` or an `omnigent.scheduled_task_origin` or `omnigent.created_by_session_id` label, its opening user message (the run's prompt or the starter's brief) and every repeat of it are left out, and anything the owner typed after still counts. A Claude Code plugin's notice ("The … plugin sent a message:") is an agent's post (`agent_posted`) everywhere that rule is read.
- `omnigent_agent.py start` and `run` launch every Claude session they create with Claude Code's `denyInsteadOfPrompting`, except a `--direct` lead, so a check that would open a dialog nobody watches (such as the built-in `dangerousRemoval` check in auto mode) denies the call instead of putting a prompt in front of the owner. The permission mode is unchanged. `run`'s wait declines a prompt that still arrives, with a reason the child reads, and keeps waiting instead of failing the run (#3358).
- omnigent-agents and orchestrating-agents: a dead child is resumed in place, not replaced (#3360). `run` and `wait` resume a child that crashed (its terminal exited, `required_terminal_exited`, or its runner went away) once in place, with a revive (`retry_session`) and one continue message, as they continue a stalled cloud child once; a failed revive or a second crash fails the run. Every line that finds a dead or archived child (the archived-session note, a failed run's line, a message that did not land) names `relay --unarchive <sid> <message>` with the session's real id first, and a fresh run only once that resume fails; a setup failure before the first turn still goes to a fresh session, since it holds nothing to resume. A failed revive in `send` and `relay` says a fresh run is now the way. omnigent-agents' SKILL.md and orchestrating-agents' rules say a dead child is resumed and a follow-up pass with a new brief is a fresh run.
- No changes in this package; bumped in lockstep.

## 0.36.29 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.28 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.27 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.26 - 2026-12-02

- A loop session is labelled `omni.phase` (`lead`, `build` or `verify`, by its role file) beside `omni.role` and `omni.pr`, so per-PR spend groups by phase (#945).

## 0.36.25 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.24 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.23 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.22 - 2026-12-02

- No changes in this package; bumped in lockstep.

## 0.36.21 - 2026-12-01

- Every start takes its model and effort from `agents.yml`, never from code: the flags, then the project's `.agents/agents.yml` over the setup's `~/.agents/agents.yml`, then the harness's own config. One resolver walks the top level, the role (`lead`, `worker`, `verifier`, `helper`) and its `by_size` (a lead's issues) or `by_risk` (a worker's issues, a verifier's `check merge` rating) entry, and each start prints where its model and effort came from (`flag`, `project`, `setup`, `harness`). `verifier.route` and `verifier.fallback` move there from the values file. Removed: loop.md's `Lead model:` line, the tier tables and `tier_model()`, `DEFAULT_MODELS`, the Codex verifier's Terra-at-medium default, `$OMNIGENT_MODEL_<AGENT>`, `$OMNIGENT_EFFORT_<AGENT>`, `$OMNIGENT_SMALL_MODEL` and `$OMNIGENT_MODEL_CLAUDE_CLOUD_RUN`. (#2979).

## 0.36.20 - 2026-12-01

- Inline the role file in `<role-file>` when starting a child session on another host, not only in a cloud VM (#3099).

## 0.36.19 - 2026-12-01

- omnigent-agents: `omnigent_agent.py start`'s repeat-Codex-pass guard uses the same predicate as `cloud_verifier.py` (gatekeeper's `verifier_pass.py`, so the package now depends on gatekeeper): a quoted verdict, a read-only member's review or an untrusted account's review no longer refuses a first Codex pass (#3003)

## 0.36.18 - 2026-12-01

- `broadcast --stop` puts `loop:hold` on every PR the stopped sessions own before it relays the message, so the push and PR-create checks of engineering-hooks refuse a lead that has not read the stop yet (#2998)

## 0.36.17 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.16 - 2026-12-01

- `omnigent_agent.py agy-quota clear` lifts a recorded Antigravity quota-out (it sets `until` to 0 and keeps the banners already seen), `agy-quota show` prints each model group's `until` (UTC), and the record is kept per model group (Gemini, partner), since agy's two buckets run out separately: a Gemini start reads only the Gemini key (#3038).

## 0.36.15 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.14 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.13 - 2026-12-01

- omnigent-agents: relays, supervisor nudges, revive lines, briefs and notifications open with `[Message from session <id>]` (`[Message from Supervisor]` when no sender session is known), so the web chat shows them as message rows instead of owner turns. The prefix is added once, the line matchers (`POSTED`, `OWN_LINES`, `agent_posted`) know it, and exact-text comparisons ignore it (#3001)
- `omnigent_agent.py --verifier-route gemini` in a cloud VM that holds the agy login no longer refuses: it names the `cloud_verifier.py verify --harness gemini` pass to run in that VM, deciding it with `cloud_verifier.py`'s own `gemini_route()`. Without the login the refusal stays and names both fixes, `$AGY_OAUTH_JSON` and a host start (#3041).

## 0.36.12 - 2026-12-01

- omnigent-agents: `wait --pr N` reads PR N in the repository of the waited session's workspace, as `start` resolves it, not the current directory's, so a lead waiting from a checkout of another repo finds the worker's report comment instead of timing out; a report link to PR N in another repository is now named on stderr instead of dropped (#3223).

## 0.36.11 - 2026-12-01

- `omnigent_agent.py` reads a `Waits: card question_<id>` line (`wait-on card question_<id>` prints it) as a wait on the owner's answer to that card (#3225): while the card is open on the lead or up its manager chain, the lead's deadline is recorded instead of acted on, so the supervisor no longer flags it as stalled every interval; once the card closes, a quiet deadline acts as any other.

## 0.36.10 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.9 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.8 - 2026-12-01

- **Breaking: the lead delegation text is gone (#3181).** A top-level lead's brief no longer gains the "the owner delegated specs and merges to you" lines where the base policy set `loop.delegate: all`: `loop.delegate` and `loop.delegate_spec` no longer exist (no key names who approves any more: an approval is the label, or the record a person writes), `approve --by delegate` is gone, and nothing in a policy says a lead may settle a spec or give a merge go on its own account. A lead asks its owner on its own card and records an approver's word with `approve ...`, as `lead.md` says. Removed with it: `lead_delegation`, `far_policy_texts` and the `delegation` argument of `first_message`; `brief` prints the same body `start` sends.

## 0.36.7 - 2026-12-01

- No changes in this package; bumped in lockstep.

## 0.36.6 - 2026-11-30

- `supervise`: `queue_duty` (`cos-values.yml`, or repeatable `--queue-duty OWNER/NAME`) names the repos watched repo-wide (queue and PR stalls, red nightly, `approved:spec` with no build, unowned dequeues, `queue-flake`, `queue-rejects`); any other repo a lead works in raises only the stalls and dequeues of PRs that setup's leads own. **Unset keeps today's behaviour** (every watched repo has duty), so an existing setup goes quiet only once it sets the list (#3180).

## 0.36.5 - 2026-11-30

- `omnigent_agent.py`: `start` and `run` accept repeatable `--mcp-registry-service NAME` flags and comma-separated `OMNIGENT_MCP_REGISTRY_SERVICES`, merging and deduplicating them into `POST /v1/sessions` `mcp_registry_services` when non-empty (#3203).

## 0.36.4 - 2026-11-30

- `supervise`: wake the coordinator once per open `approved:spec` issue in watched repos when it has no linked open PR and no active non-direct lead, and wake once per idle stretch when a `direct` session sits idle for `direct_idle_minutes` (default `10`, configurable via `cos-values.yml` or `--direct-idle-minutes`) (#3195).

## 0.36.3 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.2 - 2026-11-30

- No changes in this package; bumped in lockstep.

## 0.36.1 - 2026-11-30

- `omnigent_agent.py`: `direct` is now explicit only (`start --top-level --direct` or `direct <session>`); an owner message in a followed lead records `owner_at` and suppresses duplicate relay for that single turn without silencing subsequent `[owner]` or `DONE` events (#3175).

## 0.36.0 - 2026-11-30

- `omnigent_agent.py`: `start` and `run` place a lead, a session given the new `--needs <tag>...`, and a no-`--host` start in a repo whose policy sets `land.needs` by `gatekeeper.py match-hosts --json`: a host session stays when this host matches, else goes to the online matching host with the most memory, a cloud agent needs its cloud route among the matches, an explicit `--host` must match, and where none matches or all matching hosts are offline it fails before any session exists, naming the unmet tags (#3133).

## 0.1.47 - 2026-11-30

- `omnigent_agent.py`: verifier starts read ordered routes and switched-off routes from `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host` (`verifier_routes`, `verifier_routes_off`), record routes unavailable in `${XDG_CACHE_HOME:-~/.cache}/engineering-loop/verifier-routes.json` on usage-limit or login refusals until the provider's reset time (reusing them automatically afterward), skip off and unavailable routes on the next start, and write `<report>.routes` for the verdict (#3132).

## 0.1.46 - 2026-11-29

- `omnigent_agent.py`: `pr_stall` reads the newest `Waiting: <what> until <ISO-8601 UTC time>` line on a PR comment or review, holding the PR quiet while the time is in the future and reporting `a declared wait expired: <what>` once expired past the threshold (#3126).

## 0.1.45 - 2026-11-29

- `omnigent_agent.py`: recognize `agy-cloud` (`acp:agy-cloud`) as a cloud agent alongside `claude-cloud`, skipping Claude-specific `.claude/settings.local.json` and `~/.claude.json` trust checks (#3139).

## 0.1.44 - 2026-11-28

- `omnigent_agent.py`: a remote verifier start with bare `--pr N` resolves the PR head from the remote workspace's origin repository (or refuses before starting, naming `--pr owner/repo#N`) instead of asking the launcher's cwd repository (#3036).

## 0.1.43 - 2026-11-28

- `omnigent_agent.py` enforces per-host-role `agy` start rules via `hosts.orchestration`: worker hosts allow `agy` and verifier starts under the existing load, memory, and `max_sessions` guards, while the orchestration host refuses verifiers and allows `agy` only for the manager role (#3091).

## 0.1.42 - 2026-11-28

- Raise the `epic-` burst host `max_sessions` cap from 8 to 12 (#3081).

## 0.1.41 - 2026-11-28

- A burst box's `max_sessions` counts only sessions with a turn running or queued, so finished idle sessions no longer hold a slot, and the `epic-` row's `max_sessions` is 8 (#3048)

## 0.1.40 - 2026-11-28

- A `run`, `send` or `wait` with `--notify` on a child Omnigent already wakes the lead for no longer sends its own line when the child asks a question (exit 3), so the lead wakes once for that turn end, not twice (#1150).

## 0.1.39 - 2026-11-28

- `omnigent_agent.py`: an open question card that names a PR (`#<n>`, `<owner>/<repo>#<n>` or its URL), held by a followed session or the notify manager, counts as that PR's stall blocker, so `pr-stall` raises no event until the card closes; the `unasked` check reuses the same lookup, repository-qualified. Cards are found through the session listing's `pending_elicitations_count`, with no timed reads (#2954, #2970).

## 0.1.38 - 2026-11-28

- `start` resolves a name held by identical copies to the highest `version` first, then the newest `created_at`, so `claude-cloud` no longer lands on an older definition that refuses `bypassPermissions` (#2917).

## 0.1.37 - 2026-11-28

- `omnigent_agent.py`: the `--registry` file is written atomically (a temp file beside it, then `os.replace`) under a lock on a sidecar `<registry>.lock` file, so parallel `send`/`run` processes no longer leave it truncated and stop child notifications (#2406).

## 0.1.36 - 2026-11-28

- omnigent-agents: an Antigravity session whose turn ends on the "Individual quota reached ... Resets in 129h55m" banner, reported by the harness as an error item, fails the wait with the reset time in the error, and `--verifier-route gemini` is refused while that recorded quota-out is in force, naming the reset time and the Codex route. The banner shows only in agy's terminal pane, so an agy session with no assistant item five minutes after its brief is read at its own pane through `$OMNIGENT_AGY_PANE_CMD` (unset: nothing is read and the silence is said once on stderr). A pane banner counts only with its Error ID, only if it appeared after the wait attached, keeps its first reset, and is ignored once that has passed (#2919).

## 0.1.35 - 2026-11-27

- omnigent-agents: `claude-cloud-run` runs a detached HEAD on the remote branch that contains it (`--pr N` names it, else the single match) instead of exiting 125, so a host verifier's worktree can use it; verifier.md says exit 125 means take the host fallback, not ask (#2918).

## 0.1.34 - 2026-11-27

- A Codex verifier `start` with no model or effort runs Terra at medium effort, and one on a PR head that already has a Codex pass is refused, naming that pass (#2870).

## 0.1.33 - 2026-11-27

- `start` writes a lead's `AGENT_SIGNATURE` as `<signature> · Session: <link>`, so the line it copies into its PR's `Impl:` names its session (#2825).

## 0.1.32 - 2026-11-27

- `supervise --console` stops posting the owner's own conversations to the chief of staff: a followed session the owner writes in is marked `direct` once (`direct <session> --off` holds until a newer owner message), `[Message from session` counts as a session's post (so `reap` no longer reads it as the owner talking), and an approval prompt or a card open past 4 h is recorded, not posted, unless a `- **Steward mode` bullet in the standing decisions holds `**ON` (#2824).

## 0.1.31 - 2026-11-27

- `reap` releases a session whose PR label names an issue once that issue is closed: `pr_hold()` reads the issues endpoint, which answers for issues and PRs alike, instead of `gh pr view`, which fails on an issue number and so kept the session for good. An open issue or PR and a failed read still hold it (#2823).

## 0.1.30 - 2026-11-27

- A verifier's `Verifier:` line names the effort it ran at on every route: the start's `--effort`, else the effort in the model's name (agy's `gemini-4-hydrogen-medium`), else the harness's own config (Codex's `model_reasoning_effort`, Claude Code's `effortLevel`). A verifier start whose effort can't be resolved is refused, naming the harness and where it looked. The `SKILL.md` Antigravity paragraph names the model the Gemini verifiers run (#2838).

## 0.1.29 - 2026-11-27

- A start on a host that bridges cloud sessions no longer counts them toward the host's `max_sessions`: the session list reports their harness as `acp`, so they are now recognised by their agent's harness (#2845).

## 0.1.28 - 2026-11-27

- A verifier start with no `--verifier-route` or `--model` takes the route and model from the setup's values file (`verifier:`, read from `$COS_VALUES` or `cos-values.yml` in the current folder) and prints what it chose; the flags and `$OMNIGENT_VERIFIER_ROUTE` still override it, and with no setting Codex stays the default (#2840).

## 0.1.27 - 2026-11-27

- Land's reap deletes the `claude/…` branches a PR's worker sessions pushed (each session record's `git_branch`), keeping a branch that is an open PR's head or whose worker is still running; a refused delete is said, never an error. The gate signal of `wait-for --until gate` reads `refs/loop/gate/` records first, then `loop-gate/` branches (#2821).

## 0.1.26 - 2026-11-27

- omnigent-agents: `reap --force` finishes a session whose runner has gone away: when the `interrupt` is not queued and the session stays running, `Omnigent.interrupt` sends the server's `stop_session` event, so `start-lead` no longer refuses a new verifier on that PR (#2808).

## 0.1.25 - 2026-11-27

- omnigent-telemetry: the report reads `GET /v1/usage/telemetry` and `GET /v1/usage` `sessions[].child_usage[]` instead of Postgres: no SQL, no database credentials, `--db-container` is gone and `--max-sessions` is new; sections the server truncated print as gaps, not zeros, and child usage shows beside its parent session without joining any cost (#2805).

## 0.1.24 - 2026-11-27

- omnigent-agents: `reap --merged --pr N` (started by `land`) spares its caller and every session whose `omni.role` is a lead or manager, and still finishes the PR's workers and role-less children (#2794).

## 0.1.23 - 2026-11-26

- omnigent-agents: `start` passes a model unchecked when the host answers its model-options call with HTTP 501 (a current Omnigent host on an ACP harness such as `claude-cloud`), as it did for the older "unsupported for harness" text (#2797).

## 0.1.22 - 2026-11-26

- omnigent-telemetry: `--split-tool` / `--split-label` (or `--values`) compare two sides of sessions by the same metrics, overall and by role; cloud sessions get their own table with their children's usage; Gemini sessions with tokens and no cost show "no price" instead of $0 (#2775).

## 0.1.21 - 2026-11-26

- omnigent-agents: `supervise --install` run from a developer checkout of the pack refuses and names the installed copy to run it from, instead of writing a service that runs that checkout for ever (#2761)

## 0.1.20 - 2026-11-26

- omnigent-agents: an idle session whose `Waits:` names its supervisor is recorded with no event while the owner has an open question card on that supervisor or up its parent chain, since the wait is on the owner's answer; with no open card the wait is still acted on (#2755).

## 0.1.19 - 2026-11-26

- omnigent-agents: `claude-cloud-run` takes the forge's remote from the branch's upstream (else the policy's `forge_remote`, else `origin`) as the gatekeeper does, so a worktree tracking a fork starts its cloud session on the fork's repo; its launch dir sits beside the worktree it serves; the folder-trust check accepts a folder whose parent is trusted; and a `--reference`/`--shared` clone is refused before any session is created (#2710).

## 0.1.18 - 2026-11-26

- omnigent: a lead whose `USER NEEDED` line names a `question_<id>` card that is open on its parent no longer draws the supervisor's "no question card open" event; once the card is answered the usual events resume (#2145).

## 0.1.17 - 2026-11-26

- omnigent: a `--pr` cloud worker started with a supervise registry now gets a followed line, so its supervisor tells its end from its last message and never nudges it toward a host report path (#2718).

## 0.1.16 - 2026-11-26

- `supervise` watches the Omnigent login of its server (#2119): once an hour it runs `omnigent login-status <server> --live` (exit 1 ends soon, 2 cannot renew) and reads `host_auth_rejected.json` in the host data dir, and raises one USER NEEDED event naming `omnigent login <server>` per change of state, noting the return to ok once; a missing or older `omnigent` is logged once and never alerts. Needs omnigent#698; lands after it.
omnigent-agents: the brief sent to every cloud child and the `claude-cloud-run` and `Placement:` text point to engineering-loop's "Where work runs" (renamed from "Where heavy steps run", #2469); the placement rule itself is unchanged.
- omnigent-agents: finds the gatekeeper's script in the installed copy of the pack, never a developer checkout: a checkout (a git tree holding the marketplace file) is searched only where `AGENT_SKILLS_CHECKOUT` is set, as the pack's own tests set it (#2485).
omnigent-agents: the supervisor finds a dequeued PR's lead from the PR's `Owner: <session link>` record, and for a record naming a session its server does not list prints one `owned elsewhere` line and raises no event; a PR with no record is found as before (#2496).
omnigent-agents: a Mergify dequeue over failing checks leaves a `Queue failure` record on its PR (checks with job links, failing tests) from the new `queue-failure` workflow, and the supervisor's dequeue message reads the same `queue_failure.py` (#2497).
omnigent-agents: `wait-on pr <n> --story <m>` records the blocker as GitHub's own "blocked by" link of issue `<m>` and refuses one it cannot watch; the supervisor tells the waiting lead once, "you can queue now", when it closes or merges (#2499).
- omnigent-agents: a PR's `Waiting on:` record past its `Deadline:` with no clearing record raises one `wait-due` event to the owner session its `Owner:` record names, and for another agent tree's session an `owned elsewhere` line and no event; a repo with no such record is unchanged (#2501).
omnigent-agents: `wait-for`'s stall limit for a gate run (a log showing the gate lock) is the project's `timeouts.run`, not 300 s; `claude-cloud-run` prints a `still running` line every minute; a `stalled:` outcome names `--stall` (#2510).
- omnigent: the pack's own CI finds its scripts in the checkout it runs in: a checkout counts when it is the `GITHUB_WORKSPACE` of the job running there, so main's push run, the nightly and the tag check run `nightly.py moved` again (#2560).
gatekeeper: the deny list (`LOOP_DENY_LIST`) lets an Omnigent session link (`<scheme>://<host>[:port]/c/<32 hex id>`) through, so a listed host name inside one no longer refuses a post, and still refuses the same name anywhere else; `gatekeeper.py`, engineering-loop's `nightly.py` and `omnigent_agent.py` now share the one check in `scripts/denylist.py`, and engineering-loop's public-repo rule says session links may be posted (#2571).
- omnigent-agents: a cloud worker's report prompt and SKILL.md no longer ban session links; they ban a host or path outside a full Omnigent session link (#2571).
- omnigent-agents: `--verifier-route gemini` from a cloud VM is refused at once, saying the verifier must be started by the coordinator on a host with an Omnigent server route; engineering-loop's lead.md says a cloud lead asks its coordinator for it (#2572).
- omnigent-agents: a `run` or `start` with `--pr` that reads as a verifier's (`--same-family`, or a title or report named for a verifier) but has no `--role` verifier.md is refused, so a fallback verifier cannot skip the report format `record verdict` reads (#2573).
- omnigent-agents: a verifier's verdict is recorded the same way on every route: `run --pr N` and `wait --verdict --record-pr N` post the collected report through the gatekeeper's `record verdict`, and a failed record ends on a `record verdict BLOCKED:` line in the report and on stderr, exit 1 (#2575).
- omnigent-agents: `send` returns once the message is accepted (delivered, or queued behind the session's current step), with a delivery line and exit 0, instead of waiting past a caller's timeout for the report; `send --wait` (implied by `--notify` and `--verdict`) waits for the report as before (#2578).
- `start --top-level` puts the lead's own session link on a `OMNIGENT_SESSION_LINK=<server>/c/<id>` line right after `AGENT_SIGNATURE=` (the id exists only once the session does), and the lead preamble tells it to give `approvals.py check build` and `claim` that variable, so a cloud lead's claim records its session (#2583).
- omnigent-agents: the cloud child's brief and the supervisor nudges tell it to wait in the foreground with `wait-for --budget 570`, since a finished background task does not wake a claude-cloud session (#2593).
- omnigent-agents: a cloud lead's brief says its manager runs the verifier and that it ends its turn with `READY FOR VERIFIER: PR #<n> head <sha>`; the lead role text no longer has a cloud lead start a verifier (#2610).
- omnigent-agents, engineering-loop: the cloud brief and lead.md say a detached run wakes a claude-cloud session never, though a tracked background task has (probe, #2611); a cloud lead waits in the foreground and ends its turn only once its run has ended, pinned by tests on the lead brief and on lead.md (#2611).
- omnigent-agents: a merge-queue dequeue never goes to a PR's verifier (a followed verifier carrying the PR label was picked before the lead), and a dequeue for a head replaced by a later push goes to no session (#2614).
omnigent-agents: the supervisor routes a lead's `STILL WORKING` on the verifier to its manager at once when no verifier session labelled with that PR is running (`lead gated #N <head>, no verifier running: start one`); a running verifier on the PR still holds the wait. The registry records a verifier's PR, not its head, so the PR label alone decides (#2618).
- omnigent-agents: the supervisor reads a `STILL WORKING` that names a poll or sleep loop of its own as a wait nothing wakes the lead for, so it is nudged, then handed to the manager; a turn end in any wording that names no `Waits:` line and no followed child is flagged to the manager once the deadline passes (`DEADLINE_SECONDS`), and a `Waits:` line naming a live session holds it; tests pin both (#2623).
omnigent-agents: the supervisor reads `STILL WORKING` as a lead's state only where it opens a line, one helper for every reader, and routes a turn that ends on `READY FOR VERIFIER` or `Handback:` as a hand-back whatever it quotes (#2629).
- omnigent-agents: `supervise` raises no dequeue for a conflict once the PR reads mergeable, and a head pushed after a dequeue that names no queue time drops it too (#2646).
- the supervisor sets an issue's `Session` field from the `Session:` line of its claim record when the field is empty or differs (the poll's comment read, one REST read per such issue, gatekeeper's `issue_field` and `set_issue_field`), so a cloud lead's claim, which cannot call GraphQL, still gets the field in every repo of the account (#2677).

## 0.1.15 - 2026-11-25

- omnigent-agents: `omnigent_agent.py sweep` archives each session idle over a day through `finish_delivered`, keeping running sessions, open cards, background work, managers and a keep-list file, and prints one multiSelect owner card (`CARD:`) for the sessions the owner talked to, "Archive all" recommended (#1580).
- omnigent-agents: `start --cloud-env <name>` runs one cloud start in the named environment instead of the project's, from a launch dir pinned to it; an unknown name, another workspace, a host agent or another host is refused before any session exists, the unknown name listing the environments on the login (#2246).
- omnigent-agents: a supervisor started by its `--install` service logs, as its first line, that a kill restarts it, with the exact stop and restart commands for its platform; SKILL.md says to stop the service to pause it and restart it to pick up new code (#2350)
- omnigent-agents: `send` unarchives an archived session the supervisor registry lists, then delivers and waits for its report; an unlisted one is still refused, and `send --unarchive` forces it, as `relay` does (#2420)
- omnigent-agents: the stall sweep treats a `loop:queued` PR with any queue check run still `in_progress` as held by the queue, whichever run started last, so a PR in a live Mergify batch is no longer reported stalled (#2428)

## 0.1.14 - 2026-11-24

- `omnigent_agent.py supervise`: a merge-queue dequeue reaches the lead that owns the PR when the lead lands several or took the PR over. A lead's `omni.pr` label may hold several PRs, comma-joined (new `omnigent_agent.py own-pr <owner/name#N>` adds one); every reader of the label takes the list. A followed lead whose report head names `<repo>#<n>` or the PR's URL is the fallback, used only when exactly one lead matches: a label owner wins, and a tie goes to the coordinator naming both leads. `own-pr` takes several refs and writes once, checking only their format, so a mistyped PR number holds the session in `reap` (#2161).
- `omnigent_agent.py supervise`: a PR carrying `loop:hold` raises no `pr-stall` and no `dequeued` event for a manager to fix, until the label comes off (#2316).
- operating-omnigent: the "Restart server" row says running turns keep going through a restart, as observed, not that it interrupts mid-turn work (#2389)

## 0.1.13 - 2026-11-24

- `omnigent_agent.py start` and `run` write the registry line when the session is created, before its brief is sent, so a slow cold start can no longer pass the 60 s adoption grace and be followed by a second supervisor; and a non-numeric `created_at` skips that one session in the console's adoption sweep instead of ending the sweep (#2319).
- `omnigent_agent.py`: `rest_pages` stops on a page that repeats the one before and at 50 pages, so an endpoint that ignores `page=` (`git/matching-refs`, once a repo holds 100 loop refs) no longer loops forever and spends the REST quota (#2343).

## 0.1.12 - 2026-11-24

- `omnigent_agent.py supervise`: a followed coordinator (a manager with its own leads registry) whose turn ends on a `DONE` with no result on its line no longer wakes the notified session; the leads waiting on it are still told, and it stays followed (#2309).
- `omnigent_agent.py supervise`: the chief of staff console adopts no lead younger than 60 seconds, so a launcher that writes its lead to another registry is not followed twice, nor reported as a lead on no registry (#2313).

## 0.1.11 - 2026-11-24

- `start --verifier-route claude` accepts any `--model`, the author's own included, and no longer needs `--author-model`; the session is still marked same-family. A fresh session given only the code and the spec is what makes a verifier independent, so the same-model refusal only pushed verifiers onto models nobody chose (#2297).

## 0.1.10 - 2026-11-24

- `wait`, and with it `run` and `claude-cloud-run`, reads a claude-cloud child idle on its own background run as working: it finds the run in the session's history (Omnigent's record shows no cloud task), sends a check-in every 5 minutes instead of a nudge, and fails only at `--timeout`, naming the run. A `STILL WORKING` ending naming that run is no report, and a reply sharing the bridge's opening `cloud session:` line is still read (#959).

## 0.1.9 - 2026-11-24

- The supervisor reads a registered PR wait through ETag reads (the pull, its check runs and its combined status), so a poll of an unchanged PR answers 304 and spends no quota, and a restart's backfill reads each PR once however many waits name it. Part of #2068.
- `omnigent_agent.py supervise` wakes the notified session only for turn ends it must act on: a `DONE` whose result the lead sent to that session (a send carrying the result's first line) or whose session it already archived is told to the leads waiting on it but queues no `act` line, a turn end showing only progress or a named wait stays recorded, and the "no progress (quota)" line is said once until GitHub's quota resets (#2090).
- `wait-until` refuses a command that polls one PR through `gh` (exit 2) and names `wait-for --pr <n>`, whose ETag reads spend no quota while the PR doesn't move (#2115).
- `supervise` reads a turn's ending as its first line that opens with `DONE`, `USER NEEDED`, `PARKED` or `STILL WORKING` (`USER NEEDED` anywhere still wins), so a manager's status block that opens `STILL WORKING` and lists a `DONE:` section no longer routes as a delivered `done`; a new `Waits: own supervisor` footer (`wait-on own`) says a manager's own supervisor wakes it, and routes `record` (#2135).
- `omnigent-agents start` on `claude-cloud` now sends no permission mode unless `--permission-mode` names one, so update the Omnigent server to one with agent default modes first; the client-side "start refused … bypassPermissions" message is gone (#2148).
- `supervise` raises one `deadline` per declared wait: a wait that names sessions is keyed by its text and the sessions it names, so a reply that restates it starts no new chain, a changed wait does, and a wait still stuck after 4x `DEADLINE_SECONDS` fires once more. No `deadline` while every session the wait names ended its turn `PARKED`; its news line still tells the waiter (#2150).
- `supervise` routes a `USER NEEDED` turn end with no card open (`unasked`) to its manager as `act`, never to the owner and without the small model: the manager asks on its own card a question that spans projects, or sends the lead to its card. The lead preamble tells a lead to ask on its own card (#2170).
- `supervise` says a lead's question card still unanswered 4 hours after it first saw it (`CARD_REMIND_SECONDS`) to the lead's manager once, as a `card-waiting` event routed `act`, so a manager the owner told to act in their name can answer it; a lead the owner drives directly records it (#2170).
- The `loop.delegate: all` lead brief no longer says never to run `approve spec`: once the owner approves on the lead's own card, the lead records it with `--by owner`, as lead.md step 1 says (#2170).
- The chief of staff's console adopts a live top-level lead that no registry holds: it writes the lead a `follow` line and posts one `adopted` event, so a lead started without a registry no longer stalls unseen. `start --top-level --role lead` with no registry now exits 2 before any session exists (#2181).

## 0.1.8 - 2026-11-23

- The supervisor no longer reports a PR the merge queue holds as stalled. A `check stalled` line is checked against the PR's live state before it goes out, and dropped when the PR merged, closed, moved to a new head or is held by the queue since the sweep read it, which may be 15 minutes earlier. A PR carrying `loop:queued` whose queue check on its head is still running is waiting, not a `pr-stall`, however long the queue takes (#2100).

## 0.1.7 - 2026-11-23

- omnigent-agents: `send` and `relay` take `--expires <minutes>` (default 30, 0 = never) and tag their message with that expiry and the sending session, so one still queued behind a busy turn after its sender is gone is dropped instead of landing out of context (#909).
- `claude-cloud-env <checkout>` checks the environment the checkout pins (`.claude/settings.local.json`'s `remote.defaultEnvironmentId`, else its main checkout's) before it makes or updates one: a pinned environment named otherwise than loop.md's `Cloud worker: …, env <name>` (else the definition's name, else the repository's) fails naming both, as does a pin the login has no environment for, where it used to create a second, empty environment named after the repository beside the pinned one (#2078).

## 0.1.6 - 2026-11-23

- An archive (`PATCH /v1/sessions/<id>`) waits up to `ARCHIVE_SECONDS` (120 s) rather than the 30 s every other call gets, since a claude-cloud session's archive returns only once its bridge has archived the claude.ai session, which ends the VM and can take about 65 s; a slow archive was reported as `finish failed` (#2060).

## 0.1.5 - 2026-11-23

- omnigent-agents: `--role` takes `lead`, `worker` or `verifier` as well as a file path, naming the pack's engineering-loop role file, so a cloud child needs no role file in its launch dir (#1868).
- `start --top-level --host <other>` takes the report as that host's absolute path with `--pr` too, as without it: a relative one is refused and an absolute one is no longer created or resolved here, which failed with `PermissionError` when this host could not make that folder. `brief` does the same, and `wait --pr` on a session on another host writes the PR comment to `tmp/loop/<name>` here, where `send --pr` reads it as the report before (#2028).
- A cloud worker, verifier or gate child (`acp:claude-cloud`) whose result `run`, `wait` or the supervisor took is archived even while background tasks still run in its VM, since those pollers keep spending the account's GitHub quota; its line names how many ended with it. A lead, a manager, a top-level session with no role, a `--keep` child, an open card or prompt, a blind `reap` and every host session keep today's holds (#2052).

## 0.1.4 - 2026-11-23

- omnigent-agents: every cloud session's preamble installs gh-quota's logging gh shim from the pack clone and ends its report with its `gh_quota.py counts` and a count of its `curl` calls to `api.github.com`, since its log stays in the VM (#1994).
- omnigent-agents: `wait-for` and `supervise` resume up to 3 minutes after a GitHub rate-limit reset at random, so every poller that waited on one reset does not resume in its first second (#2000).

## 0.1.3 - 2026-11-23

- orchestrating-agents: `supervise --registry` runs the gatekeeper's `check stalled` at most once an hour for each repo its followed leads work in, detached from its poll, and says each stalled PR once per head as a `stalled` event, which `--console` routes to the chief of staff; a sweep that judged none of a repo's PRs is said once too (#1746).
- omnigent-agents: `supervise --registry` watches every open, non-draft PR of the repos it follows (and each `--stall-repo`) and wakes the manager with one `pr-stall` act event when a PR has had no push, verdict, go or merge-queue step for `--stall-minutes` (default 60), naming its blocker: a red required check, a conflict, a verdict without a go, a card waiting. It replaces the per-lead verdict-stall wake, which is now one blocker of this check (#1819).
- omnigent-agents: `start claude-cloud --host` on a bridge whose `~/.claude.json` is over 64 KB (the host files API answers 413) prints a warning that folder trust was not checked and goes ahead, instead of refusing (#1870).
- omnigent-agents: `relay` and `send` check a message for an off-request issue only when it names one: a message that names no issue reads nothing from Omnigent, so it no longer costs a session read and the follow-up path `test_a_failed_line_is_no_report_to_the_supervisor_a_start_a_follow_up_or_a_rerun` covers passes again (#1892).
- omnigent-agents: `start --host <remote> --workspace <path> --pr N` reads the workspace's `origin` through the host file API to name the PR's repository, and refuses with `--pr owner/repo#N` when it cannot, instead of labelling the current directory's repository (#1902).
- omnigent-agents: `omnigent_agent.py wait-for --pr` and the supervisor's required-check read spend no GitHub quota on a round where nothing they read changed: every REST read carries its last ETag (a 304 is free), and `--until checks|merged|closed` decides from those REST answers alone, with no GraphQL read (#1984).
- omnigent-agents: a cloud child's brief says where the pack's scripts come from: a clone of the pack's latest release tag, resolved in the VM with `git ls-remote` (no API quota), or the tag the brief pins with a `Pack: engineering-vX.Y.Z` line, never the checkout's vendored copy, whose pin may be releases old (#1987).

## 0.1.2 - 2026-11-22

- omnigent-agents: the cloud brief waits on a run with one tracked `wait-for --budget <the run's expected length>` instead of a `--budget 480` loop, and `wait-for --budget`'s help says its default is for a foreground call (#1790).
- omnigent-agents: `supervise --console` wakes a followed lead quiet an hour whose PR has a verdict on its current head over an hour old with no push or go since, with one `news` line per PR and head naming the step it owes (#1802).
- omnigent-agents: `start` refuses a second worker or verifier of a PR while one with the same role and PR runs, and `reap --force <id>` stops and finishes that running one, its open PR included (#1806).
- omnigent-agents: `relay` and `send` to a lead print a warning, and still deliver, when the message names an issue outside the lead's request, its epic or the epic's sub-issues (#1830).

## 0.1.1 - 2026-11-22

- orchestrating-agents: a session whose result is taken is archived at one shared point, `finish_delivered`: `run`, `wait`, `reap`, the supervisor's relay of a child's `DONE` report or failure and of a followed lead's `DONE` all call it, and a kept session (`--keep`, an open card, a PR hold, background work) stays open; `start --keep` labels a session so the supervisor leaves it open; a run that ended failed, cancelled or errored is finished too, a stale `omnigent.keep` label holds nothing, and archiving a parent finishes its idle children (#1579).
- omnigent-agents: `supervise --console` acts on a `STILL WORKING` that nothing wakes or that hands work back (#1753). A wait on a process the harness does not track ("waiting on pid 4242", "its pid is 4242", a pid file or a log or output file, with no `--notify`, `LOOP_NOTIFY`, child, CI or `Waits:` line), or in a cloud session on a background subagent, gets one nudge (`LEAD_UNTRACKED`) saying why nothing wakes it and how to wait instead, then act if the lead ends that way again; it used to record the turn as a named wait and leave the lead idle until the no-progress deadline. A hand-back, a `Handback: #<n> <what>` line or prose such as `#12 READY` or `#12 ... is yours`, goes to the session it notifies at once.
- omnigent-agents: `ssh` runs only short read-only checks and setup steps (#1754).
- omnigent-agents: a cloud worker's preamble no longer tells it to leave the session link out of its commit messages (#1764).
- omnigent-agents: Host steps over SSH points to orchestrating-agents' rule *Host work* instead of repeating it (#1765).
- omnigent-agents: a follow-up run updates a PR branch by a merge of the base, not a rebase (#1768).

## 0.1.0 - 2026-11-22

- omnigent: the first release, split out of `engineering`. It holds `omnigent-agents` (the Omnigent backend, formerly orchestrating-agents' `backends/omnigent.md`, and its driver `scripts/omnigent_agent.py`), `operating-omnigent` and `omnigent-telemetry`, with the cloud launcher `claude_cloud.py` and its client `claude_environments.py`, which `orchestrating-agents` held. It gains its `engineering` dependency when `engineering` drops its dependency on `omnigent` (#615).
- The full test suite is green again after 0.34.1: the remote-loop fake answers `GET /v1/hosts`, the cloud-floor start pins its launch dir, the picked-host start writes its report under a local folder, and the installed-pack settings test skips a setting the pinned release predates (#1701).
