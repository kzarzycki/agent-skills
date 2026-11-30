# Gatekeeper

The policy `approvals.py` reads; `docs/agents/loop.md` keeps the loop's other facts.

## Policy

```yaml
spec:
  auto: true

levels:
  # this repo has rerun.yml, which pushes the rerun record: a high or critical head merges only on it
  high:
    rerun: true
  critical:
    rerun: true

loop:
  # the merge check `local-ci` runs, and `land`'s batch gate where it lands without a queue (with `land.queue: mergify` below no landing runs it): vendor check, lint and the Mergify template drift check, about a minute, no tests: the command `qualify` runs on a PR head, so a worker's `local-ci --record` pass of it is the record CI reads and skips on (tools/pr_head_record.py). Since the Mergify batch's `qualify` runs the tests its combined diff touches (test-batch) once per tree. The nightly run covers the full suite; a red nightly becomes an issue, a bisect over the day's merges, and a revert or fix PR through the loop.
  gate: mise run check-fast
  machine_exit: 78   # qualify exits 78 when a step stops on QUALIFY_TIMEOUT (vendor-engineering-check's own default, mise.toml): the host's load, not the change
  owner: kzarzycki   # the login whose own records count as the owner's: break-glass approvals, and an approved:spec or approved:plan label added after the issue's last edit
  delegate: all   # the delegated approver's go on a head covers a PR into the default branch too

incubating:
  # a feature may append lines to the layer table (every new skill needs its layer, #1288); no waive list: all five
  append_paths:
    - docs/layers.md

bot:
  pack-bump:   # a pack bump (any pack of this repository, `-next` tags included), which a cloud worker pushes to claude/ready-pack-bump-<tag>
    branch: claude/ready-pack-bump-
    paths:
      - apm.yml
      - apm.lock.yaml
      - ".agents/**"
      - ".claude/**"
      - ".codex/**"
  # the Release workflow's PR (#1861, engineering/RELEASING.md): `qualify`'s `cli release-verify` fails it unless its tree is exactly `cli cut-release` rerun on its branch point, so no verifier reads it. Its commits carry an identity no GitHub account holds, which a `branch` section counts as the PR author's.
  release:
    branch: release/
    paths:
      - "*/CHANGELOG.md"
      - "*/changelog.d/*.md"
      - "*/apm.yml"
      - "*/.claude-plugin/plugin.json"
      - "*/README.md"

land:
  # PRs into main merge through the Mergify merge queue `.mergify.yml` configures: land posts `land` and adds `loop:queued` on each landable PR, and Mergify tests each batch as a draft PR in CI and squash-merges it, so no host runs a landing gate (#1658). GitHub's own queue needs an organisation-owned repo.
  queue: mergify
  # the batching `approvals.py queue-config` renders into `.mergify.yml` (check-fast fails on drift): up to 3 PRs per batch, each batch waiting up to 5 minutes for more
  batch_size: 3
  batch_wait_seconds: 300

select:
  # The files every test reads, or that select the tests: a change to one runs the whole suite (outside the merge queue; under
  # `build_inputs_in_queue: floor` the queue adds nothing for one, and the nightly workflow below runs the suite after the
  # merge). The selector's own code is one: a change to the selector can't be judged by the selector it changes (#2232).
  # The packaged selector (the gatekeeper's scripts/affected_tests.py) reads this list as its build inputs, and
  # `timeouts --check` fails when the nightly's push paths differ.
  build_inputs:
    - pyproject.toml
    - uv.lock
    - mise.toml
    - conftest.py
    - gatekeeper/skills/gatekeeper/scripts/affected_tests.py
    - gatekeeper/skills/gatekeeper/scripts/gatekeeper.py
  # The packaged selector's other rules for this repo (#3201): its test roots; the paths no product test fails on unless
  # a test reads one (the narrowed gate already counts each as non-product); the sweeps every product change runs, the
  # skill-wide checks that read every skill folder's prose and files and name no script (#2372); and the loop docs
  # tests/test_old_paths.py holds byte for byte against a copy, which no name match finds: the loop package's
  # engineering-loop folder and the engineering package's old one, whose `/` is written `[/]` since docs/agents/ may
  # not name the old folder's path (tests/test_old_paths.py).
  test_roots:
    - tests
    - engineering/tests
    - gatekeeper/tests
    - loop/tests
    - github/tests
    - chief-of-staff/tests
    - omnigent/tests
  non_product:
    - "/*.md"   # this repo's top-level prose; `/` anchors it at the root (the narrowed gate counts every .md already)
    - docs/*
    - "*/changelog.d/*"
    - "*CHANGELOG.md"
    - .agents/*
    - .claude/*
    - apm.yml
    - apm.lock.yaml
  sweeps:
    - tests/test_skill_*.py
    - tests/test_one_package_per_skill_name.py
  doc_tests:
    - paths:
        - loop/skills/engineering-loop/*
        - engineering/skills/engineering-loop[/]*
      tests:
        - tests/test_old_paths.py
  # The e2e suites (engineering/tests/e2e/), which need a live agent: left out of the test files the selector enumerates,
  # so only a change to one runs it there (a whole-suite selection, the sweeps, doc_tests and the map's node ids are not
  # filtered, as before the move).
  exclude_tests:
    - "*/e2e/*"
  # What a change with no build input runs: this repo's tests read prose and agent config (the skill-reference and layer
  # tests), so a change to one still runs the `Affected tests:` command, as before `select` was set.
  checks:
    - paths:
        - "*.md"
        - docs/*
        - .claude/*
        - .agents/*
      command: mise run check-affected

timeouts:
  test: 60s   # one test: tools/timeouts_plugin.py gives it to pytest-timeout (pyproject.toml sets no limit of its own)
  run: 60m    # one selection run: .mergify.yml's checks_timeout and the qualify job's timeout-minutes derive from it

breakglass:
  max_age: 7d   # a run older than this counts for nothing in the owner's break-glass proof
  max_commits: 20   # nor a head further from the PR's
  earlier_runs: 2   # green runs of the required check the proof needs from before the red

risk:
  verifier: true
  paths:
    - .github/**
    - CODEOWNERS
    - docs/agents/loop.md
    - docs/agents/gatekeeper.md

verifier:
  same_family: when_unavailable
```

## A spec-only finding

A verdict that is not satisfied on spec-only findings lands on the same head, with no new verifier pass, once a newer spec approval names each finding (`approve spec <n> --by owner --closes "F1 of the pass-<n> verdict on <sha>"`): the rule is in the gatekeeper skill's [A spec-only finding](../../gatekeeper/skills/gatekeeper/SKILL.md#a-spec-only-finding).
