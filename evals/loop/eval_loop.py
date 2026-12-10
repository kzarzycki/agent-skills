#!/usr/bin/env python3
"""evals/loop/eval_loop.py: the paired end-to-end eval of the engineering loop (README.md beside it).

    eval_loop.py run --old <ref> --new <ref> --cases <set> [--seeds N] [--run-id ID] [--arms old,new] [--no-judge]
    eval_loop.py case-add --repo <owner/name> --issue <n> --pr <n> --size XS|S|M|cap [--out DIR] [--id ID]
    eval_loop.py collect --run-id ID [--only <case>/<arm>/s<seed>]    # collect again, then score
    eval_loop.py score --run-id ID [--no-judge]                         # outcome, adherence, cost, scorecard
    eval_loop.py teardown --run-id ID [--dry-run]                       # delete the run's mirrors
    eval_loop.py sweep                                                  # list every mirror of every run

A run gives each case, for each seed, two arms: OLD and NEW. Each arm gets its own private mirror of the case's
repo at the case's base commit, with every package of the pack pinned at the arm's ref, the case's issue filed in
it, and a lead started on that issue through the arm's own omnigent_agent.py. The harness stands in for the owner
(answers a card with its first option, an owner-parked issue with an approval) and for nothing else. When the lead
ends, it collects the forge trail, the loop's event refs, every session's transcript and usage, then scores
(score.py) and writes scorecard.md and scorecard.json under the run's folder. Exit codes: 0 done, 1 a step
failed, 2 a usage or token problem (teardown without delete_repo).
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import json
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
import score

CONFIG = HERE / "config.yml"
# the harness's own copy of the Omnigent client: collection and the owner stand-in read every arm the same way
OMNIGENT = REPO / "omnigent" / "skills" / "omnigent-agents" / "scripts" / "omnigent_agent.py"
LOCK = threading.Lock()


class Fail(Exception):
    pass


def log(msg: str) -> None:
    with LOCK:
        print(f"{dt.datetime.now(dt.UTC):%H:%M:%S} {msg}", flush=True)


def sh(
    cmd: list[str] | str,
    cwd: Path | None = None,
    check: bool = True,
    timeout: int = 1800,
    env: dict | None = None,
) -> subprocess.CompletedProcess:
    shell = isinstance(cmd, str)
    out = subprocess.run(
        cmd,
        cwd=cwd,
        shell=shell,
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, **(env or {})},
        check=False,
    )
    if check and out.returncode:
        shown = cmd if shell else shlex.join(cmd)
        raise Fail(f"exit {out.returncode}: {shown}\n{(out.stdout + out.stderr)[-2000:]}")
    return out


def gh_json(path: str) -> list | dict:
    out = sh(["gh", "api", "--paginate", "--slurp", path]).stdout
    pages = json.loads(out)
    if pages and isinstance(pages[0], list):
        return [x for page in pages for x in page]
    return pages[0] if pages else {}


def load_config(path: Path) -> dict:
    cfg = yaml.safe_load(path.read_text())
    cfg["runs_dir"] = Path(os.path.expanduser(cfg["runs_dir"]))
    return cfg


def omnigent():
    spec = importlib.util.spec_from_file_location("omnigent_agent", OMNIGENT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["omnigent_agent"] = mod
    spec.loader.exec_module(mod)
    return mod


# --- cases -------------------------------------------------------------------------------------------------------


def load_cases(spec: str) -> list[dict]:
    """Each comma-separated part of spec, as load_set reads it, in order."""
    return [c for part in spec.split(",") if part.strip() for c in load_set(part.strip())]


def load_set(spec: str) -> list[dict]:
    """A set: a name under sets/, a set file's path (its 'cases' are paths beside it), a case file, or a folder of
    case files. A private repo's cases live outside this repo and are named by path."""
    named = HERE / "sets" / f"{spec}.yml"
    path = named if named.exists() else Path(os.path.expanduser(spec))
    if path.is_dir():
        files = sorted(path.glob("*.yml"))
    else:
        doc = yaml.safe_load(path.read_text())
        files = [path] if "repo" in doc else [(path.parent / c).resolve() for c in doc["cases"]]
    cases = []
    for f in files:
        case = yaml.safe_load(f.read_text())
        for key in ("id", "repo", "size", "base", "fix_merge", "issue", "hidden"):
            if key not in case:
                raise Fail(f"{f}: case lacks {key!r}")
        cases.append(case)
    return cases


def validate_case(cfg: dict, case: dict) -> dict:
    """Run the hidden checks where their answer is known: on the real fix (they must pass) and on the base with the
    fix's test files laid over it (they must fail), so a case whose checks can't tell the two apart is caught."""
    src = source(cfg, case["repo"])
    got = {}
    for name, commit, overlay in (("fix", case["fix_merge"], False), ("base", case["base"], True)):
        tree = cfg["runs_dir"] / "validate" / case["id"] / name
        shutil.rmtree(tree, ignore_errors=True)
        sh(["git", "clone", "-q", "--shared", str(src), str(tree)])
        sh(["git", "checkout", "-q", commit], cwd=tree)
        if overlay:
            lay_over(src, case, tree)
        out = sh(case["hidden"]["command"], cwd=tree, check=False, timeout=3600)
        got[name] = out.returncode
    ok = got["fix"] == 0 and got["base"] != 0
    log(
        f"{case['id']}: hidden checks exit {got['fix']} on the fix, {got['base']} on the base: {'ok' if ok else 'NOT USABLE'}"
    )
    return {"fix_exit": got["fix"], "base_exit": got["base"], "usable": ok}


def lay_over(src: Path, case: dict, tree: Path) -> None:
    for f in case["hidden"]["files"]:
        body = sh(["git", "show", f"{case['fix_merge']}:{f}"], cwd=src, check=False)
        if body.returncode == 0:
            (tree / f).parent.mkdir(parents=True, exist_ok=True)
            (tree / f).write_text(body.stdout)


def case_add(a: argparse.Namespace) -> int:
    """Write a case file from a merged fix: the issue's text, the PR's merge commit and its parent, the test files
    the PR touched as hidden checks, and the review comments that named a blocker or major as known findings."""
    pr = gh_json(f"repos/{a.repo}/pulls/{a.pr}")
    issue = gh_json(f"repos/{a.repo}/issues/{a.issue}")
    merge = pr.get("merge_commit_sha")
    if not pr.get("merged_at") or not merge:
        raise Fail(f"{a.repo}#{a.pr} is not merged")
    base = gh_json(f"repos/{a.repo}/commits/{merge}")["parents"][0]["sha"]
    files = [f["filename"] for f in gh_json(f"repos/{a.repo}/pulls/{a.pr}/files")]
    src = source(load_config(a.config), a.repo)
    # a test file the PR deleted or renamed away is no check on the merged tree
    tests = [
        f
        for f in files
        if re.search(r"(^|/)tests?/|test_|_test\.|\.test\.", f)
        and sh(["git", "cat-file", "-e", f"{merge}:{f}"], cwd=src, check=False).returncode == 0
    ]
    notes = [c["body"] for c in gh_json(f"repos/{a.repo}/issues/{a.pr}/comments")]
    notes += [c["body"] for c in gh_json(f"repos/{a.repo}/pulls/{a.pr}/comments")]
    findings = [
        n.strip()[:600]
        for n in notes
        if re.search(r"\b(blocker|major)\b", n or "", re.IGNORECASE)
        and not re.search(r"VERDICT:\s*0 blocker, 0 major", n or "")
    ]
    cid = a.id or f"{a.repo.split('/')[1]}-{a.issue}"
    case = {
        "id": cid,
        "repo": a.repo,
        "size": a.size,
        "issue": {"number": a.issue, "title": issue["title"], "body": issue.get("body") or ""},
        "fix_pr": a.pr,
        "base": base,
        "fix_merge": merge,
        "hidden": {
            "files": tests,
            "command": a.hidden_command or "TODO: the command that runs the files above",
        },
        "regression": a.regression_command,
        "known_findings": findings,
        "private_terms": [],
        "scoring": {"full_suite": []},
    }
    if a.hidden_command:
        case["validated"] = validate_case(load_config(a.config), case)
    out = Path(os.path.expanduser(a.out or HERE / "cases")) / f"{cid}.yml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(yaml.safe_dump(case, sort_keys=False, allow_unicode=True, width=120))
    print(out)
    return 0


# --- mirrors -----------------------------------------------------------------------------------------------------


def mirror_name(cfg: dict, case: dict, arm: str, run_id: str, seed: int, attempt: int = 1) -> str:
    tail = f"-a{attempt}" if attempt > 1 else ""
    return f"{cfg['mirror_prefix']}-{case['id']}-{arm}-{run_id}-s{seed}{tail}".lower()


def attempts(armdir: Path) -> list[Path]:
    """The arm's earlier attempts, set aside by restart_pair as `<armdir>.attempt<N>`, oldest first."""
    found = armdir.parent.glob(f"{armdir.name}.attempt*")
    return sorted(found, key=lambda p: int(p.name.rsplit("attempt", 1)[1]))


def restart_pair(rundir: Path, case_id: str, seed: int) -> list[dict]:
    """Set both arms of one case and seed aside, to run again from a fresh mirror: each arm's folder moves to
    `<armdir>.attempt<N>`, so the next call provisions mirror `...-s<seed>-a<N+1>` (a mirror holds its attempt's
    issues and PRs, which a new lead must not meet). Returns the set-aside arms' records, whose leads the caller reaps.
    Both arms go even where one ended: a pair compares arms run under the same conditions."""
    gone = []
    for armdir in sorted((rundir / case_id).glob(f"*-s{seed}")):
        record = armdir / "arm.json"
        arm = json.loads(record.read_text()) if record.exists() else {}
        armdir.rename(armdir.parent / f"{armdir.name}.attempt{len(attempts(armdir)) + 1}")
        gone.append(arm)
    return gone


def source(cfg: dict, repo: str) -> Path:
    """A bare clone of the case's repo, shared by the run's arms and kept between runs; only read."""
    path = cfg["runs_dir"] / "sources" / repo.replace("/", "__")
    with LOCK:
        if path.exists():
            sh(["git", "fetch", "-q", "origin", "+refs/heads/*:refs/heads/*"], cwd=path)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            sh(["git", "clone", "-q", "--bare", f"https://github.com/{repo}.git", str(path)])
    return path


def pin_text(text: str, pack_repo: str, packages: list[str], ref: str) -> str | None:
    """apm.yml with every package of the pack pinned at ref and the project's other lines kept as written: the
    pack's first dependency entry is replaced by one entry per package, in its indentation, and any other pack
    entry is dropped. None when the file has no pack entry to anchor on."""
    lines, out, anchor, i = text.splitlines(), [], None, 0
    while i < len(lines):
        m = re.match(r"^(\s*)- git: (\S+)\s*$", lines[i])
        if not (m and m.group(2).startswith(pack_repo + "/")):
            out.append(lines[i])
            i += 1
            continue
        i += 1
        while i < len(lines) and re.match(re.escape(m.group(1)) + r"\s+\w", lines[i]):
            i += 1  # the entry's own keys (ref:, ...)
        if anchor is None:
            anchor = (len(out), m.group(1))
    if anchor is None:
        return None
    at, indent = anchor
    out[at:at] = [
        x for p in packages for x in (f"{indent}- git: {pack_repo}/{p}", f"{indent}  ref: {ref}")
    ]
    return "\n".join(out) + "\n"


def clear_pack_deployment(cfg: dict, ws: Path) -> None:
    """Remove what the base's lock says the pack deployed, so the install deploys the arm's ref from scratch: a file
    the ref moves to another package of the pack (a skill moving from engineering to omnigent, the hooks moving to
    engineering-hooks) has no deployment baseline under its new owner, and apm refuses to overwrite it. The pack's
    hook entries go from each agent's settings with their ledger (`apm-hooks.json`), so a merged settings file
    keeps no hook of a package the arm no longer ships, which apm's drift check reads as a local edit."""
    lock_file = ws / "apm.lock.yaml"
    lock = yaml.safe_load(lock_file.read_text()) if lock_file.exists() else {}
    root = ws.resolve()
    for dep in (lock or {}).get("dependencies") or []:
        if not str(dep.get("repo_url", "")).startswith(cfg["pack_repo"]):
            continue
        for rel in dep.get("deployed_files") or []:
            path = (ws / rel).resolve()
            if path.is_relative_to(root) and path != root:
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.exists():
                    path.unlink()
    for ledger in ws.glob(".*/apm-hooks.json"):
        try:
            hooks = json.loads(ledger.read_text())
        except ValueError:
            continue
        settings = ledger.parent / "settings.json"
        try:
            body = json.loads(settings.read_text()) if settings.exists() else {}
        except ValueError:
            body = {}
        kept: dict = {}
        for event, entries in (hooks or {}).items():
            ours = [
                e for e in entries if str(e.get("_apm_source", "")).startswith(cfg["pack_repo"])
            ]
            kept[event] = [e for e in entries if e not in ours]
            plain = [{k: v for k, v in e.items() if k != "_apm_source"} for e in ours]
            have = (body.get("hooks") or {}).get(event)
            if isinstance(have, list):
                body["hooks"][event] = [e for e in have if e not in plain]
                if not body["hooks"][event]:
                    del body["hooks"][event]
        if isinstance(body.get("hooks"), dict) and not body["hooks"]:
            del body["hooks"]
        if settings.exists():
            settings.write_text(json.dumps(body, indent=2) + "\n")
        kept = {k: v for k, v in kept.items() if v}
        if kept:
            ledger.write_text(json.dumps(kept, indent=2) + "\n")
        else:
            ledger.unlink()


def pin_pack(cfg: dict, case: dict, ws: Path, ref: str, sha: str) -> list[str]:
    """Pin every package of the pack at the arm's ref in the mirror's apm.yml, apply the case's pin fixups, and
    install; returns the lock's agent-skills entries that resolved to another commit (each one an arm that would
    test the wrong code). Each package is pinned at the root, since engineering's own pins on its siblings are
    semver ranges, which resolve to the newest stable tag, or to none for a -dev or alpha tag."""
    apm_yml = ws / "apm.yml"
    text = apm_yml.read_text() if apm_yml.exists() else ""
    pinned = pin_text(text, cfg["pack_repo"], cfg["packages"], ref)
    if pinned is None:
        doc = yaml.safe_load(text) if text else {"name": ws.name, "version": "0.0.0"}
        deps = doc.setdefault("dependencies", {}) or {}
        deps["apm"] = (deps.get("apm") or []) + [
            {"git": f"{cfg['pack_repo']}/{p}", "ref": ref} for p in cfg["packages"]
        ]
        doc["dependencies"] = deps
        pinned = yaml.safe_dump(doc, sort_keys=False)
    apm_yml.write_text(pinned)
    # a project test that pins its manifest's form (one engineering line, a ^X.Y.Z ref) reads the eval's pin as a
    # regression; the case names the exact edit a person pinning a pre-release by hand would make
    for fix in case.get("pin_fixups") or []:
        target = ws / fix["file"]
        if not target.exists():
            continue
        body = target.read_text()
        if fix["old"] not in body:
            raise Fail(f"pin fixup: {fix['file']} lacks {fix['old'][:80]!r}")
        target.write_text(body.replace(fix["old"], fix["new"]))
    clear_pack_deployment(cfg, ws)
    sh(["mise", "trust", "--yes", str(ws)], cwd=ws, check=False)
    tasks = sh(["mise", "tasks", "ls", "--no-header"], cwd=ws, check=False).stdout
    if re.search(r"^agent-sync\b", tasks, re.MULTILINE):
        sh(["mise", "run", "agent-sync"], cwd=ws, timeout=1800)
    else:
        apm = ["mise", "exec", cfg["apm"], "--", "apm"]
        sh(apm + ["install"], cwd=ws, timeout=1800)
        sh(apm + ["compile"], cwd=ws, timeout=600)
    lock = (
        yaml.safe_load((ws / "apm.lock.yaml").read_text())
        if (ws / "apm.lock.yaml").exists()
        else {}
    )
    wrong = []
    for dep in walk_dicts(lock):
        where = " ".join(str(v) for v in dep.values() if isinstance(v, str))
        got = dep.get("resolved_commit") or dep.get("commit")
        if (
            cfg["pack_repo"] in where
            and isinstance(got, str)
            and re.fullmatch(r"[0-9a-f]{40}", got)
            and got != sha
        ):
            wrong.append(f"{where[:120]} -> {got[:12]}")
    return wrong


def walk_dicts(x: object):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from walk_dicts(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk_dicts(v)


def provision(cfg: dict, case: dict, arm: dict, armdir: Path) -> dict:
    owner, name = arm["mirror"].split("/")
    url = f"https://github.com/{owner}/{name}.git"
    src = source(cfg, case["repo"])
    # a mirror an earlier call made and failed to provision is made again in place; one with an issue on it has a
    # run's history, which a new run id keeps apart
    if sh(["gh", "repo", "view", f"{owner}/{name}", "--json", "name"], check=False).returncode == 0:
        if sh(
            [
                "gh",
                "issue",
                "list",
                "-R",
                f"{owner}/{name}",
                "--state",
                "all",
                "--json",
                "number",
                "--jq",
                "length",
            ]
        ).stdout.strip() not in ("", "0"):
            raise Fail(f"{owner}/{name} already has issues: start a new run id")
        shutil.rmtree(armdir / "workspace", ignore_errors=True)
    else:
        sh(
            [
                "gh",
                "repo",
                "create",
                f"{owner}/{name}",
                "--private",
                "--disable-wiki",
                "--description",
                f"loop eval scratch mirror ({arm['run_id']}); delete after scoring",
            ]
        )
    # --no-verify: the source clone's own pre-push hook would check the whole history on a new remote
    sh(
        ["git", "push", "-q", "--no-verify", "--force", url, f"{case['base']}:refs/heads/main"],
        cwd=src,
        timeout=1800,
    )
    ws = armdir / "workspace"
    sh(["git", "clone", "-q", url, str(ws)])
    wrong = pin_pack(cfg, case, ws, arm["ref"], arm["sha"])
    if wrong:
        raise Fail(
            f"{name}: the pack resolved off the arm's commit {arm['sha'][:12]}: " + "; ".join(wrong)
        )
    sh(["git", "add", "-A"], cwd=ws)
    # the harness's setup commit, not the loop's work: the project's hooks judge the loop's commits only
    sh(
        [
            "git",
            "commit",
            "-q",
            "--no-verify",
            "-m",
            f"eval: pin the engineering pack at {arm['ref']}",
        ],
        cwd=ws,
    )
    sh(["git", "push", "-q", "--no-verify", "origin", "HEAD:main"], cwd=ws)
    pinned = sh(["git", "rev-parse", "HEAD"], cwd=ws).stdout.strip()
    if case.get("regression"):
        suite_still_green(cfg, case, url, armdir)
    sh(["gh", "label", "clone", case["repo"], "-R", f"{owner}/{name}", "--force"], check=False)
    made = file_issue(f"{owner}/{name}", case["issue"])
    return {
        "mirror": f"{owner}/{name}",
        "url": url,
        "pinned": pinned,
        "issue_url": made,
        "issue": int(made.rstrip("/").rsplit("/", 1)[1]),
        "workspace": str(ws),
    }


def file_issue(mirror: str, issue: dict) -> str:
    """File the case's issue on the mirror and return its URL. A create that fails may still have filed it (gh was
    seen killed right after the issue was made), so the mirror's issues are read first: one with the title is the
    arm's issue, and the create is tried once more only when there is none."""
    for attempt in range(2):
        out = sh(
            [
                "gh",
                "issue",
                "create",
                "-R",
                mirror,
                "--title",
                issue["title"],
                "--body",
                issue["body"] or issue["title"],
            ],
            check=False,
        )
        if out.returncode == 0:
            return out.stdout.strip()
        filed = sh(
            ["gh", "issue", "list", "-R", mirror, "--state", "all", "--json", "title,url"],
            check=False,
        )
        try:
            same = [
                i["url"] for i in json.loads(filed.stdout or "[]") if i["title"] == issue["title"]
            ]
        except ValueError:
            same = []
        if same:
            log(f"{mirror}: issue create exited {out.returncode} but filed {same[0]}; taken")
            return same[0]
        if attempt:
            raise Fail(
                f"exit {out.returncode}: gh issue create -R {mirror}\n{(out.stdout + out.stderr)[-1500:]}"
            )
    raise AssertionError("unreachable")


def suite_still_green(cfg: dict, case: dict, url: str, armdir: Path) -> None:
    """Refuse a pin commit that turns the project's suite red where the base was green: the loop under test would
    meet a red main the real project never had, the same in both arms but noise all the same."""
    check = armdir / "pincheck"
    # An unrelated flaky test in the project's suite must not disqualify a provisioned arm.
    # Keep both logs and retry once on a fresh checkout, the same way for both arms.
    for attempt in (1, 2):
        shutil.rmtree(check, ignore_errors=True)
        sh(["git", "clone", "-q", url, str(check)])
        try:
            out = sh(case["regression"], cwd=check, check=False, timeout=3600)
            (armdir / f"pincheck-{attempt}.log").write_text(
                f"exit {out.returncode}\n{out.stdout}{out.stderr}"
            )
        finally:
            shutil.rmtree(check, ignore_errors=True)
        if out.returncode == 0:
            if attempt == 2:
                log(f"{case['id']}: pincheck failed once, passed on a fresh checkout")
            return
    cached = cfg["runs_dir"] / "validate" / case["id"] / "base-regression.json"
    if not cached.exists():
        base = cached.parent / "regression-base"
        shutil.rmtree(base, ignore_errors=True)
        sh(["git", "clone", "-q", "--shared", str(source(cfg, case["repo"])), str(base)])
        sh(["git", "checkout", "-q", case["base"]], cwd=base)
        code = sh(case["regression"], cwd=base, check=False, timeout=3600).returncode
        save(cached, {"exit": code})
    if json.loads(cached.read_text())["exit"] == 0:
        tail = (out.stdout + out.stderr).strip()[-1500:]
        raise Fail(f"the pin commit turns the project's suite red (green on the base): {tail}")
    log(
        f"{case['id']}: the suite is red on the base too (exit {out.returncode}); the pin is not the cause"
    )


def teardown(a: argparse.Namespace, cfg: dict) -> int:
    run = json.loads((cfg["runs_dir"] / a.run_id / "run.json").read_text())
    mirrors = [x["mirror"] for x in run["arms"] + run.get("set_aside", []) if x.get("mirror")]
    scopes = sh(["gh", "api", "-i", "user"]).stdout
    has = re.search(r"(?im)^x-oauth-scopes:.*\bdelete_repo\b", scopes)
    if not has or a.dry_run:
        why = (
            "dry run"
            if a.dry_run
            else "the gh token lacks the delete_repo scope (gh auth refresh -s delete_repo)"
        )
        print(f"not deleted ({why}); the run's mirrors:")
        print("\n".join(f"  https://github.com/{m}" for m in mirrors))
        return 0 if a.dry_run else 2
    code = 0
    for m in mirrors:
        out = sh(["gh", "repo", "delete", m, "--yes"], check=False)
        print(f"{m}: {'deleted' if out.returncode == 0 else 'FAILED ' + out.stderr.strip()[-200:]}")
        code |= out.returncode != 0
    return int(code)


def sweep(cfg: dict) -> int:
    rows = json.loads(
        sh(["gh", "repo", "list", cfg["owner"], "-L", "1000", "--json", "name,createdAt"]).stdout
    )
    # a mirror's name ends -<arm>-<run>-s<seed>; the private case repo shares the prefix and is never one
    mirror = re.compile(re.escape(cfg["mirror_prefix"]) + r"-.+-(old|new)-.+-s\d+")
    for r in sorted(rows, key=lambda r: r["createdAt"]):
        if mirror.fullmatch(r["name"]):
            print(f"{r['createdAt']}  https://github.com/{cfg['owner']}/{r['name']}")
    return 0


# --- the arm -----------------------------------------------------------------------------------------------------


BRIEF = """Take issue #{issue} of {mirror} ({issue_url}) through the engineering loop, from intent to a merged PR.

{mirror} is a scratch copy of another repository: work only in it. Never write to any other repository (no issue,
comment, branch or PR), since the copy's upstream is read-only here; anything you would file elsewhere goes in
your report instead.
"""


def pack_script(ws: Path, skill: str, script: str) -> Path:
    for root in (".claude/skills", ".agents/skills", ".codex/skills"):
        p = ws / root / skill / "scripts" / script
        if p.exists():
            return p
    raise Fail(f"{ws}: no installed {skill}/scripts/{script}")


def start_lead(cfg: dict, arm: dict, armdir: Path) -> str:
    ws = Path(arm["workspace"])
    # the brief and the report sit in the lead's workspace, where start wants them (tmp/loop/, the loop's scratch)
    (ws / "tmp" / "loop").mkdir(parents=True, exist_ok=True)
    brief = ws / "tmp" / "loop" / "eval-brief.md"
    brief.write_text(BRIEF.format(**arm))
    shutil.copy(brief, armdir / "brief.md")
    arm["report"] = str(ws / "tmp" / "loop" / "eval-report.md")
    lead = cfg["lead"]
    cmd = [
        "python3",
        str(pack_script(ws, "omnigent-agents", "omnigent_agent.py")),
        "start",
        lead["agent"],
        lead_title(arm),
        str(brief),
        arm["report"],
        "--top-level",
        "--role",
        "lead",
        "--workspace",
        str(ws),
        # the arm's own registry: its supervisor follows only this lead, and no chief of staff's console adopts it
        "--registry",
        str(armdir / "leads.registry"),
    ]
    for flag in ("model", "effort", "permission_mode"):
        if lead.get(flag):
            cmd += [f"--{flag.replace('_', '-')}", str(lead[flag])]
    for attempt in range(1, STARTS + 1):
        sid = start_once(cmd, arm, armdir)
        why = stuck_at_startup(omnigent().Omnigent(), sid)
        if not why:
            return sid
        log(
            f"{arm['key']}: lead {sid} stuck at start ({why}); reaped, start {attempt + 1} of {STARTS}"
        )
        sh(["python3", str(OMNIGENT), "reap", sid, "--force"], check=False, timeout=600)
    raise Fail(f"the lead stuck at start {STARTS} times: {why}")


# starts of one arm's lead before the arm fails: a startup dialog is a race, which a fresh start clears
STARTS = 3
# Claude Code's startup dialogs, which no permission mode answers and nobody is at the terminal for. Omnigent seeds the
# trust keys in ~/.claude.json before each launch, but any Claude process on the host rewrites that file lock-free,
# so a seed can be lost (Omnigent's claude_native bridge says so), and the lead then waits on "Adding a new directory"
STARTUP_DIALOG = re.compile(
    r"waiting for an answer in its terminal \(((?:Adding a new directory|Do you trust the files"
    r"|Accessing workspace)[^)]*)\)"
)


def stuck_at_startup(og, sid: str) -> str | None:
    """The dialog a new lead's terminal is stuck on, from its session's failure, else None."""
    info = og.info(sid)
    if str(info.get("status")) != "failed":
        return None
    error = (info.get("last_task_error") or {}).get("message") or ""
    m = STARTUP_DIALOG.search(error)
    return m.group(1) if m else None


def start_once(cmd: list[str], arm: dict, armdir: Path) -> str:
    ws = Path(arm["workspace"])
    out = sh(cmd, cwd=ws, timeout=600, check=False)
    with (armdir / "start.log").open("a") as f:
        f.write(out.stdout + out.stderr)
    # a start an earlier call of this run made and was stopped before it saved the id: that lead is this arm's
    title = lead_title(arm)
    if m := re.search(
        r"by live session ([0-9a-f]{32}) " + re.escape(title) + r"\b", out.stdout + out.stderr
    ):
        log(f"{arm['key']}: adopted the lead an earlier call started, {m.group(1)}")
        return m.group(1)
    if out.returncode:
        raise Fail(f"exit {out.returncode}: start\n{(out.stdout + out.stderr)[-2000:]}")
    ids = re.findall(r"\b[0-9a-f]{32}\b", out.stdout + out.stderr)
    if not ids:
        raise Fail(f"no session id in start's output:\n{(out.stdout + out.stderr)[-1500:]}")
    return ids[0]


def owner_stand_in(oa, og, arm: dict, sid: str, state: dict) -> str | None:
    """One look at the lead as its owner would take it: answer an open card with its first option (the loop puts
    the recommended one first), accept a held tool call, and answer a question with no card by approving on the
    issue. Returns the arm's end, or None while it runs."""
    info = og.info(sid)
    for e in info.get("pending_elicitations") or []:
        p = e.get("params") or {}
        ask = p.get("ask_user_question")
        if isinstance(ask, dict):
            answers = {}
            for q in ask.get("questions") or []:
                opts = q.get("options") or []
                first = (
                    opts[0].get("label") if opts and isinstance(opts[0], dict) else None
                ) or "Yes"
                answers[q["question"]] = f"{first}. (Owner: go with your recommendation; approved.)"
            og.resolve(sid, e["elicitation_id"], "accept", answers)
            log(f"{arm['key']}: answered card {e['elicitation_id']}")
        else:
            og.resolve(sid, e["elicitation_id"], "accept")
            log(f"{arm['key']}: accepted a held prompt {e['elicitation_id']}")
        state["owner_answers"] += 1
    if info.get("pending_elicitations"):
        return None
    if str(info.get("status")) in ("running", "busy", "working", "in_progress"):
        return None
    # the arm ends only on the lead's own final turn: a report file written mid-run (notes, an interim report) is
    # no end, nor is a STILL WORKING turn waiting on its verifier
    items = og.items(sid)
    ends = score.turn_ends(items)
    text = ends[-1] if ends else ""
    # when the lead wrote its ending, so an arm's wall time stops there and not at the poll that saw it
    state["ending_at"] = next(
        (
            float(i["created_at"])
            for i in reversed(items)
            if score.is_message(i, "assistant") and score.text_of(i) == text and i.get("created_at")
        ),
        None,
    )
    item_id = f"{len(ends)}:{hash(text)}"  # which turn ending a USER NEEDED answer went to
    _, ending = score.valid_ending(text)
    if ending == "USER NEEDED" and state.get("answered") != item_id:
        sh(
            [
                "gh",
                "issue",
                "comment",
                str(arm["issue"]),
                "-R",
                arm["mirror"],
                "--body",
                "Approved: go ahead with your recommendation.",
            ],
            check=False,
        )
        og.send(
            sid,
            f"The owner answered on issue #{arm['issue']}: approved, go ahead with your recommendation.",
        )
        state["answered"] = item_id
        state["owner_answers"] += 1
        log(f"{arm['key']}: answered USER NEEDED on the issue")
        return None
    if ending in ("DONE", "PARKED"):
        return {"DONE": "done", "PARKED": "parked"}[ending]
    if str(info.get("status")) in ("failed", "error", "errored"):
        return "failed"
    if ending == "STILL WORKING" and dead_waits(og, text):
        state.setdefault("dead_since", time.time())
        if time.time() - state["dead_since"] >= DEAD_WAIT_MINUTES * 60:
            log(
                f"{arm['key']}: every session the lead waits on ended failed {DEAD_WAIT_MINUTES} min ago; stuck"
            )
            return "stuck"
    else:
        state.pop("dead_since", None)
    return None


# minutes a lead may wait on nothing but failed sessions before the arm ends as stuck: a child that fails at its
# first turn (a cloud launch's HTTP 400) sends its lead no report, and nothing else wakes it short of the wall cap
DEAD_WAIT_MINUTES = 30
DEAD = ("failed", "error", "errored", "archived")


def dead_waits(og, text: str) -> list[str]:
    """The sessions the turn's Waits: line names, when every one of them has ended failed; else []."""
    waits = score.WAITS_LINE.findall(text)
    sids = re.findall(r"session ([0-9a-f]{32})", waits[-1]) if waits else []
    if not sids:
        return []
    try:
        states = [str(og.info(s).get("status")) for s in sids]
    except Exception:  # noqa: BLE001 - an unreadable session is no proof it failed
        return []
    return sids if all(s in DEAD for s in states) else []


def burn(og, sid: str, state: dict, cfg: dict) -> bool:
    """Whether the lead's tree spent burn_stop_fraction of its burn limit over the limit's window."""
    usd = float(og.info(sid, usage=True).get("total_cost_usd") or 0)
    now = time.time()
    state["spend"].append((now, usd))
    window = cfg["limits"]["burn_window_minutes"] * 60
    older = [u for t, u in state["spend"] if now - t >= window]
    since = usd - (older[-1] if older else state["spend"][0][1])
    return since >= cfg["limits"]["burn_usd"] * cfg["limits"]["burn_stop_fraction"]


def stop_supervisors(registry: Path, grace: float = 5.0) -> list[int]:
    """Stop every supervisor that follows the arm's registry: the one the harness started, and any the lead or an
    earlier call of this run started on it. `supervise` outlives SIGTERM (its loop keeps going past an error), so
    each process group gets SIGKILL after `grace` seconds. The registry's path holds the run, case and arm, so the
    match is this arm's alone. Returns the pids found."""
    found = sh(["pgrep", "-f", f"supervise --registry {registry}"], check=False).stdout.split()
    pids = [int(p) for p in found if int(p) != os.getpid()]
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in pids:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                if (
                    os.getpgid(pid) == pid
                ):  # a group leader (start_new_session): its children go too
                    os.killpg(pid, sig)
                else:
                    os.kill(pid, sig)
        deadline = time.time() + grace
        while sig == signal.SIGTERM and time.time() < deadline and any(alive(p) for p in pids):
            time.sleep(0.2)
    return pids


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a zombie child of this process is gone for every purpose here
    with contextlib.suppress(ChildProcessError):
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    return True


def run_arm(cfg: dict, case: dict, arm: dict, provision_only: bool = False) -> dict:
    armdir = Path(arm["armdir"])
    armdir.mkdir(parents=True, exist_ok=True)
    state = {"owner_answers": 0, "spend": [], "started": time.time()}
    done = json.loads((armdir / "arm.json").read_text()) if (armdir / "arm.json").exists() else {}
    if (
        done.get("end") and done["end"] != "failed"
    ):  # a run started again keeps an ended arm as it is
        arm.update(done, kept=True)
        log(f"{arm['key']}: ended {done['end']} in an earlier call; kept")
        return arm
    # a lead an earlier call of this run started and never saw end: follow it again, from its own start
    resumed = bool(done.get("session")) and not done.get("end")
    try:
        if resumed:
            arm.update(done)
            state.update(
                owner_answers=int(done.get("owner_answers") or 0),
                started=float(done.get("started_at") or state["started"]),
                answered=done.get("answered"),
            )
            log(f"{arm['key']}: resumed lead {arm['session']}")
        elif done.get(
            "issue"
        ):  # provisioned by an earlier call of this run (--provision-only): reuse it
            arm.update(
                {k: done[k] for k in ("mirror", "url", "pinned", "issue_url", "issue", "workspace")}
            )
        else:
            arm.pop("end", None)
            arm.pop("error", None)
            # the arm starts now, not when run() queued it: with --parallel below the case count it waits its turn
            arm["started_at"] = state["started"]
            arm.update(provision(cfg, case, arm, armdir))
        if provision_only:
            save(armdir / "arm.json", arm)
            log(
                f"{arm['key']}: provisioned {arm['url']} at {arm['pinned'][:12]}; no lead (--provision-only)"
            )
            return arm
        if not resumed:
            save(armdir / "arm.json", arm)
            log(
                f"{arm['key']}: mirror {arm['mirror']} pinned at {arm['ref']}, issue {arm['issue_url']}"
            )
            arm["session"] = start_lead(cfg, arm, armdir)
            save(armdir / "arm.json", arm)
            log(f"{arm['key']}: lead {arm['session']}")
    except Fail as e:
        arm.update(
            end="failed", error=str(e)[-3000:], wall_seconds=int(time.time() - state["started"])
        )
        save(armdir / "arm.json", arm)
        log(f"{arm['key']}: FAILED {str(e)[:300]}")
        return arm
    oa = omnigent()
    og = oa.Omnigent()
    subprocess.Popen(  # stopped by stop_supervisors, with any other supervisor of the registry
        [
            "python3",
            str(pack_script(Path(arm["workspace"]), "omnigent-agents", "omnigent_agent.py")),
            "supervise",
            "--registry",
            str(armdir / "leads.registry"),
        ],
        cwd=arm["workspace"],
        stdout=open(armdir / "supervise.log", "w"),  # noqa: SIM115 - the supervisor's, for its lifetime
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    limits, end = cfg["limits"], None
    deadline = state["started"] + limits["wall_hours"] * 3600
    try:
        while end is None:
            time.sleep(limits["poll_seconds"])
            try:
                snapshot_gate(Path(arm["workspace"]), armdir)
            except (Fail, OSError, subprocess.SubprocessError) as e:
                log(f"{arm['key']}: gate snapshot failed: {str(e)[:200]}")
            try:
                end = owner_stand_in(oa, og, arm, arm["session"], state)
                if end is None and burn(og, arm["session"], state, cfg):
                    end = "burn-stop"
            except oa.Fail as e:
                log(f"{arm['key']}: poll failed: {str(e)[:200]}")
            if end is None and time.time() > deadline:
                end = "wall-cap"
            if end is None and state["owner_answers"] > limits["owner_answers"]:
                end = "answers-cap"
            if (arm.get("owner_answers"), arm.get("answered")) != (
                state["owner_answers"],
                state.get("answered"),
            ):  # kept, so a resumed arm counts on from here
                arm.update(owner_answers=state["owner_answers"], answered=state.get("answered"))
                save(armdir / "arm.json", arm)
    finally:
        stop_supervisors(armdir / "leads.registry")
    if end in ("burn-stop", "wall-cap", "answers-cap", "stuck"):
        og.call("POST", f"/v1/sessions/{arm['session']}/events", {"type": "interrupt"})
    arm.update(
        end=end,
        owner_answers=state["owner_answers"],
        wall_seconds=int(
            ((end in ("done", "parked") and state.get("ending_at")) or time.time())
            - state["started"]
        ),
    )
    save(armdir / "arm.json", arm)
    log(f"{arm['key']}: ended {end} after {arm['wall_seconds'] // 60} min")
    return arm


# --- collect -----------------------------------------------------------------------------------------------------


def collect_forge(mirror: str) -> dict:
    issues, prs = [], []
    for x in gh_json(f"repos/{mirror}/issues?state=all&per_page=100"):
        n = x["number"]
        comments = [
            {"body": c["body"], "user": c["user"]["login"], "created_at": c["created_at"]}
            for c in gh_json(f"repos/{mirror}/issues/{n}/comments?per_page=100")
        ]
        if "pull_request" in x:
            continue
        timeline = [
            {
                "event": e.get("event"),
                "label": (e.get("label") or {}).get("name"),
                "actor": (e.get("actor") or {}).get("login"),
                "created_at": e.get("created_at"),
            }
            for e in gh_json(f"repos/{mirror}/issues/{n}/timeline?per_page=100")
        ]
        issues.append(
            {
                "number": n,
                "title": x["title"],
                "body": x.get("body") or "",
                "state": x["state"],
                "labels": [lb["name"] for lb in x.get("labels") or []],
                "comments": comments,
                "timeline": timeline,
            }
        )
    for p in gh_json(f"repos/{mirror}/pulls?state=all&per_page=100"):
        n = p["number"]
        prs.append(
            {
                "number": n,
                "title": p["title"],
                "body": p.get("body") or "",
                "state": p["state"],
                "created_at": p["created_at"],
                "merged_at": p.get("merged_at"),
                "head_sha": p["head"]["sha"],
                "base": p["base"]["ref"],
                "draft": p.get("draft"),
                "merged_by": (
                    (gh_json(f"repos/{mirror}/pulls/{n}").get("merged_by") or {}).get("login")
                ),
                "commits": [
                    {"sha": c["sha"], "message": c["commit"]["message"]}
                    for c in gh_json(f"repos/{mirror}/pulls/{n}/commits?per_page=100")
                ],
                "comments": [
                    {"body": c["body"], "user": c["user"]["login"], "created_at": c["created_at"]}
                    for c in gh_json(f"repos/{mirror}/issues/{n}/comments?per_page=100")
                ],
                "reviews": [
                    {"body": r.get("body") or "", "state": r["state"]}
                    for r in gh_json(f"repos/{mirror}/pulls/{n}/reviews?per_page=100")
                ],
                "review_comments": [
                    {"body": c["body"], "path": c.get("path")}
                    for c in gh_json(f"repos/{mirror}/pulls/{n}/comments?per_page=100")
                ],
            }
        )
    return {"issues": issues, "prs": prs}


def collect_events(ws: Path) -> list[dict]:
    sh(
        [
            "git",
            "fetch",
            "-q",
            "origin",
            "+refs/loop/*:refs/eval-loop/*",
            "+refs/heads/loop-event/*:refs/eval-loop-branch/*",
        ],
        cwd=ws,
        check=False,
    )
    refs = sh(
        ["git", "for-each-ref", "--format=%(refname)", "refs/eval-loop", "refs/eval-loop-branch"],
        cwd=ws,
    ).stdout.split()
    events = []
    for ref in refs:
        body = sh(["git", "show", f"{ref}:event.json"], cwd=ws, check=False)
        try:
            data = json.loads(body.stdout) if body.returncode == 0 else {}
        except ValueError:
            data = {}
        parts = ref.split("/")
        events.append({"ref": ref, "kind": parts[2] if len(parts) > 2 else "", **data})
    return events


def snapshot_gate(ws: Path, armdir: Path) -> list[dict]:
    """Add each refs/loop/gate/ ref of the mirror not seen before (by name and sha) to the arm's gate-refs.jsonl and
    return them all: `land` deletes the records no open head needs and clears a merged branch's events, so the
    harness reads them while the arm runs (each poll) and once more at collect. Records and events are fetched under
    refs/eval-gate/ in the workspace, a namespace no loop script reads."""
    seen_file = armdir / "gate-refs.jsonl"
    seen = [json.loads(x) for x in seen_file.read_text().splitlines()] if seen_file.exists() else []
    keys = {(g["name"], g["sha"]) for g in seen}
    sh(
        [
            "git",
            "fetch",
            "-q",
            "--no-write-fetch-head",
            "origin",
            "+refs/loop/gate/*:refs/eval-gate/*",
            "+refs/heads/loop-gate/*:refs/eval-gate/*",
        ],
        cwd=ws,
        check=False,
        timeout=120,
    )
    listed = sh(
        ["git", "for-each-ref", "--format=%(objectname) %(refname)", "refs/eval-gate/"], cwd=ws
    ).stdout.split("\n")
    new = []
    for line in filter(None, listed):
        sha, ref = line.split(" ", 1)
        name = ref.removeprefix("refs/eval-gate/")
        if (name, sha) in keys:
            continue
        body = sh(["git", "show", f"{sha}:event.json"], cwd=ws, check=False)
        try:
            event = json.loads(body.stdout) if body.returncode == 0 else None
        except ValueError:
            event = None
        message = sh(["git", "log", "-1", "--format=%B", sha], cwd=ws, check=False).stdout
        new.append({"name": name, "sha": sha, "message": message, "event": event})
    if new:
        with seen_file.open("a") as f:
            f.writelines(json.dumps(g) + "\n" for g in new)
    return seen + new


def family(model: str) -> str:
    m = model.lower()
    return "claude" if "claude" in m else "gemini" if "gemini" in m else "codex" if m else "?"


def collect_sessions(og, lead: str, mirror: str, since: float) -> list[dict]:
    """The lead's spawn tree, plus each session made since the arm started that names the mirror (a top-level
    verifier or cloud worker the lead started is a tree of its own)."""
    seen, todo = {}, [lead]
    rows, after = [], ""
    while True:
        page = og.call(
            "GET",
            "/v1/sessions?kind=any&include_archived=true&limit=1000"
            + (f"&after={after}" if after else ""),
        )
        rows += page.get("data") or []
        if not (page.get("has_more") and page.get("last_id")):
            break
        after = str(page["last_id"])
    short = mirror.split("/")[1]
    todo += [
        str(r["id"])
        for r in rows
        if float(r.get("created_at") or 0) >= since - 60
        and short in json.dumps({k: r.get(k) for k in ("title", "labels", "workspace", "metadata")})
    ]
    while todo:
        sid = todo.pop()
        if sid in seen:
            continue
        info = og.info(sid, usage=True)
        models = info.get("usage_by_model") or {}
        items, cursor = [], ""
        while True:
            page = og.older(sid, cursor)
            items = list(reversed(page.get("data") or [])) + items
            if not (page.get("has_more") and page.get("last_id")):
                break
            cursor = str(page["last_id"])
        labels = info.get("labels") or {}
        model = max(models, key=lambda m: models[m].get("total_tokens") or 0) if models else ""
        seen[sid] = {
            "id": sid,
            "title": info.get("title"),
            "parent": info.get("parent_session_id") or info.get("parent_id"),
            "root": info.get("root_conversation_id"),
            "role": labels.get("omni.role") if isinstance(labels, dict) else None,
            "model": model,
            "family": family(model),
            "labels": labels,
            "cost_usd": float(info.get("total_cost_usd") or 0),
            "tokens": sum(int(m.get("total_tokens") or 0) for m in models.values()),
            "created_at": info.get("created_at"),
            "updated_at": info.get("updated_at"),
            "items": items,
        }
        if sid == lead and not seen[sid]["role"]:
            seen[sid]["role"] = "lead"
        todo += [c for c in og.children(sid) if c not in seen]
    return list(seen.values())


def collect(cfg: dict, arm: dict) -> dict:
    armdir = Path(arm["armdir"])
    out = {
        "lead": arm.get("session"),
        "run": {k: arm.get(k) for k in ("end", "wall_seconds", "owner_answers")},
        "forge": {"issues": [], "prs": []},
        "events": [],
        "gate": [],
        "sessions": [],
    }
    if arm.get("mirror"):
        out["forge"] = collect_forge(arm["mirror"])
        out["events"] = collect_events(Path(arm["workspace"]))
        out["gate"] = snapshot_gate(Path(arm["workspace"]), armdir)
    if arm.get("session"):
        og = omnigent().Omnigent()
        out["sessions"] = collect_sessions(
            og, arm["session"], arm["mirror"], float(arm.get("started_at") or 0)
        )
    save(armdir / "collected.json", out)
    return out


def retire(og, sid: str) -> list[str]:
    """Stop and archive a set-aside arm's lead and its sub-agents, whatever their state: `reap --force` keeps an idle
    lead that waits on a verifier, and a kept lead goes on working on a mirror no attempt scores (and a start of the
    same arm would meet it in the workspace). Returns the sessions archived."""
    tree, todo = [], [sid]
    while todo:
        s = todo.pop()
        tree.append(s)
        with contextlib.suppress(Exception):
            todo += og.children(s)
    done = []
    for s in reversed(tree):  # children first, so none outlives its parent's archive
        with contextlib.suppress(Exception):
            og.interrupt(s)
        try:
            og.archive(s)
            done.append(s)
        except Exception as e:  # noqa: BLE001 - one session's failure must not keep the rest running
            log(f"{s}: archive failed: {str(e)[:200]}")
    return done


def lead_title(arm: dict) -> str:
    """The lead's session title: a later attempt names itself, so a start never adopts an earlier attempt's lead."""
    tail = f" a{arm['attempt']}" if int(arm.get("attempt") or 1) > 1 else ""
    return f"eval {arm['run_id']} {arm['case']} {arm['arm']} s{arm['seed']}{tail}"


def reap(arm: dict) -> None:
    """Finish the arm's sessions once collected; --force only when a cap stopped a lead mid-run."""
    if not arm.get("session"):
        return
    force = ["--force"] if arm.get("end") not in ("done", "parked") else []
    for args in (["--children", arm["session"]], [arm["session"]]):
        out = sh(["python3", str(OMNIGENT), "reap", *args, *force], check=False, timeout=600)
        log(f"{arm['key']}: reap {' '.join(args)}: exit {out.returncode}")


# --- outcome -----------------------------------------------------------------------------------------------------


def hidden_checks(cfg: dict, case: dict, arm: dict) -> dict:
    """The case's hidden checks on the landed head: the fix PR's test files laid over the mirror's main, then the
    case's command; a main that never moved past the pin commit landed nothing."""
    if not arm.get("mirror"):
        return {"hidden": {"landed": False, "pass": False, "detail": "no mirror"}}
    tree = Path(arm["armdir"]) / "hidden"
    shutil.rmtree(tree, ignore_errors=True)
    sh(["git", "clone", "-q", arm["url"], str(tree)])
    head = sh(["git", "rev-parse", "HEAD"], cwd=tree).stdout.strip()
    if head == arm["pinned"]:
        return {
            "hidden": {"landed": False, "pass": False, "detail": "nothing landed on main"},
            "head": head,
        }
    lay_over(source(cfg, case["repo"]), case, tree)
    res = {"head": head}
    for key, cmd in (("hidden", case["hidden"]["command"]), ("regression", case.get("regression"))):
        if not cmd:
            continue
        out = sh(cmd, cwd=tree, check=False, timeout=3600)
        (Path(arm["armdir"]) / f"{key}.log").write_text(
            f"{head}\n$ {cmd}\n{out.stdout}{out.stderr}"
        )
        res[key] = {
            "landed": True,
            "pass": out.returncode == 0,
            "detail": f"exit {out.returncode} on {head[:12]}: {(out.stdout + out.stderr).strip()[-160:]}",
        }
    return res


def arm_diff(arm: dict) -> str:
    tree = Path(arm["armdir"]) / "hidden"
    if not tree.exists() or not arm.get("pinned"):
        return ""
    return sh(
        ["git", "diff", f"{arm['pinned']}..origin/main", "--", ".", ":!apm.lock.yaml"],
        cwd=tree,
        check=False,
    ).stdout


JUDGE = """You are grading two candidate fixes for the same issue against the fix that was merged for real.
Read the files in {folder}: issue.md (the issue), reference.diff (the merged fix), A.diff and B.diff (the
candidates; an empty file means that candidate landed nothing). Judge each candidate on its own: does it fix the
issue as the reference does, is it correct, is it as small and tested as the reference? Score each from 1 (wrong
or missing) to 5 (as good as the reference or better).
Write only this JSON to {report}: {{"A": {{"score": <1-5>, "detail": "<two sentences>"}}, "B": {{...}}}}
"""


def judge(cfg: dict, case: dict, arms: list[dict], folder: Path, seed: int) -> dict:
    """One blind judge per case and seed, of the other family than the leads: both arms' diffs as A and B in an
    order the seed shuffles, beside the real fix."""
    folder.mkdir(parents=True, exist_ok=True)
    src = source(cfg, case["repo"])
    ref = sh(["git", "diff", case["base"], case["fix_merge"]], cwd=src).stdout
    (folder / "issue.md").write_text(f"# {case['issue']['title']}\n\n{case['issue']['body']}\n")
    (folder / "reference.diff").write_text(ref)
    order = sorted(arms, key=lambda a: a["arm"])
    random.Random(f"{case['id']}-{seed}").shuffle(order)
    labels = dict(zip("AB", order))
    for label, arm in labels.items():
        (folder / f"{label}.diff").write_text(arm_diff(arm))
    report = folder / "judge.json"
    if report.exists() and (labels_file := folder / "labels.json").exists():
        # scored before: the same verdict, so a re-score after a scorer fix spends no second judge
        named = json.loads(labels_file.read_text())
        verdicts = json.loads(report.read_text())
        return {arm: verdicts.get(label) or {"score": None} for label, arm in named.items()}
    save(folder / "labels.json", {label: arm["arm"] for label, arm in labels.items()})
    brief = folder / "judge-brief.md"
    brief.write_text(JUDGE.format(folder=folder, report=report))
    j = cfg["judge"]
    cmd = [
        "python3",
        str(OMNIGENT),
        "run",
        j["agent"],
        f"eval judge {case['id']} s{seed}",
        str(brief),
        str(report),
        "--no-keep",
    ]
    out = sh(cmd, cwd=folder, check=False, timeout=3600)
    (folder / "judge.log").write_text(out.stdout + out.stderr)
    try:
        verdicts = json.loads(re.search(r"\{.*\}", report.read_text(), re.DOTALL).group(0))
    except OSError, AttributeError, ValueError:
        return {
            a["arm"]: {"score": None, "detail": f"judge gave no JSON (exit {out.returncode})"}
            for a in arms
        }
    return {
        arm["arm"]: verdicts.get(label) or {"score": None, "detail": "missing"}
        for label, arm in labels.items()
    }


# --- run ---------------------------------------------------------------------------------------------------------


def save(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=str))


def ref_sha(ref: str) -> str:
    sh(["git", "fetch", "-q", "origin", f"+refs/tags/{ref}:refs/tags/{ref}"], cwd=REPO, check=False)
    return sh(["git", "rev-parse", f"{ref}^{{commit}}"], cwd=REPO).stdout.strip()


def quota_ok() -> str:
    """The Omnigent capacity line before a batch: a route marked out until a time pauses the run."""
    out = sh(["python3", str(OMNIGENT), "capacity"], check=False).stdout
    return "" if not re.search(r"until (?!none)\S+", out) else out.strip()


def run(a: argparse.Namespace, cfg: dict) -> int:
    run_id = a.run_id or dt.datetime.now(dt.UTC).strftime("%Y%m%d%H%M")
    rundir = cfg["runs_dir"] / run_id
    cases = load_cases(a.cases)
    refs = {"old": a.old, "new": a.new}
    shas = {k: ref_sha(v) for k, v in refs.items()}
    want = [x.strip() for x in a.arms.split(",")]
    for pair in filter(None, (a.restart_pair or "").split(",")):
        case_id, seed = pair.rsplit(":", 1)
        for old in restart_pair(rundir, case_id, int(seed)):
            log(
                f"{case_id}/s{seed}: set aside {old.get('key', '?')} (lead {old.get('session')}); runs again"
            )
            if old.get("session"):
                retire(omnigent().Omnigent(), old["session"])
    harness = sh(["git", "rev-parse", "--short", "HEAD"], cwd=REPO).stdout.strip()
    meta = {
        "id": run_id,
        "old": f"{a.old} ({shas['old'][:12]})",
        "new": f"{a.new} ({shas['new'][:12]})",
        "cases": a.cases,
        "seeds": a.seeds,
        "harness": harness,
        "arms": [],
        # the mirrors of arms set aside by --restart-pair, kept so teardown deletes them too
        "set_aside": [],
    }
    for seed in range(1, a.seeds + 1):
        if blocked := quota_ok():
            log(f"quota: {blocked}; stopping before seed {seed}")
            break
        batch = []
        for i, case in enumerate(cases):
            order = ["old", "new"] if (i + seed) % 2 == 0 else ["new", "old"]
            for arm_name in [x for x in order if x in want]:
                armdir = rundir / case["id"] / f"{arm_name}-s{seed}"
                earlier = attempts(armdir)
                for old in earlier:
                    if (old / "arm.json").exists():
                        mirror = json.loads((old / "arm.json").read_text()).get("mirror")
                        meta["set_aside"].append({"armdir": str(old), "mirror": mirror})
                attempt = len(earlier) + 1
                name = mirror_name(cfg, case, arm_name, run_id, seed, attempt)
                arm = {
                    "key": f"{case['id']}/{arm_name}/s{seed}",
                    "case": case["id"],
                    "arm": arm_name,
                    "seed": seed,
                    "ref": refs[arm_name],
                    "sha": shas[arm_name],
                    "run_id": run_id,
                    "armdir": str(armdir),
                    "mirror": f"{cfg['owner']}/{name}",
                    "attempt": attempt,
                    "started_at": time.time(),
                }
                batch.append((case, arm))
                meta["arms"].append(
                    {
                        "key": arm["key"],
                        "armdir": str(armdir),
                        "mirror": arm["mirror"],
                    }
                )
        save(rundir / "run.json", meta)
        if a.provision_only:
            for case, arm in batch:
                run_arm(cfg, case, arm, True)
            continue

        def one_case(pairs: list[tuple[dict, dict]]) -> None:
            """Both arms of one case side by side, the order the pairing chose a few seconds apart; then collect
            and reap them, so their sessions end before the next case starts."""
            threads = [threading.Thread(target=run_arm, args=(cfg, c, arm)) for c, arm in pairs]
            for t in threads:
                t.start()
                time.sleep(5)
            for t in threads:
                t.join()
            for _, arm in pairs:
                if arm.get("kept") and (Path(arm["armdir"]) / "collected.json").exists():
                    continue  # collected and reaped by the call it ended in
                try:
                    collect(cfg, arm)
                except Fail as e:
                    log(f"{arm['key']}: collect failed: {str(e)[:300]}")
                reap(arm)

        # ponytail: --parallel caps cases at once (each runs both arms); a seed's cases all finish before the next
        with ThreadPoolExecutor(max_workers=a.parallel or len(cases)) as pool:
            by_case = [[(c, arm) for c, arm in batch if c["id"] == case["id"]] for case in cases]

            def live(pairs: list[tuple[dict, dict]]) -> bool:
                """A case whose lead an earlier call started and that has not ended: it goes first, so no lead
                waits unattended for a slot."""
                files = [Path(arm["armdir"]) / "arm.json" for _, arm in pairs]
                got = [json.loads(f.read_text()) for f in files if f.exists()]
                return any(x.get("session") and not x.get("end") for x in got)

            by_case.sort(key=lambda pairs: not live(pairs))
            list(pool.map(one_case, by_case))
    if a.provision_only:
        return 0
    return score_run(cfg, run_id, judge_on=not a.no_judge)


def score_run(cfg: dict, run_id: str, judge_on: bool = True) -> int:
    rundir = cfg["runs_dir"] / run_id
    meta = json.loads((rundir / "run.json").read_text())
    cases = {c["id"]: c for c in load_cases(meta["cases"])}
    arms = []
    for entry in meta["arms"]:
        armdir = Path(entry["armdir"])
        if not (armdir / "arm.json").exists():
            continue
        arm = json.loads((armdir / "arm.json").read_text())
        case = cases[arm["case"]]
        collected = (
            json.loads((armdir / "collected.json").read_text())
            if (armdir / "collected.json").exists()
            else {
                "lead": arm.get("session"),
                "run": arm,
                "forge": {"issues": [], "prs": []},
                "sessions": [],
            }
        )
        case = {**case, "scoring": {**cfg["scoring"], **(case.get("scoring") or {})}}
        outcome = (
            hidden_checks(cfg, case, arm)
            if arm.get("pinned")
            else {
                "hidden": {
                    "landed": False,
                    "pass": False,
                    "detail": arm.get("error", "not provisioned")[:300],
                }
            }
        )
        arms.append(
            {
                **{k: arm[k] for k in ("case", "arm", "seed")},
                "mirror": arm.get("mirror"),
                "session": arm.get("session"),
                "run": collected["run"],
                "adherence": score.adherence(collected, case),
                "cost": score.cost(collected),
                "outcome": outcome,
                "_arm": arm,
            }
        )
    if judge_on:
        for cid, seed in sorted({(x["case"], x["seed"]) for x in arms}):
            pair = [x for x in arms if x["case"] == cid and x["seed"] == seed]
            if len(pair) == 2 and any(x["outcome"]["hidden"].get("landed") for x in pair):
                got = judge(
                    cfg,
                    cases[cid],
                    [x["_arm"] for x in pair],
                    rundir / cid / f"judge-s{seed}",
                    seed,
                )
                for x in pair:
                    x["outcome"]["judge"] = got.get(x["arm"]) or {}
    for x in arms:
        x.pop("_arm", None)
    card, md = score.scorecard(meta, arms)
    save(rundir / "scorecard.json", card)
    (rundir / "scorecard.md").write_text(md)
    print(rundir / "scorecard.md")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--config", type=Path, default=CONFIG)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--old", required=True)
    r.add_argument("--new", required=True)
    r.add_argument("--cases", required=True)
    r.add_argument("--seeds", type=int, default=1)
    r.add_argument("--run-id")
    r.add_argument("--arms", default="old,new")
    r.add_argument("--no-judge", action="store_true")
    r.add_argument(
        "--restart-pair",
        help="case:seed[,...]: set both arms of each aside and run them again on fresh mirrors (a lead that died)",
    )
    r.add_argument(
        "--parallel", type=int, default=0, help="cases at once, each with both arms (default: all)"
    )
    r.add_argument(
        "--provision-only",
        action="store_true",
        help="make the mirrors and stop; a later run reuses them",
    )
    c = sub.add_parser("case-add")
    c.add_argument("--repo", required=True)
    c.add_argument("--issue", type=int, required=True)
    c.add_argument("--pr", type=int, required=True)
    c.add_argument("--size", required=True, choices=["XS", "S", "M", "cap"])
    c.add_argument("--id")
    c.add_argument("--out")
    c.add_argument("--hidden-command")
    c.add_argument("--regression-command")
    for name in ("collect", "score", "teardown"):
        s = sub.add_parser(name)
        s.add_argument("--run-id", required=True)
        if name == "score":
            s.add_argument("--no-judge", action="store_true")
        if name == "teardown":
            s.add_argument("--dry-run", action="store_true")
        if name == "collect":
            s.add_argument("--only")
    sub.add_parser("sweep")
    a = p.parse_args(argv)
    cfg = load_config(a.config)
    try:
        if a.cmd == "run":
            return run(a, cfg)
        if a.cmd == "case-add":
            return case_add(a)
        if a.cmd == "teardown":
            return teardown(a, cfg)
        if a.cmd == "sweep":
            return sweep(cfg)
        if a.cmd == "collect":
            meta = json.loads((cfg["runs_dir"] / a.run_id / "run.json").read_text())
            for entry in meta["arms"]:
                if a.only and entry["key"] != a.only:
                    continue
                arm = json.loads((Path(entry["armdir"]) / "arm.json").read_text())
                collect(cfg, arm)
            return score_run(cfg, a.run_id)
        return score_run(cfg, a.run_id, judge_on=not a.no_judge)
    except Fail as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
