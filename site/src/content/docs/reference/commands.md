---
title: Command cheat sheet
description: The verbs you will actually type.
---

Run scripts with `uv run` (it installs PyYAML on first use). `<gatekeeper>` is the installed `gatekeeper` skill folder, `<loop>` the `engineering-loop` one.

## Gatekeeper

| Command | Does |
|---|---|
| `gatekeeper.py check build <pr>` | may the change be built? |
| `gatekeeper.py check merge <pr>` | may it merge? |
| `gatekeeper.py record approval\|verdict\|checks` | write a proof on the forge |
| `gatekeeper.py land <pr> --wait` | verify every proof, then merge pinned to the head |
| `gatekeeper.py report <file> --json` | read a verifier report as the gate does |
| `gatekeeper.py timeouts --check` | any derived time limit out of step? |

`approvals.py` is the older name and still works with today's verbs.

| Exit | Meaning |
|---|---|
| 0 | allowed or done |
| 1 | refused, one line per missing proof |
| 3 | waiting, run again |
| 4 | outside the loop (`loop.required: false`) |

## Loop

| Command | Does |
|---|---|
| `loop.py brief <pr> --priorities <file>` | writes a verifier's brief |
| `loop.py release <issue>` | drops the loop's assignee |
| `approvals.py approve spec <issue>` | records a person's spec approval |
| `approvals.py approve merge <pr> --head <sha>` | records a go on that head |
| `approvals.py verdict <pr> <report>` | posts a verifier report as a review |

## A typical PR, end to end

```text
$ approvals.py check build 57
exit 0                         # spec approved: build may start
$ approvals.py verdict 57 tmp/loop/pr57-v1.md
posted review on 3f9a1c2 SATISFIED: yes
$ gatekeeper.py check merge 57
exit 0  merge: gates
$ gatekeeper.py land 57 --wait
merged 57 @ 3f9a1c2
```
