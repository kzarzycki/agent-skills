---
title: "Step 2 · The loop"
description: Lead, worker and an independent verifier take a change from request to landed PR.
---

Turn it on with one line at the top of `AGENTS.md`:

```markdown title="AGENTS.md"
> Before any change, read `CLAUDE.local.md` and `AGENTS.local.md` if they exist; unless one says `Engineering loop: off`, load the `engineering-loop` skill.
```

Install `loop` and `github`, then add the operational config:

```yaml title=".agents/loop.yml"
backend: omnigent          # how child agents are started
agents:
  verifier:
    harness: codex         # review with a different model family
    fallback: [{harness: claude}]
```

Project facts (how to bring up an instance, how to judge a finding) go in prose in `.agents/loop.md`.

## What changes for you

```mermaid
sequenceDiagram
  actor You
  participant Lead
  participant Worker
  participant Verifier
  participant PR as PR (the record)
  You->>Lead: "fix this issue"
  Lead->>PR: spec in the issue
  You->>PR: approve spec (or policy auto-approves)
  Lead->>Worker: build this slice
  Worker->>PR: commits + proof
  Lead->>Verifier: fresh review of the head
  Verifier->>PR: verdict
  Lead->>PR: land
```

You read **specs**, not code. You are asked only at a real fork, before something hard to undo, or where policy requires a person.

## Dial it per branch

```yaml title=".gatekeeper.yml"
spec:
  auto: [bug, follow-up, sub-issue]    # these specs need no owner approval

targets:                               # keyed by the branch a PR merges INTO
  "project/*":                         # a long-lived integration branch
    loop: { spec_required: false }     # no up-front spec, every other gate holds
```

For throwaway work, `loop.ignore_branches` in `.agents/loop.yml` (for example `spike/*`) means no step is forced on those branches. Hygiene guards still apply.

## Make cross-family review a team rule

```yaml title=".gatekeeper.yml"
verifier:
  cross_family: required     # a same-family verdict cannot land
```

See [cross-family verification](/agent-skills/how-it-works/verification/).

## Escape hatch

Opt a single PR out only on the owner's say-so, and the PR body says so. Skipping a step is never silent.
