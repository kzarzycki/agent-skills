# Cross-family verification (optional)

Off by default: any model family may verify, and no `Harnesses:` proof is asked.

Personal opt-in, in `~/.agents/loop.yml`: try another family first, fall back to the author's own, silently.

```yaml
agents:
  verifier:
    harness: codex
    fallback: [{harness: claude}]
    cross_family: preferred
```

Another family needs its harness in `harnesses:` (`~/.agents/loop.local.yml`, say `[claude, codex]`): with no list
only the harness you are using runs.

Team gate, in `.gatekeeper.yml`: `required` lands no same-family verdict; `preferred` lands one only when no other family
could run.

```yaml
verifier:
  cross_family: required
```

| Where | Value | Effect |
|---|---|---|
| nowhere | (omitted) | any family verifies |
| `~/.agents/loop.yml` | `preferred` | other family first among your harnesses; never blocks |
| `.gatekeeper.yml` | `preferred` | same-family verdicts are held while another family was available |
| `.gatekeeper.yml` | `required` | same-family verdicts are refused |
| `.gatekeeper.yml` | `off` | any family verifies |

Under `preferred` the proof is the verdict's `Harnesses:` line, the launcher's record of each candidate at verifier
start. With no record, or with another family `available`, `check merge` holds the PR; an approver's
`approve merge <pr> --head <sha>` overrides that hold (never `required`'s).
