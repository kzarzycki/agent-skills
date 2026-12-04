# Coding standards: changing a skill

The rules for any change to a skill in this repo, which tests enforce and which the author and the loop's verifier read, and the periodic sweep that re-checks them.

## A. Rules for any change to a skill

1. **One home per rule.** Each rule is stated once; other places point to it instead of restating it. Where a rule's single home is load-bearing, a test checks it: `tests/test_check_rule_once.py` holds the loop's "a check runs only if it can fail because of the change" rule to one statement in engineering-loop's `SKILL.md`.
2. **Test what the reader actually receives.** A role reads the text its venue loads: the host lead, the cloud lead (its inlined brief), the worker, the verifier. A test that a rule reaches a role checks that role's loaded text, not only the source file, since a cloud role never opens a file its brief does not inline.
3. **Write for the reader that loads it.**
   - No role loads text it never needs: cloud-only text in cloud-only files, lead-only text out of what workers read.
   - Split by role and venue, not by topic.
4. **Cut setting and intro** that the role's brief or the context already gives.
5. **Deterministic first.**
   - If a script can compute, stamp or validate a line, field, header or check, the script does it and the prose shrinks to one line or goes.
   - Examples: the `Verifier:` signature line and the `Head:` line, which the gatekeeper's scripts read and write.
   - Prose is for judgment, not formatting.
6. **Tests pin rules, not sentences.**
   - Sentence pins freeze wording and make every rewrite grow the text. A test checks the rule and the words it cannot lose.
   - Every rule test must fail when its rule's sentence is deleted. Show it with a mutation.
7. **Tests are hypotheses.** A pin written before a layout existed is no reason to keep a worse layout: update the pin. A failing test is never deleted silently.
8. **No overfitting to one machine.**
   - Skills and scripts don't depend on optional local tools (a memory store, a specific host, local-only plugins).
   - A Claude-only hook doesn't replace prose that Codex or Gemini agents still need.
9. **Size budgets.** A file with a size cap stays under it, and growth needs a stated reason. `tests/test_script_docstring_size.py` caps a package script's module docstring; a file already over the cap may shrink, never grow.
10. **Every claim checked.** Paths, symbols, citations and "enforced by code" claims are checked against the tree. After a move, every citation still points at text that holds what it cites.
11. **Contradictions are bugs.** Two files saying different things, or text contradicting the code, gets fixed (the code usually wins), or flagged as an owner decision when the fix changes behaviour.
12. **Compression and behaviour change are separate.** A rewrite keeps behaviour. A behaviour change is named in the PR and decided by whoever owns that behaviour.
13. **Every "must" or "never" carries its reason, once**, in its home.
14. **Split skills only when truly independent.** Depth goes to `references/` with "when to read" named in `SKILL.md`: every file in a skill folder is named there (AGENTS.md, Conventions; `tests/test_skill_references.py`).

## Two cost tiers

- **On every change (cheap, deterministic, in CI):** the rules code can check run as tests:
  - files named in `SKILL.md` (`tests/test_skill_references.py`);
  - each skill's layer and the skills it may name (`tests/test_skill_layers.py`);
  - the `metadata.requires` format (`tests/test_skill_requires.py`);
  - a rule stated once (`tests/test_check_rule_once.py`);
  - script docstring size (`tests/test_script_docstring_size.py`).

  The other rules are read, not run: AGENTS.md imports this file, so the author has it, and the loop's verifier reviews every PR against `docs/agents/coding-standards.md` (engineering-loop's `verifier.md`, Method). No extra skill-specific review is added per change.
- **Periodic sweep (expensive, model-driven):** catches what tests can't: duplicates that crept in, text a role no longer needs, stale rules, layout that no longer fits, new chances to offload text to scripts.
  - Run it on a schedule (say quarterly), or when a trigger fires: a file within 10% of its cap, a role's loaded size up 15% since the last sweep, or a cluster of skill PRs landed.
  - A scheduled task can watch the triggers and open an issue; the sweep itself stays a deliberate run.

## B. The sweep

1. **Measure.** Loaded bytes per role and venue: host lead, cloud lead's first message, worker, cloud worker, verifier. List the sentence pins and size caps.
2. **Audit independently.** Two model families, each given only the skill and the code, with no anchor. Then a debate until they converge. Use the freshest skill-authoring guidance available.
3. **Stage 1: mechanical moves.** Move depth into `references/` without rewording. Reviewed by a strong model from the other family.
4. **Stage 2: compress.** A strong model at high effort:
   - cuts duplicates, intros, cross-role leakage and stale rules;
   - converts sentence pins to rule checks;
   - offloads deterministic text to scripts;
   - writes a move map that names, for every cut: kept / moved / merged / dropped, with the reason.
5. **Independent review** by the other family. It checks:
   - rules lost, weakened or unreachable per role, cloud included;
   - test strength, by deleting a rule and checking the test fails;
   - citations, contradictions, and undeclared behaviour changes.
6. **Parallel idea round.** The other family proposes its own compression without editing. The author applies what holds.
7. **Verify on the final head** in a cloud session: `mise run check-fast`, the full suite (`mise run check`) and the acceptance scripts, with real exit codes.
8. **Owner** decides only behaviour changes and whether to run an old-vs-new eval before the change lands.
