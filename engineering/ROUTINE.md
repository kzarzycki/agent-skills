# Engineering maintenance routine

This repository keeps `engineering/` current by running the `vendoring` skill's
[ROUTINE.md](../vendoring/skills/vendoring/ROUTINE.md) with `<pack>` = `engineering`,
upstream `mattpocock/skills`, default branch `main` (`<base>` is `origin/main`) and the
values below for its slots. The tuning contract is in [AGENTS.md](AGENTS.md); read it
first. The routine releases nothing itself: the Release workflow
(`.github/workflows/release.yml`, [RELEASING.md](RELEASING.md)) cuts and tags every
package once the merge reaches main.

- **Setup:** `git fetch origin`, then `uv sync --frozen`. The tools in `mise.toml` must be
  on `PATH` at their pinned versions; run `mise install` only for those missing (a host
  setup script may provide them). The credentials must be able to push a branch, open and
  comment on PRs and issues, and add labels in `kzarzycki/agent-skills`; they need no tag
  push or merge right, since the merge queue merges and the Release workflow tags.
- **Blocked marker:** an open issue labelled `engineering-routine:blocked`, creating the
  label if it's missing. Closing the issue clears it.
- **Intake:** `mise run vendor-engineering`.
- **Branch:** `claude/engineering-upstream-<new upstream short sha>` (an open PR from an
  older `engineering-upstream/*` branch counts as a run's too).
- **Change record:** one issue, `kind:chore`, `area:engineering` and a size, whose body is
  a spec in the `to-spec` shape naming the upstream range and the changed skills
  (`.gatekeeper.yml` approves it by policy unless its risk rule holds it for the owner);
  the draft PR closes it. The intake bumps `engineering/apm.yml`,
  `engineering/.claude-plugin/plugin.json` and `engineering/tests/consumer/apm.yml` when
  skills change: restore those three from `origin/main` before committing, since the
  lockstep release sets every package's version and a version moved here would drift from
  its siblings. Add the PR's entry as `changelog.d/<issue>.md`
  ([changelog.d/README.md](changelog.d/README.md)): the upstream range, and each ported or
  declined delta in a few words.
- **Gates:** `mise run vendor-engineering-check`, `mise run test-engineering-package`,
  `git diff --check origin/main...HEAD`, and, on the final head, the repo's affected tests
  with their record (`uv run gatekeeper/skills/gatekeeper/scripts/approvals.py
  affected-tests --record`). No full suite runs on the PR: the nightly runs it.
- **Review:** a verifier started as engineering-loop says, its verdict posted with
  `approvals.py verdict`. Fixes, passes and the cap follow engineering-loop (The cap);
  past the cap with a blocker open, you're blocked.
- **Landing:** write the PR body with the `pr` skill, then run `uv run
  gatekeeper/skills/gatekeeper/scripts/approvals.py land <pr> --wait`: it marks the PR
  ready, and the merge queue tests and squash-merges it. A refusal or an eviction names
  what is missing. Never use `gh pr merge` or `--admin`, and never push to main.
