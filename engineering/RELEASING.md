# Releasing the packages

An entry may end with an `adopt:` part: what a consumer changes, with the file and the exact edit. The cut folds those into an `### Adopt in projects` list in the version's section, and `cut-release --dry-run` prints the folded section without writing. A release whose list is empty needs no per-consumer lead once the consumer-sync path (#2011) is in service.

A release moves every package in lockstep onto one unified version (`X.Y.Z`) whenever any package has pending
entries in `changelog.d/` (see [changelog.d/README.md](changelog.d/README.md)). One release cuts every package in
one PR and one commit, and every package gets its own tag at that same version, `<package>-vX.Y.Z`, since consumers
pin each package separately (#1861, #3156).

## Two release lines

Each package has two, with no one asking for a release (#2678):

- **`dev`**, `<package>-vX.Y.Z-dev`, after every tested merge. When a push run of the CI workflow on main goes
  green and a merge-queue batch tested its tree (`nightly.py moved push` names the batch), `release.yml`'s `gate`
  lets `cut` fold every package's `changelog.d/` as below. No entries anywhere is `nothing to release` (a green run,
  no PR); while a `release/` PR is open no second one opens. A commit that reached main with no tested batch releases
  nothing, and the step summary says why. The tag step pushes every package's `-dev` tag on the release PR's squash
  commit in one push. Until #3334 these tags were `<package>-vX.Y.Z-next`; those tags stay, since tags are pins, and
  every reader below accepts both suffixes, which order the same way, so a version never has both.
- **`stable`**, `<package>-vX.Y.Z`, promoted by a green nightly. When a scheduled run of the CI workflow on main
  is green and ran the full suite (a run that skipped because main had not moved promotes nothing), `promote` tags
  every package at the newest `-dev` commit that run covered (its commit or an ancestor) as `<package>-vX.Y.Z`,
  on that same commit: no rebuild, no second fold, so stable ships the tree the nightly tested. Older `dev`
  versions in between are skipped. A red nightly promotes nothing; a rerun of it that turns green does. Stable
  tags start the tag check and the consumer-sync PR; `-dev` and `-next` tags start neither. Consumers pin stable
  (`^<package>-v(\d+\.\d+\.\d+)$` never matches a `-dev` or `-next` tag).

This repository's own `apm.yml` pins `-dev` tags and follows them by itself (#5350): after tagging, the Release
workflow calls [self-bump.yml](../.github/workflows/self-bump.yml), which opens one ready `claude/ready-pack-bump-*` PR
once the pins are 10 releases behind, replaces an open one that falls as far behind again, and turns the run red when
they trail by more than 30. It merges nothing. It runs from the Release workflow because GitHub sends no event for a
push of more than three tags, so a promotion's one push of every package's tag may start no tag check.

A project picks its line with one `extends` entry in its Renovate config, and the preset holds the regex for the pack
pin in `apm.yml` (`- git: owner/repo/<package>` followed by `ref: <package>-vX.Y.Z[-dev]`), so a change to the tag
format reaches every project through the preset (#2766):

- `github>kzarzycki/agent-skills//renovate/stable` follows `<package>-vX.Y.Z` only: the commits a green nightly
  tested in full. A pin on a `-dev` or `-next` tag is not matched, so the project moves to a stable tag by hand once.
- `github>kzarzycki/agent-skills//renovate/dev` follows `<package>-vX.Y.Z-dev` (and the old `-next` tags) as well:
  Renovate orders `0.36.1-dev` above `0.36.0`, below `0.36.1`, and proposes the newest, so a project on it gets each
  tested merge, and a pin on a `-next` tag moves to the newest `-dev` one. A `-dev` tag has had the merge's test
  selection (the queue batch's), not the full nightly suite. `renovate/next`, the preset's old name, extends
  `renovate/dev`, so a project that extends it keeps working.

A release by a lead on request is replaced by these two lines. `workflow_dispatch` stays for a minor bump
(`-f magnitude=minor`) or a rerun of a cut.

## What a cut does

`gh workflow run release.yml` (add `-f magnitude=minor` for a minor release; the default is patch) runs the same cut
as a merge does, with no agent:

1. It runs `PYTHONPATH=vendoring/skills/vendoring/scripts uv run python -m capability_pack.cli cut-release --magnitude <patch|minor>`, which computes the
   single next lockstep version `X.Y.Z` across the repository (the highest existing `<package>-v*` tag moved by
   `magnitude`, or the highest manifest version when an update or baseline bump already moved it further), folds
   every package's `changelog.d/` entries in issue order under `## X.Y.Z - <date>` (or adds `- No changes in this
   package; bumped in lockstep.` for untouched packages), deletes the folded entries, and sets `X.Y.Z` in every
   package's `apm.yml`, `.claude-plugin/plugin.json`, and any package `ref: ^X.Y.Z` pins in its README and
   `tests/consumer/apm.yml`. It pins each internal sibling in `apm.yml` at the same release's literal tag,
   `ref: <sibling>-vX.Y.Z-dev`, never a `^` range: apm matches no range to a prerelease tag, so a range left a
   package that a project pins alone uninstallable, and lockstep makes the exact pin right, since the stable
   promotion is the same commit (#2767). No entries anywhere ends the run with
   `nothing to release`.
2. It commits that tree on a `release/<run id>` branch and opens the PR with `loop:queued` and the `land` status,
   so the Mergify queue takes it. The PR's `qualify` runs `cli release-verify`, which reruns the fold on the PR's
   branch point and fails unless the PR's tree is identical and all packages share the unified version: a hand edit
   beyond the fold fails the gate. Since nothing in it is a hand edit, a release PR is risk low and needs no verifier
   (`bot_lanes.release` in `.gatekeeper.yml`).
3. When the squash commit reaches main, `cli release-tags` emits `<package>-vX.Y.Z` for every released package, the
   workflow creates every package's `-dev` tag on that commit, runs `release-check --no-install <package> <tag>` for
   each, and pushes them all in one push. `release-check` requires every released package in the repository to share
   the same manifest version and be tagged on the commit, and refuses any drift or untagged package. Once the tags are
   pushed, its next step runs `release-check <package> <tag>` for each again, which also installs that package alone
   at its tag in a scratch project with the apm `mise.toml` pins, and fails the run when one doesn't install. Each stable
   `engineering-v*` tag (not `-dev` or `-next`) starts the tag check, which re-qualifies the release and opens the
   consumer-sync PR. It skips `test` and `test-slow` when a green nightly already ran the tagged commit, since the
   nightly's `mise run check` runs those two (#2264); the release check, the vendor check and the package gate run on
   every tag.

The workflow pushes with the `RELEASE_TOKEN` secret, a token that can push branches and tags and open PRs here: a
PR or tag pushed with the workflow's own token starts no workflow, so neither the PR's `qualify` nor the tag check
would run. A person can run the same fold by hand: `cli cut-release` (`--dry-run` prints the releases and writes
nothing), commit its tree on a `release/` branch and open the PR.

## Check the gatekeeper against real github.com, on demand

This smoke run is on demand and never a release gate: `release-check` and the release workflow neither run nor require it, so a release never waits on a repository outside this project (#1454). The in-repo job
`Gatekeeper on real GitHub` runs on every PR that changes the engineering-loop scripts. The one
place a private organization repository's `github.token` shows (GraphQL `FORBIDDEN`) is the
smoke run, which you start when you want that proof, for example on a release's squash commit on main:

```
PYTHONPATH=vendoring/skills/vendoring/scripts uv run python -m capability_pack.cli smoke-run <full sha, or a ref of this checkout>
```

It dispatches the `workflow_dispatch` workflow below in a private organization repository with the commit as its
`ref`, waits for the run, prints `smoke run: <result>: <run URL>` and exits 0 only when the run succeeded. It fails
with a message naming the missing variable when they are unset. The repository comes from the caller's own environment,
never from this repository: `RELEASE_SMOKE_REPOSITORY` (`owner/name`) and `RELEASE_SMOKE_WORKFLOW` (the workflow file);
`RELEASE_SMOKE_PR` (an open PR of that repository) is the workflow's `pr` input. Its `gh` login needs a token that can dispatch and read that workflow
(a private repository's name stays out of public text).

The workflow passes only when `check merge` printed its verdict line (`PR #<n>: risk: ...; merge: ...`) and no `gh:` line:
a refusal before any read (a `pr` into a non-default base, a repository without the loop's files) has no `gh:` line and
would otherwise pass. The in-repo job reads its output the same way.

```yaml
name: Gatekeeper smoke
run-name: Gatekeeper smoke ${{ inputs.ref }}  # release-check matches the head sha here
on:
  workflow_dispatch:
    inputs:
      ref: {description: "agent-skills commit to check", required: true}
      pr: {description: "an open PR of this repository", required: true}
permissions: {contents: read, issues: write, pull-requests: write, checks: read, actions: read, statuses: write}
jobs:
  smoke:
    runs-on: ubuntu-latest
    strategy: {fail-fast: false, matrix: {rest_only: ["0", "1"]}}
    steps:
      - uses: actions/checkout@<pinned sha>  # this repository, at the PR's base: check merge refuses any other commit
        with: {ref: "${{ github.event.repository.default_branch }}", persist-credentials: false}
      - uses: actions/checkout@<pinned sha>
        with: {repository: kzarzycki/agent-skills, ref: "${{ inputs.ref }}", path: gatekeeper, persist-credentials: false}
      - uses: jdx/mise-action@<pinned sha>
        with: {install_args: uv}
      - run: mv gatekeeper "$RUNNER_TEMP/gatekeeper"  # outside the checkout, so the base's drift check leaves it be
      - env: {GH_TOKEN: "${{ github.token }}", GATEKEEPER_REST_ONLY: "${{ matrix.rest_only }}", PR: "${{ inputs.pr }}"}
        run: |
          set +e  # a verdict that is not go exits 1 or 3; a gh error or no verdict line fails
          out=$(uv run "$RUNNER_TEMP/gatekeeper/gatekeeper/skills/gatekeeper/scripts/approvals.py" check merge "$PR" 2>&1)
          printf '%s\n' "$out"
          ! printf '%s\n' "$out" | grep -q '^gh: ' && printf '%s\n' "$out" | grep -q "^PR #$PR: risk: .*; merge: "
```

By hand, on the commit that gets tagged (the squash commit on main), tag the dev line first, as the workflow does:
each package's sibling refs on that commit name `<sibling>-vX.Y.Z-dev` (#2767), so a stable tag alone installs
nothing.

1. Tag every package the commit releases, `git tag -a <package>-vX.Y.Z-dev -m <package>-vX.Y.Z-dev <merge sha>`,
   and run `PYTHONPATH=vendoring/skills/vendoring/scripts uv run python -m capability_pack.cli release-check --no-install <package> <package>-vX.Y.Z-dev`
   for each: apm can't fetch a tag before it is pushed.
2. Push the `-dev` tags in one push, so each `release-check` finds the others: `git push origin <tag> <tag> ...`.
   Then run `release-check <package> <package>-vX.Y.Z-dev` for each, which also installs that package alone from
   its pushed tag.
3. A stable tag is only ever the promotion of that same commit: `git tag -a <package>-vX.Y.Z -m <package>-vX.Y.Z
   <merge sha>` for every package, pushed in one push once the `-dev` tags are on origin. Its tag check runs
   `release-check engineering engineering-vX.Y.Z`, whose install resolves the siblings at their `-dev` tags.
