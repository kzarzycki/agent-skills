# Skill playbook (draft): rules for changing a skill, and the sweep that re-checks them

Sources: the owner's direction, review findings on #3585/#3588, and the lead's own decisions. A running list, grown as this work goes on.

## A. Rules for any change to a skill

1. **One home per rule.** Each rule is stated once. Other places point to it.
   - A load-bearing rule carries a `<!-- rule: id -->` marker, and its copies carry `ref-rule` markers.
   - The registry test (RULES in tests/test_loop_rule_registry.py) lists, for each rule, the roles that must reach it and the words each copy must contain.
2. **Test what the reader actually receives.**
   - Reachability is checked against the real loaded text per role and venue: host lead, cloud lead (its inlined brief), worker, verifier.
   - Checking the source file isn't enough. A cloud lead never saw SKILL.md, and a source-file test hid that.
3. **Write for the reader that loads it.**
   - No role loads text it never needs: cloud-only text in cloud-only files, lead-only text out of what workers read.
   - Split by role and venue, not by topic.
4. **Cut setting and intro** that the role's brief or the context already gives.
5. **Deterministic first.**
   - If a script can compute, stamp or validate a line, field, header or check, the script does it and the prose shrinks to one line or goes.
   - Examples: the `Verifier:` signature line, `Head:`, the verdict counts.
   - Prose is for judgment, not formatting.
6. **Tests pin rules, not sentences.**
   - Sentence pins freeze wording and make every rewrite grow the text. A test checks a rule id plus its required words.
   - Every rule test must fail when its rule's sentence is deleted. Show it with a mutation.
7. **Tests are hypotheses.** A pin written before a layout existed is no reason to keep a worse layout: update the pin. A failing test is never deleted silently.
8. **No overfitting to one machine.**
   - Skills and scripts don't depend on optional local tools (a memory store, a specific host, local-only plugins).
   - A Claude-only hook doesn't replace prose that Codex or Gemini agents still need.
9. **Size budgets.**
   - Every file has a ceiling, and growth needs a stated reason.
   - The cloud first message (preamble plus inlined role file) is limited too; the preamble alone counts against it.
10. **Every claim checked.** Paths, symbols, citations and "enforced by code" claims are checked against the tree. After a move, every citation still points at text that holds what it cites.
11. **Contradictions are bugs.** Two files saying different things, or text contradicting the code, gets fixed (the code usually wins), or flagged as an owner decision when the fix changes behaviour.
12. **Compression and behaviour change are separate.** A rewrite keeps behaviour. A behaviour change is named in the PR and decided by whoever owns that behaviour.
13. **Every "must" or "never" carries its reason, once**, in its home.
14. **Split skills only when truly independent.** Depth goes to references/ with "when to read" named in SKILL.md (AGENTS.md already enforces that every file is named).

## Two cost tiers

- **On every change (cheap, deterministic, in CI):** part A's rules that code can check run as tests:
  - the rule registry and reachability per role;
  - the size ceilings and the cloud first-message limit;
  - citations still pointing at their text;
  - files named in SKILL.md.

  The other rules sit in AGENTS.md, where both the author and the loop's verifier read them: the verifier already reviews every PR against the repo's standards, so it checks these rules too. No extra skill-specific review is added per change.
- **Periodic sweep (expensive, model-driven):** catches what tests can't: duplicates that crept in, text a role no longer needs, stale rules, layout that no longer fits, new chances to offload text to scripts.
  - Run it on a schedule (say quarterly), or when a trigger fires: a file within 10% of its ceiling, a role's loaded size up 15% since the last sweep, or a cluster of skill PRs landed.
  - A scheduled task can watch the triggers and open an issue; the sweep itself stays a deliberate run.

## B. The sweep

1. **Measure.** Loaded bytes per role and venue: host lead, cloud lead's first message, worker, cloud worker, verifier. List the sentence pins and size ceilings.
2. **Audit independently.** Two model families, each given only the skill and the code, with no anchor. Then a debate until they converge. Use the freshest skill-creator and skill-reviewer guidance.
3. **Stage 1: mechanical moves.** Move depth into references/ without rewording. Reviewed by a strong model from the other family.
4. **Stage 2: compress.** A strong model at high effort:
   - cuts duplicates, intros, cross-role leakage and stale rules;
   - converts sentence pins to registry ids;
   - offloads deterministic text to scripts;
   - writes a move map that names, for every cut: kept / moved / merged / dropped, with the reason.
5. **Independent review** by the other family. It checks:
   - rules lost, weakened or unreachable per role, cloud included;
   - test strength, by deleting a rule and checking the test fails;
   - citations, contradictions, and undeclared behaviour changes.
6. **Parallel idea round.** The other family proposes its own compression without editing. The author applies what holds.
7. **Verify on the final head** in a cloud session: the fast checks, the full test suite and the acceptance scripts, with real exit codes.
8. **Owner** decides only behaviour changes and whether to run an old-vs-new eval before the change lands.

## Open
- Where this lands. Proposal:
  - Part A lives in docs/agents/coding-standards.md, the path the loop already names (engineering-loop SKILL.md:39, verifier.md:38), so other repos get the same layout. The skill bullets now in AGENTS.md (lines 21-36) move there too, so the rules have one home. Each rule that code can check gets a test.
  - AGENTS.md imports it with a line that works both ways: an @docs/agents/coding-standards.md import, which Claude expands because CLAUDE.md imports AGENTS.md, worded so it also reads as "before changing a skill, read docs/agents/coding-standards.md" for a harness without imports.
  - The loop keeps its pointer to the file, adding "unless it is already in your context", for repos whose AGENTS.md doesn't import it.
  - Before the PR, check with one real session each: does Codex open the file from the pointer? Does Antigravity load AGENTS.md, and does it follow the import?
  - Part B goes into docs/, since it is only needed when someone runs a sweep.
  - Separate small fix: docs/agents/gatekeeper.md:81 cites a coding-standards.md this repo doesn't have.
  - Part B goes into a doc under docs/agents/.
  - It ships as its own PR after #3588, since rules 1, 2 and 6 rely on the registry test that #3588 adds.
