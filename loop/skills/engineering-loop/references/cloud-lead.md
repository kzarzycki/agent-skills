# Cloud leads

## Cloud lead

1. **Who you are.** You are a cloud lead when `sys_session_get_info` on your own session
   names agent `claude-cloud`, or `/root/.ccr/README.md` exists. The host rules in this file
   (`claude-cloud-run`, `LOOP_HOST_RUN`, `supervise`, `watch`, `--notify`, `LOOP_NOTIFY`, detached
   host runs, `ssh`) don't apply to you: the VM can't reach the Omnigent server over HTTP, and
   nothing it starts outlives the VM.
2. **Starting a worker.** Pass the body that `omnigent_agent.py brief <brief> <report>
   --cloud --pr <n>` prints as `sys_session_create`'s `message`. Leave out `--role` and name
   the role file by its repo path in the brief, since the child's clone has it: `--role`
   inlines the file, which goes over the 8,000-character limit on a child's first message
   (worker.md alone is longer), until `brief` names repo files by path (#1604). Set `agent_id`
   to the `claude-cloud` id from your own `sys_session_get_info`, since `sys_agent_list`
   doesn't show it under `builtins`. Set `placement: child` with your own `agent_id`, since the server refuses `same_host`. Set `permission_mode: auto`: the server refuses an approval-skipping mode for a
   session another session creates, and `auto` runs edits and Bash with no prompt. Set
   `model` to the worker's from agents.yml (the call fails without one). Set `labels` to `{"omni.role": "worker"}`, so
   the dashboard and `AGENT_ROLE` know its role. The child gets the agent's default
   cloud environment, since no MCP call pins one. Give each child a title unique to its PR and
   role, and record it in `## Lead state` (5). Finish a child with
   `sys_session_update(archived: true)` (`sys_session_close` works on a child too). The worker
   pushes to its own session branch, never one you name, so take the branch and head from its
   report and open or retarget the PR from there.
3. **The verifier.** You start none: when the PR is ready for review you end the turn with
   `READY FOR VERIFIER: PR #<n> head <sha>`, and the manager that started you runs it and sends
   the verdict back, which you post (step 7). It runs in the kept worker's VM (references/cloud-worker.md,
   *Verifier in the worker's VM*): the manager sends the worker the `loop.py brief` text
   with `sys_session_message`, asking it to run `cloud_verifier.py verify` detached and end with
   the comment URL. `seed` and the Codex Cloud thread route are host-only. With no usable Codex
   login in the VM (exit 2) the pass runs as `verify --harness claude`, and the verdict says it
   is same-family, so the owner can weigh it; where Codex has no quota, step 7's Gemini route
   (`--harness gemini`, on agy) comes first.
4. **Waiting.** After you start or send to a child, end the turn with `STILL WORKING` and a
   `Waits: session <id>` or `Waits: #<pr>` line, which the supervisor reads. Resume on the
   supervisor's news of the session or PR that line names, or a sub-agent's `finished` notice:
   a child's end posts no `finished` notice into you, and nothing in the VM can watch it.
   Don't poll, since each check re-reads your whole context. A wait that has to block inside a
   turn is a foreground `omnigent_agent.py wait-for --pr <n> --until gate|verdict --budget 570`,
   which reads only REST, so it runs in the VM; a detached run's end wakes no cloud session, so
   never end a turn on one. This replaces *Waiting* above for you.
5. **State lives on GitHub, not in the VM.** A later turn may get a fresh VM with a fresh
   clone. Approvals (statuses, reviews, labels) and `local-ci` record branches are already on
   GitHub. Your own notes go in one PR comment headed `## Lead state`, which you edit in
   place: each child by its session title (such as `<issue> worker`), with what the host
   registry line would hold (its role, report and briefs), the pass count, and the head of the
   last verdict. Never write a session id there: nothing on GitHub names a session, and a
   public repo publishes it. Find a child's id again with `sys_session_list` by its title and
   `created_by_session_id`. At every turn's start, read the comment and `git fetch` before you
   act. `.git/approvals` (the land lock's local copy, `cloud-gate.json`, caches) is rebuilt by
   the scripts and is never a record.
6. **Gate and landing.** Where the project's CI has a required check, that check green on the
   head is the per-head gate (#1597), so you start no `local-ci --record` session for it.
   `approvals.py approve merge …` and `land` run in the VM, since both read
   REST, on a base that requires the merge queue or has no `land` section (no `land.needs`, the
   default). A project whose `land.needs` names a tag a cloud session doesn't offer (`net:forge-direct`, the
   merge write its proxy refuses, unless the host config's `cloud.<kind>.offers` grants it), or a signed squash
   without `signing_key_env`, can't land from a cloud lead: report the head SHA and the reason, ending
   `USER NEEDED`. You are not placed by hand: `omnigent_agent.py start` and `run` place a lead by `land.needs`
   (`gatekeeper.py match-hosts`, omnigent-agents), so `land` is refused for placement only on a manual or
   misrouted run; a repo declares what a step needs, never a host.
7. **The record, and telling the parent.** Your report never reaches a host disk, so a
   supervisor that follows a report path misses it. Whenever a turn ends with a question for
   the parent, a head SHA for the go, `USER NEEDED` or `DONE`, also send that same text to the
   parent session. Its id is in your brief, else the `created_by_session_id` in your own
   `sys_session_get_info`. Use `sys_session_send` for a parent you are a sub-agent of, else
   `sys_session_message`, since `sys_session_send` reaches only your own children. The parent
   learns of the result from that message. The PR's comments (worker report, verdict,
   `## Lead state`, `Landed`) stay the durable copy.
