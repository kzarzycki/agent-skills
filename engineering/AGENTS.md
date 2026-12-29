# Engineering package

`engineering/` is an independently versioned capability pack for coding
agents. APM is its project installation contract. The current target adapters
are Claude Code, Codex and Antigravity (APM's `antigravity`; it rejects `agy`), and
every package that ships skills lists all three in its `targets:`; keep package
names and documentation usable by future coding-agent adapters.

## Source ownership

- Owned skills, edited in place: `skills/audit-third-party-software/`, `skills/browsing/`,
  `skills/context-extractor/`, `skills/demo/`, `skills/orchestrating-agents/`, `skills/property-testing/`,
  `skills/security-review/`, `skills/spec-challenger/`,
  `skills/ux-design/`, `skills/ux-review/`. The loop, the
  gatekeeper, the GitHub tracker, the chief of staff and the Omnigent skills are their own
  packages (`../loop`, `../gatekeeper`, `../github`, `../chief-of-staff`, `../omnigent`). This
  package depends on them for one release line, all but `../chief-of-staff`, which a project declares itself.
- The pack's Claude Code hooks are `../guards-hooks`, an APM-only package with `target: claude` that depends on
  `../guards` (the push guards as a skill for every target, which git's pre-push hook runs, so a Codex-only project
  keeps them) and that this package and `../loop` depend on: apm 0.36+
  sends every hook file in a package to every target it serves and refuses to
  install hooks that would newly reach Codex, so a hook file here would break two-target consumers (#2683).
  `engineering/tests/test_two_target_install.py` installs the pack on apm 0.30.0, 0.33.0 and the newest.
- Owned overlays, canonical under `overlays/skills/<name>/` and reproduced into
  `skills/<name>/`: every tuned imported skill (listed under `owned_overlays` in
  `upstream.yml`).
- Everything else under `skills/` is generated from `upstream.yml`,
  `vendir.yml`, `vendir.lock.yml`, the substitutions and `provenance.yml`.

Never hand-edit a generated path. Change an overlay at its source, an untuned
imported skill through a substitution or by tuning it, then run
`mise run vendor-engineering-regenerate`: it rewrites the leaves and provenance at
the locked upstream commit, so the edit takes in nothing upstream did since. `mise run
vendor-engineering` follows upstream `main`, so it is the intake's task, not an edit's.

## Tuning contract

A tuned skill carries only what a strong current model would not do unprompted.

- Keep: output formats and templates, gates and stop conditions, safety rules
  (what never gets published, sent or deleted, and what waits for the user),
  exact commands and paths, cross-references to other skills, frontmatter
  (`name`, `description`, `disable-model-invocation`, credits).
- Cut: generic engineering advice, pressure language (CRITICAL, MUST, NEVER in
  capitals), step-by-step choreography for things the model sequences well,
  verification scaffolding, repetition.
- Delegation (subagents, parallel work) is the model's judgment, not a
  requirement.
  A skill that does prescribe a subagent's brief hands it the skill's path and
  the sections to follow, since a paraphrase drops the formats and gates.
- Stay harness-neutral (no tool names of one agent) and tracker-neutral
  (`.gatekeeper.yml`'s `adapters.tracker` names the tracker, `github` by default, whose realization file is
  that tracker skill's, `github-tracker`'s github.md for GitHub).
- Give every "never" or "must" its reason in the same sentence.

## Upstream intake

vendir still syncs mattpocock/skills at the lock and `provenance.yml` keeps the
raw upstream hashes, so an upstream change under a tuned skill stays visible
though its text no longer ships. When one changes, `mise run vendor-engineering`
exits 5 and saves each delta to `artifacts/engineering-deltas/deltas/<skill>.diff`.
Port or decline it and record the decision in `upstream-intake.yml` against the
commit the lock moves to. [ROUTINE.md](ROUTINE.md) is the full procedure, meant to
run on a schedule; a manual intake follows it too.

## Checks

Before every commit that changes this package, run
`mise run vendor-engineering-check`. A change's changelog entry is its own file in
`changelog.d/` ([its README](changelog.d/README.md)), never a line added to `CHANGELOG.md`.
Also run
`mise run test-engineering-package` and validate both JSON manifests when
package metadata changes.

A change's new tests of `approvals.py` go in a module of their own, `tests/test_approvals_<topic>.py`, one per change and never shared by two open PRs, importing what it uses from `tests/approvals_harness.py` by name, since tests appended to the end of `test_approvals.py` make every two PRs in flight conflict there. It imports none of the harness's `AUTOUSE` fixtures: `tests/conftest.py` turns them on in every `test_approvals*` module, so a fixture a PR adds there reaches the modules main gains meanwhile.
