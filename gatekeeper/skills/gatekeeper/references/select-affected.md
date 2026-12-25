# select_affected.py: the tests a change affects

A selector for a repo's `checks.changed` (`checks.affected` before #4755), in any language, from targets the repo
declares. The nightly still runs the full suite, so a selection only narrows what a PR runs.

## Config

`.agents/affected-tests.yml` (or `--config <file>`; JSON works too):

```yaml
full_suite_globs: ["Package.resolved", "**/*.xcconfig", "scripts/test/**"]
ignore_globs: ["**/*.md", "docs/**"]
targets:
  - name: Core
    paths: ["Sources/Core/**", "Tests/CoreTests/**"]
    tests: [CoreTests]
    depends_on: [TestSupport]
    naming_rules:
      - source: "Sources/Core/{name}.swift"
        test: "Tests/CoreTests/{name}Tests.swift"
        suite: "CoreTests/{name}Tests"
      - source: "Tests/CoreTests/{name}Tests.swift"
        test: "Tests/CoreTests/{name}Tests.swift"
        suite: "CoreTests/{name}Tests"
  - name: TestSupport
    paths: ["Tests/Support/**"]
    tests: []
  - name: App
    paths: ["App/**"]
    tests: [AppTests]
    depends_on: [Core]
```

A TypeScript or Python target usually needs no `suite`, since the test's path is what the runner takes:

```yaml
targets:
  - name: web
    paths: ["src/**", "tests/**"]
    tests: ["tests/**/*.test.ts"]
    naming_rules:
      - {source: "src/{**dir}/{name}.ts", test: "tests/{**dir}/{name}.test.ts"}
      - {source: "tests/{**dir}/{name}.test.ts", test: "tests/{**dir}/{name}.test.ts"}
```

A changed test file selects its own suite through a rule whose `source` is the test itself, as each example
has. Match only the test naming there (`{name}Tests.swift`), so a helper beside the tests runs its whole target.
A helper that several targets' tests use belongs in its own target they `depends_on` (`TestSupport` above), or in
`full_suite_globs`: one left inside a single target's `paths` reaches only that target and its dependents.

| Key | Meaning |
|---|---|
| `full_suite_globs` | build, lock, config and shared-harness files: a change to one selects `full` |
| `ignore_globs` | files no test reads; a file here and in a target's `paths` is ignored |
| `targets[].name` | unique |
| `targets[].paths` | globs of the files the target owns; a file may belong to several |
| `targets[].tests` | the identifiers the runner takes; an entry with `*` is a glob, replaced by the files it matches |
| `targets[].depends_on` | targets whose changes also select this one, transitively; cycles are fine |
| `targets[].naming_rules` | narrows a target to single suites: `source` (a changed file), `test` (the file that must exist) and `suite` (what to select; default `test`) |

Globs are relative to the repo root. `*` and `?` stay inside one path segment, `**` crosses them, `[` is
literal, and there is no `{a,b}`: list each alternative. `*.md` is therefore the root's markdown only; write `**/*.md` for all of it. In a `naming_rules` entry
`{x}` captures part of one segment and `{**x}/` any number of directories, none included.

## What it selects

- `full`: a changed file matches `full_suite_globs`, or neither `ignore_globs` nor any target's `paths`
  (listed in `unmapped`); the config file itself changed, so a PR can't narrow its own run; git failed; no
  path arrived on stdin; a `tests` glob matches no file; or the affected targets declare no test. An invalid
  config is `full` too, and exits 2.
- `none`: nothing changed, or every changed file is ignored.
- `selected`: each target with a changed file, plus every target that depends on one. A dependent runs all its
  `tests`. A changed target that depends on no changed target, even indirectly, runs only its naming rules' suites
  when every one of its changed files exists and has a rule whose `test` file exists, else all its `tests`.

A naming rule is the repo's claim that a source file is tested only by that test file (and by dependent targets).
Where other tests of the target reach the file, leave the rule out.

## Inputs and output

`--base <ref>` takes the commits since the merge base plus uncommitted and untracked files; a renamed file counts
under both names and a deleted one still counts. A caller that pipes its own list does the same with
`git diff --name-only --no-renames`, since rename detection drops the old path. `--files <path>...`,
or one path per line on stdin, takes the paths as given, relative to the repo root.

`--format json` (default) prints `{"mode", "reason", "targets", "suites", "unmapped",
"suite_reasons", "full_files"}`: `suite_reasons` maps each selected suite to the changed files that picked it,
and `full_files` lists the files that made the run `full` (empty when no file did, as for a git failure). `lines` prints one suite
per line and `args` one shell-quoted line; `--template "--only-testing:{suite}"` wraps each (in `args`,
`"--filter {suite}"` is two arguments per suite). Both print nothing for `none` and `__FULL__`
(`--full-token` changes it) for `full`, and the reason, with one line per selected suite, on stderr.

Many runners read an empty filter as "run everything", so branch on the answer before calling one: empty output
is `none` (run nothing), `__FULL__` is `full` (run with no filter).

## Wiring it into `checks.changed`

The repo keeps a small script and names it in `.gatekeeper.yml` (`checks: {changed: sh scripts/test-changed.sh}`).
Set `SELECT_AFFECTED` to this skill's `scripts/select_affected.py` where the repo's CI and agents install it.

```sh
#!/bin/sh
set -eu
out=$(uv run "$SELECT_AFFECTED" --base "${GATE_BASE:-origin/main}" \
  --format args --template '--only-testing:{suite}')
case $out in
  '') echo 'no test affected' ;;
  __FULL__) xcodebuild test -scheme App ;;
  *) printf '%s\n' "$out" | xargs xcodebuild test -scheme App ;;
esac
```

`set -e` stops the check on a usage or config error. Pass `args` through `xargs`, which reads the quoting; an
unquoted `$out` would keep the quotes.
