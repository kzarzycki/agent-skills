# Approvals and merge

## Policy keys and levels

gatekeeper.md's policy (SKILL.md, Settings) holds:

- `spec.auto`, a list, approves by policy, with no record or label, the spec of each
  kind it names: `bug`, a `kind:bug`; `follow-up`, an issue whose body has a `Found while
  #<n>` line (a follow-up an agent raised, SKILL.md, Triage); `sub-issue`, a native sub-issue of an
  epic the owner approved (their current record and `approved:spec`), opened by an account
  with write access to the repo. Any other spec, a new epic for one, needs the owner's
  approval; without `auto`, or with `false` or an empty list, every spec does.
- A `paths` term in the `spec.auto` list (`- paths: [mise.toml, docs/agents/**]`), globs
  matched as a rule's `paths` are, approves by policy the spec of an issue labelled
  `spec:paths`, which the lead adds when the spec's change stays inside them, such as the
  project's own tooling. The label is the claim, since the gate can't read where a change
  lands from the spec; `check build` and `check merge` judge it on every path the PR touches
  (before the PR, the branch's files so far). It approves only while every path matches a
  glob, a renamed or copied file's old name as well as its new one, so a move across the
  boundary either way voids it; GitHub gives every file and old name; neither the issue nor
  the PR carries `risk:high` and the `risk` rule doesn't hold, its `verifier` term included
  once a review is read; and the issue's author can write to the repo. Otherwise the spec
  waits for the owner's record and `approved:spec`, and `check` names why, the files outside
  the globs included. The label without the term approves nothing.
- `spec.auto: true` approves every spec by policy, epics included, so the owner reads only the
  critical ones: a spec the `risk` rule matches, or one opened by an account without write
  access, since anyone who can open an issue would otherwise approve their own, waits for
  the owner's record and `approved:spec`. The risk rule then holds the spec instead of the
  merge (the default `high` level there is `{spec: approval, merge: gates}`, below): the owner
  decides while the change is still cheap, and its merge is automatic like any other. `approvals.py` judges the rule on the labels of the issue and the PR
  and the PR's files, at `check build` the files pushed so far, so a file the spec didn't
  foresee still reaches the owner before the merge. `auto: true` moves the rule rather than
  a key of its own, since with every spec approved by policy the spec is the one point the
  owner sees a risky change before it is built, and holding the merge as well would ask
  them twice.
- The gates are the merge approval of a change whose level asks `gates` of the merge (by
  default a `low` one).
- `risk` is the rating: it says what rates `high` here, and any one of its terms matching holds: `labels`,
  matched exactly on the PR and its issues as GitHub names them (`size:L` and `size:XL`
  for large or larger, `area:billing`, `kind:bug`); `paths`, globs matched on the PR's
  files; `always: true`; and `verifier: true`. `approvals.py` reads the keys, never the
  words, so a path such as `docs/verifier.md` is only a path. A glob matches every path
  the PR touches on either side of the change, a renamed or copied file's old name too, since
  moving a file out of a listed directory changes it as much as editing it. Paths it can't
  judge, past the one page of files it reads, hold, since nothing else would enforce them.
  The `verifier` term holds when the verifier judges the change high: the newest
  highest `Risk:` of its passes since the last `Scope: full` one (its first counts as one), by a trusted account,
  is `high`, any word but `low`, or missing (verifier.md). Paths beside it hold whatever the verifier says, so
  `verifier: true` with `paths` `.github/**` and `CODEOWNERS` lets the verifier decide and
  keeps those files the owner's. The gate judges it at the merge, under `auto: true` too,
  since the verdict comes after the build, and quotes the verdict. A `risk:high` it added
  for that term comes off when a later `Scope: full` pass says `Risk: low`; one added again after it
  stays. loop.md § Risk criteria adds the project's own criteria in words, which the
  verifier reads.
- `risk.critical_paths`, globs matched on the PR's files as `paths` are, names the paths
  that rate `critical`, such as the code that places orders or moves money, whatever the
  PR's labels, `spec.auto` and the verifier's `Risk:` line say. By default only an approver's
  go on its head (`approve merge <pr> --head <sha>`) lets such a PR merge, into
  any branch: `check merge` and `land` wait for it, a new push needs a new
  go, and `approved:merge` is no go,
  since a rule that depends on someone remembering a label is no rule. It is a list of its
  own beside `paths`, so a project keeps a wide list holding the spec under `auto: true` and
  a short one holding every merge. Paths it can't judge hold. `merge_paths`, its old name,
  is deprecated for one release: read as `critical_paths` with one `deprecated:` line, and
  refused beside it, since two sources of one list would drift.
- `verifier.same_family` (`never`, the default, `low`, `high` or `when_unavailable`) decides when a verdict from the
  author's own family (a heading naming `same-family`, or the family of the PR body's `Impl:` signature) may land:
  `low` and `high` cap the risk level; `when_unavailable` lands it at any risk level only when the verdict's `Routes:`
  record (written by the verifier start from `${XDG_CONFIG_HOME:-~/.config}/engineering-loop/host` and recorded route
  unavailability) shows every other-family route off or unavailable at verifier start. `check merge` and `land` refuse
  otherwise, naming the setting or the route that was available (#609, #3132).
- `levels` says what each level of the rating needs, so a project changes the rule without
  changing the rating: `low` (everything the rating doesn't raise), `high` and `critical`,
  each with `spec`, `policy` (`spec.auto` decides) or `approval` (a spec rated at that level
  before the build waits for an approver's record and `approved:spec`, whatever `spec.auto`
  says), and `merge`, `gates` (the gates are the merge approval), `go` (an approver's go on
  the head, or `approved:merge` where the feature-branch rule below allows) or `approval` (an
  approver's go on the head, into any branch, no label, as above). A key
  left out keeps its default, which reproduces the rule before `levels`: `low` `{spec:
  policy, merge: gates}`, `high` `{spec: policy, merge: go}`, or under `spec.auto: true`
  `{spec: approval, merge: gates}`, and `critical` `{spec: policy, merge: approval}`. A change
  rated by several terms takes the strictest `merge` any of them asks. A term the spec's
  hold never reads (`risk:high`, an exact revert of a high-risk change, the `verifier` term)
  rates the change only after its spec was approved: it takes its level's `merge`,
  or `go` where that level's `spec` is `approval` and its `merge` is `gates`, since the owner
  never saw that rating. `high: {merge: gates}` lands high risk on the gates in a low-stakes
  repo, and the rating still shows as `risk:high`; `low: {merge: go}` holds every merge for
  a go. `check merge` and `land` print the
  level and the action they applied on stderr (`PR #7: risk: high (it matches a risk rule
  (path `.github/**`)); merge: go`).
- `plan` asks for the owner's approval of a matching plan.
- `bot.<login>`, such as `bot.dependabot[bot]` with `paths` `uv.lock` and
  `pyproject.toml`: a PR that bot opens needs no verifier review when every commit is the
  bot's (its authors, and its committer unless that is no account) and every file it
  changes, none renamed or copied, matches one of its `paths`, since no verifier runs on a
  bot's PR; anything else needs the review as usual. A section with `branch`, such as
  `bot.renovate` with `branch` `renovate/`, names an updater that opens its PRs under a
  person's token instead: the PR's head is this repository's branch starting with the
  prefix (a fork's PR may name any branch), and every commit is that person's, so the
  updater commits as that person (Renovate's `gitAuthor`), not as its default author, or as
  a git identity with no GitHub account. A pack bump whose files are a released tag's byte
  for byte needs no such commit, and may rename what the tag renames: a cloud worker's
  `noreply@anthropic.com` is another person's account on GitHub, so its commits name who
  pushed nothing. Such a PR whose `apm.yml`
  changes only `ref:` lines of dependencies on this repository's packs (`kzarzycki/agent-skills/<pack>`:
  `engineering`, `gatekeeper`, `omnigent`, `loop` and the rest), one or several in one bump, each to a
  release of its own pack (a version, or the pack's tag `<pack>-vX.Y.Z` or its `-dev` tag
  `<pack>-vX.Y.Z-dev` (`-next` before #3334), never a branch or a commit), the rest being the lock and generated
  files `paths` covers, is a pack bump: its issue's spec needs no approval, since the
  releases it pins were reviewed and tagged. Name the pack bump's section by the branch
  `claude/ready-pack-bump-<tag>`, which a cloud session may push. A PR labelled
  `verify` (a major update) needs the review either way. Without the section, every PR needs
  one.
- `signoff`, such as `labels` `area:ios` and `area:watch`: the owner signs off a
  matching change in use after it lands, which no gate can do for them. The rule reads as
  `risk` does, on the labels of the PR and the issue and the PR's files. The spec records the outcome in a line
  `Sign-off: owner` or `Sign-off: none`, and `owner` there asks for it where no rule does.
  The PR links such an issue with `Implements #<n>`, which GitHub does not close, so the
  issue stays open for the sign-off, and every other issue with `Closes #<n>`; `Part of
  #<n>` suits both as a link, but the PR still needs a closing line for one open issue (`check build`). `check merge` refuses the wrong keyword, and so does `check build` on
  a PR, so it is fixed before the PR reaches `land`. Without a `signoff` section
  no keyword is checked, and `Implements` is a link like `Part of`.

## Rating a change and the go

A change rates `high` when `risk:high` is on the PR or an issue it closes, a risk rule
matches, and `critical`
when it touches `risk.critical_paths`. A high-risk spec covered by policy is still built
and PR'd; where its level asks a go (by default `high`, but for a rule that held its spec
under `spec.auto: true`, and `critical`), its merge waits for the owner's go on its head,
asked for once `check` is green there: `uv run <gatekeeper>/scripts/approvals.py
approve merge <pr> --head <sha>`, naming the head you showed them and run in
the session where the owner said it, posts a commit status `owner` on that one commit and a
record naming it, and refuses a head that moved since; the script writes every word, so
nobody's paraphrase of the change travels with it. `--withdraw` takes the go back, removing
the `approved:merge` label too. A go relayed from another session is none: ask the
approver to say it where the landing runs. The go counts when the account that wrote the status and the
record is a person (the account running the gate or a writer; never a bot), so the PR shows whose go landed it, and `check merge` and `land` print that one did. A status covers one commit, so
it never covers code the approver did not see; it carries to a head that only takes the base in
(the catch-up rule below), else to one whose commits since are only merges of the base, once the verifier's pass there says `Logic change: none`. Into the default branch these are the only go:
anyone with triage rights can add a label, so `approved:merge` there is no go. On a change whose level asks no go
`approved:merge` means nothing. On a PR into a feature branch (any base but the default
branch) the label added after the head's push is a go too, when an approver added it (the label event's actor):
once the gate is green and a satisfied verdict from the
verifier's top model covers the head, an approver adds `approved:merge`. So dependent work can go on landing behind a
high-risk change. The branch's own
merge to the default branch is high risk while any PR merged into the branch carries
`risk:high`: the stream gets one go, as a whole, an approver's. When the gate rates a change `high` or `critical`, it adds `risk:high` to the PR, except
for a term the label, read back as a `high` rating after the spec, would ask more of: a
rule that held the spec at a level on `{spec: approval, merge: gates}` (the default under
`spec.auto: true`), or a level whose `merge` is lighter than that rating's, such as
`critical: {merge: gates}` beside the default `high`. Where the level asks `gates`,
the merge approval is the gates themselves: every verifier review on the newest pass's
commit satisfied with no blocker or major open (at the cap, what the lead's `Cap:` line covers: SKILL.md, The cap), that commit covering the head that lands,
every review thread resolved, and no review requesting changes; no CI check on the head is
part of it (references/check-rules.md, Merge model). A pass of the author's own model family counts only as gatekeeper.md's `verifier.same_family` allows, `never` by default (SKILL.md, Independent verification).

## Owner approvals and spec changes

When a spec or plan needs the owner, add `needs-owner`, comment what to approve, and stop:
a person approves by adding `approved:<point>`, by saying so in the session, or, for a spec
on a repo with a board, by moving the issue to `Ready` while it has `needs-owner` (`uv run
<github-tracker>/scripts/board.py column <issue>` prints `Ready`), and then you run `approve`,
which records their word, adds the label and removes `needs-owner`. For a label a person (never a
bot) added after the spec's last edit, `check` and `land` do that themselves, since nothing in it needs
an agent's judgment; no setting names who may add it. Changing an
approved spec's scope or acceptance is a decision the owner never saw: rewrite the issue
body, comment briefly what changed and why, remove `approved:spec`, add `needs-owner`, stop
until they approve. A spec the owner approved and then edited for wording needs their
`approve` again, since `approvals.py` can't tell wording from scope; one covered by policy
needs nothing. `mise run loop:approvals build` before building and `mise run
loop:approvals merge` before merging check every proof (`scripts/approvals.py` lists
them); `merge` exits 3 while it waits for `check` or the owner's go, and 1 when a proof
is missing. `scripts/approvals.py` is `scripts/gatekeeper.py`'s name before #614, kept for
one release line, so every command here runs under either; gatekeeper.py's docstring lists
the verbs. The gatekeeper's own names for `approve`, `verdict` and `local-ci` are `record
approval`, `record verdict` and `record checks`, and `report --json <report>` prints a
verifier report's facts as JSON, for a flow engine that should not parse the prose. It reaches
the tracker, the forge and the evidence only through its ports, each run by the adapter the
policy's `adapters` names (SKILL.md, Settings); `scripts/github_adapter.py` is GitHub's, the default,
read when a GitHub call misbehaves. `<gatekeeper>/scripts/folding.py` builds and reads the folded comments (github.md, Comment shape). Its own commit status counts under `loop:approvals` and,
for one release line, under `gatekeeper`: a ruleset may require either, and the gate waits
for neither.

## Landing and the local merge queue

An agent merges only with `uv run <gatekeeper>/scripts/approvals.py land [<pr>...]` (the
project's `loop:land` task). It lands every landable PR through the base's merge queue, the
local one or GitHub's where the ruleset requires it (references/adopting.md, Adopting the loop), so a base that moved
costs no merge and no new verdict per PR. The two take the same candidates and differ in
whether a test runs on the merged tree (none in the local one; GitHub's batch check of the
tests the batch affects), when (within one `land` call, or continuously) and how a red group is
isolated (GitHub's per-entry groups). The local merge queue:
- It takes a lock any host sees, the branch `loop-landing/<base>` on `origin`, so two lands never
  run at once; it only moves forward, so a host that may only create and fast-forward branches
  (a cloud session) takes and releases it too. The lock names the last PR its land
  merges, so a lock whose PR is merged and in the base was left by a land that died after its
  merges and is broken at once; one older than 2 hours (a land that died before them) is broken too.
- `land --wait` takes a free lock in waiting order: each waiting land keeps a branch
  `loop-waiting/<base>/<id>` on `origin` (a new commit on it every poll, a `done` one when it stops),
  and a land that began waiting later leaves the lock to a live older one (stamped within 10 minutes),
  unless that one took the lock last round and landed nothing (its PR is not ready): it stamps `idle`.
  Those branches are this order's state: don't delete them while a land waits; a land that is gone
  leaves one that is ignored, and removed where the host may delete.
- The candidates are every ready PR into the base whose `check merge` proofs hold, with the
  owner's go where the change's risk level asks one; no CI check on the head is waited on. `land <pr>...` marks each named draft ready, before it waits for the lock so the holder's next batch includes it, never on a missing proof, since ready starts CI.
  Several named PRs land in one batch; one that is no candidate is left out with its reason and the rest land, the exit being the worst of them (1 over 3 over 0).
- With gatekeeper.md's `head_proof`, a candidate's head also carries a green status of its `status`
  name for its own tree, since some changes need
  their own recorded proof: the PR's own acceptance tests, written as e2e tests in that PR and named by
  their test classes. A full UI or e2e suite is never a gate step, since it tests far more than
  the change and holds every landing for its run; the project runs it by hand or in its nightly. The lead records
  the proof on a clean checkout of the head with the classes set in the caller's environment,
  `GATE_UI_TESTS=<the PR's acceptance test classes> uv run <gatekeeper>/scripts/approvals.py
  local-ci --record --head-proof`: the caller's value of each `env` name wins over the gate
  line's, and the status names the values, so the verifier sees which tests ran. How a project
  selects tests by class is its own rule, in its own docs; `land` checks only that the proof is
  there, and its refusal names the command.
- It merges their heads onto the base in a temporary worktree, oldest first, skipping a PR
  that conflicts with a comment saying so, and runs no test on the result: the verifier's e2e
  proof on each head was the run before the merge, and the nightly runs the full suite.
- Run from a clone with no working tree (a `--no-checkout` launch dir a host keeps for cloud
  sessions), every `approvals.py` command reads the tracker file, loop.md and gatekeeper.md from
  origin's default branch, and `land` merges in objects (`git merge-tree --write-tree`). It never
  runs `pre_land` there, refusing a project with `pre_land` set.
- Green: it merges each PR through GitHub in the same order, pinned to its head, and right before each
  merge call, under the lock, posts the commit status `land` on that head (success, its description naming
  the lock commit's nonce), so a base can require `land` and refuse a merge made without it; a land that
  doesn't reach the merge call posts none, and a merge GitHub then refuses turns it to an error. Only this
  GitHub merge posts it, and the Mergify path's hand-over (below): a signed squash (`signed_squash_to`) and a
  GitHub merge queue post none, so a base that lands either way must not require `land`. It then checks the
  base ended at the merged tree and comments `Landed` on each.

## Mergify and GitHub merge queues

With `land.queue: mergify`, a Mergify merge queue stands in for GitHub's, which only an
organisation-owned repo can have. `land` judges each candidate as above, then posts the `land`
status on its head (`Queued for Mergify at <sha>`) and adds `loop:queued`, and exits: no lock, no
gate, nothing merged, and every call REST. The repo's `.mergify.yml` takes a PR in only with that
label and `land` green on its head, and no CI check on the head; it tests each batch as a draft PR
on top of the base, with a batch check that runs only what R6 selects, the unkeyed checks and the cross-change tests with the floor (SKILL.md, A check runs only if it can fail because of the change), retries a red
one once (the whole check: the same gap against R5 as the GitHub queue's, below) and squash-merges on green. A push leaves the new head without `land`, so it no longer qualifies; a PR Mergify
dequeues gets `loop:dequeued`, and the next `land` turns it back to draft with `land` `error` on its
head and an `Evicted from the merge queue` comment. A bare `land` writes the `Landed` comment
(`Gate: Mergify merge queue`) on each merged PR still carrying `loop:queued`. The local merge
queue above, with no test step, stays the path for a project with no queue.

The GitHub merge queue takes no lock and runs no local gate: `land` enqueues each candidate,
oldest first, pinned to the head its proofs judged, and GitHub orders, groups and merges them,
its `merge_group` check running only what R6 selects, the unkeyed checks and the cross-change tests with the floor (SKILL.md, A check runs only if it can fail because of the change). An entry the queue removes for a red check gets a comment with that check's log tail and
goes in once more; a second red on the same head turns it back to draft. That second run repeats the
whole check, which R5 rules out (SKILL.md, A check runs only if it can fail because of the change): a red reruns by
`approvals.py rerun-tests`, once, after its log is read. `land`'s once-more enqueue and Mergify's retry of a red batch
don't call it yet and rerun the whole check, until [kzarzycki/agent-skills#1400](https://github.com/kzarzycki/agent-skills/issues/1400)
(no once-more rerun in `land`) and [kzarzycki/agent-skills#1794](https://github.com/kzarzycki/agent-skills/issues/1794) (CI reruns by that verb) land. A red main counts
nothing and evicts nobody, nor does a red group built on a main commit where a required check
failed, a conflict gets the local queue's conflict comment while GitHub still reports one (and
waits while GitHub works it out), and a lost `merge_group`
event costs a dequeue and an enqueue after 10 minutes. It runs in a cloud session too, with no
landing key, over the REST routes the session's proxy serves: auto-merge on enqueues, and the PR
read again right after is the head pin. `approvals.py`'s docstring has each rule.

`land <pr>... --only` lands those PRs alone and leaves every other PR untouched, for a lead that must not land another lead's work.
With `--wait` it is one background command that ends when the PR landed or needs someone
(exit 3 while it waits on the lock or CI, 1 for a refusal or an eviction; on a base with GitHub's merge queue it ends once the PR is enqueued, exit 0, and polls nothing). A land that waits follows the base when another land changes the loop's scripts or policy, so no caller needs to pull and start it again: from a clean checkout of the base it fast-forwards that checkout, from any other (a linked worktree on a PR branch or a detached head, an edited tracked file) it leaves the checkout alone and runs again from a fresh detached worktree of the fetched base, removed when it ends. Never run `gh pr
ready` or `gh pr merge` by hand, because `land` is what refuses a PR whose proof is missing. A repo with
neither `docs/agents/gatekeeper.md` nor `docs/agents/loop.md` has no rules: `land` there needs each named issue to carry
`approved:spec` and not `needs-owner`, and the PR's own proofs. A post that names a private project, its repo or a host can't be taken back, since
GitHub's edit history keeps a comment's first text: every comment and review `approvals.py`
posts, and a cloud worker's report (`omnigent_agent.py` then has the worker reply with it
instead of posting, and checks it on the host before posting it), is first checked against a local deny list, the file the environment variable
`LOOP_DENY_LIST` names, one name, repo slug or hostname per line, and refused, naming the
term and the line, when it matches. The list and the variable live outside the repo (the
project's local, untracked instructions or the shell's environment name its path), since
listing a private name in a public repo would publish it. A rule GitHub can enforce,
such as a required review or a code owner, belongs in branch protection or `CODEOWNERS`,
which the loop obeys and never overrides.

A project's own batching merge queue and the settings that fed it, a verdict carried by a glob list and a repo with no CI
are gone (#654): `check setup` refuses a working-tree gatekeeper.md that still sets one of those keys, naming
the key, and every other read of the base's copy drops it with one `ignored:` line (#3428). `land` merges on the
verdict with no gate step (references/check-rules.md, Merge model), so a queue of its own and a `local-ci` pass on the head add nothing.

## Carried verdicts

A verdict, and the owner's go, recorded on head H stay valid for a new head H' that only takes the base in with no hand edit,
so `land` and `check merge` ask for no new verifier pass and no new `Logic change: none`. The gate computes the proof
(`catch_up`, one function for the verdict and the go) and prints which one carried it and from which head: for a rebase,
`git range-diff` of `merge-base(H, base)..H` against `merge-base(H', base)..H'` marks every commit `=`, with none added or
dropped; for a merge of the base, every commit after H is a merge of the base whose first parent is the previous head and
whose `git show --remerge-diff` is empty. A resolved conflict, a changed or new commit, or a dropped one keeps the old
rule: no verdict on H' until a verifier reviews it, and the go carries only on `Logic change: none`. A clean catch-up
changes no line the PR wrote, so only what the old pass would have read for how main's new code meets the PR's is left,
to a merge queue's batch check where the base has one and else to the nightly (references/check-rules.md, Merge model).

## PRs: concerns, stacks and takeovers

- One concern per PR, so each is reviewed and reverted alone: a minor, an improvement or an adjacent bug found on the way waits for the open PR to land and starts from main, since on its branch it restarts the PR's review and CI. Chains of follow-up PRs come from PRs landing slower than they are produced; fast landing makes the wait cheap.
- `approvals.py overlap <pr>` (or `overlap --files <path>...` for a story with no PR yet) lists the other open PRs into the same base that change a file this one does, with each side's hunk lines and whether the two heads merge cleanly (`brief` prints it on stderr), so the lead lands or orders the overlapping ones first.
- Never push to a PR someone else owns, since that rewrites work under its owner: comment on it, or wait for it to land and start from main.
- Search before filing an issue or starting a fix, in this repo and the repo that owns the cause, for the symptom (the test id, the error line, the file), since the board's `Build` column misses an issue filed an hour ago and agents sharing one account share an assignee. Comment your evidence on what you find, use it, and don't pause other work waiting for it; whoever filed first owns it. An issue an open PR links is taken, so the lead opens its draft PR when it cuts the branch (lead.md step 3).
- A PR another lead opened is taken over only on the word of that lead or of whoever started the leads, recorded in the PR thread so other leads see the new owner, never because it looks idle, since an idle PR may be waiting on CI or an answer its lead still owns.
- A stacked PR lands itself with its own `Closes` or `Implements` once moved onto main. Anything that can't stack one deep waits, or builds on main behind a seam.

## Opting out with required: false

With `required: false` in gatekeeper.md, a developer may keep their own PRs out of the
loop, by the line `Engineering loop: off` in their personal instructions and nothing on the
PR. `check merge` then reads a PR with no loop trail (no verifier review, and on the PR or an issue it links no
claim, no `Approved: spec` or `Approved: plan` record and no `loop:*` label; no `Reverts #<n>` line, not an exempt
bot PR) as outside the loop: it prints one line saying so, naming the proofs it lacks, and exits 4, which the
project's `loop:approvals` status maps to success, while `land` leaves it out of every batch and, named, prints the
same line and exits 1, so no agent merges it and the PR's author merges it their usual way, under the
repo's own rules. A bare `approved:spec` label is no trail, since a team may use it as its own approval. A risk rule
(`risk.paths`, `risk:high`) still holds such a PR: `check merge` exits 1 until a person adds `approved:merge` after
the head's last push. A spec a policy covers is no trail, since under
`spec.auto: true` every issue is covered. Any trail puts the PR back under every proof. Without
it, a PR with no trail fails the gate.
