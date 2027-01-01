# Backlog & PR Hygiene Routine

One-page operational routine shared by the pack and adopting projects (#5777, #5778). Code counts, lists, and repairs missing links (`hierarchy_repair.py`, `hygiene_report.py`); judgment stays with the agent and team.

## 1. Three-level hierarchy (`Goal -> Epic -> Issue`)

- **Goal (`kind:goal` / `Goal` type):** a concrete outcome + **measure** + **end** (closes when reached). Agents may open a `proposed` Goal and attach epics immediately while an owner confirms, edits, or merges it asynchronously.
- **Standing Promise (`kind:promise` / `Promise` type):** never ends; defines a **limit/SLO** + **measurement** + **turns red** condition, and holds only work bringing it back or tightening it. Because **closed sub-issues count toward GitHub's 100-sub-issue ceiling**, a Standing Promise must hold **epics** from the start — never hang single-PR issues directly under a Promise.
- **Epic (`epic` / `kind:epic`):** a multi-PR slice under a Goal or Standing Promise; agents create epics freely.
- **Component (`area:` label):** a code area, never a Goal.
- **Small-finding rule ([issues.md](../issues.md)):** open an issue only when the finding needs its own PR.

## 2. Repair-not-refuse intake

Every creation tool works (`gh`, web form, Claude Desktop, `issue.py create [--parent <n>]`). No tool requires `--parent` or refuses duplicates on creation. On issue open, `.github/workflows/hierarchy-repair.yml` (`hierarchy_repair.py`):
- leaves already-parented issues and roots (Goals, Standing Promises, triage-inbox containers) untouched;
- links `Part of #<n>` natively when `#<n>` is a valid open parent under 100 total sub-issues;
- otherwise links natively to the active **triage-inbox parent issue**, rolling over to a new inbox container before 100 total (open + closed) sub-issues.
- **Workflow-created issues:** GitHub Actions does not trigger `issues: [opened]` for issues created with a workflow's own `GITHUB_TOKEN`, so automated workflows opening issues should pass `--parent <n>` or let the nightly report surface them.

## 3. Daily sorting from the nightly report

Start each daily pass from the deterministic in-place report (`uv run <gatekeeper>/scripts/hygiene_report.py [--issue <n>]`, scheduled nightly by `.github/workflows/hygiene-report.yml` — template `<gatekeeper>/hygiene-report.yml` — updating `hygiene.report_issue` when set and writing the job summary; never auto-closes issues or PRs):
- **Empty the triage inbox:** move each item to the right parent Goal/Epic and set priority.
- **Duplicates:** code may suggest candidates, never decides or refuses on creation; the sorting agent judges and merges duplicates.
- **Parents nearing 100 total sub-issues:** warn early at ~50–60 total (open + closed); split into sub-epics well before 100.
- **Closed parents with open children:** close or re-home open children before closing a parent.
- **Incomplete Goals/Promises:** add missing measure/end (Goal) or limit/measurement (Standing Promise).
- **Stale issues (propose-to-close):** propose closing untouched issues past `stale_issue_days` with a concrete reason — never silent, and **unconditionally exempting data-loss, privacy, and security bugs**.

## 4. Soft PR WIP & stale drafts (#5778)

- **No blocking start check.** `.gatekeeper.yml` `hygiene.teams` holds only a team `name` and a high, soft `max_open_prs` (plus `stale_draft_days`).
- When open PRs are at or above the team's soft limit, read the report's **closest-to-done PRs and their blockers** first. Decide whether finishing one beats starting new work; if starting new work anyway, log a **one-line reason**.
- **Stale drafts are reminder/proposal only (never auto-closed):** decide whether to finish or close an unmoved draft past `stale_draft_days`. When closing a stale draft, **keep its linked issue and branch intact** so an agent can re-implement cleanly on today's `main`.

## 5. Proven bulk clean-up order

1. Build a read-only map first (no mutations).
2. Link issues whose parent is unambiguous.
3. Create new epics where needed.
4. Read everything back from GitHub to verify, keeping an undo log.
5. Run closing as a separate step backed by code evidence on the default branch.

## 6. Six recurring root causes to prevent

1. **Unparented intake by default** -> auto-repaired on issue open (`Part of #n` or active triage-inbox parent issue).
2. **Manual post-merge sign-off (`Implements` instead of `Closes`)** -> close automatically on automated acceptance landing on the default branch; reserve post-merge open state strictly for concrete hardware-only checks.
3. **Parent epics closed while children stay open** -> surfaced by the nightly report; close or re-home children before closing a parent.
4. **Splitting/refining an issue leaves the original open and unlinked** -> turn the original into the parent epic of its parts or close it as superseded in the same step.
5. **Flat accumulation under broad trackers** -> enforce `Goal / Standing Promise -> Epic -> Issue` and split when a parent crosses ~50–60 total sub-issues.
6. **Superseded initiatives left open** -> when approving a replacement goal or epic, audit and close or retire the old epic and obsolete tasks.
