#!/usr/bin/env python3
"""A Claude Code PreToolUse hook on Bash: refuse a ``git push`` of a merge of the base into a PR
branch that merges cleanly (#2602), including when the merge and push are chained in one Bash
command (such as ``git merge origin/main && git push`` or inside a worktree created in the same
command, #3615).

engineering-loop's lead.md says a lead merges ``origin/main`` into its PR only when ``land`` reports a
conflict, since the merge changes the head, voids the verifier's verdict on it and costs another pass,
and ``land`` merges each head onto main itself. A lead read that and did it anyway, so this is the check
in code. It reads the tool call's JSON on stdin and refuses (exit 2, the reason on stderr, as Claude
Code's PreToolUse contract takes it) a ``git push`` run inside a loop repo (one with
``docs/agents/loop.md``) when either:

- the checked-out HEAD is a merge of two parents, the second reachable from the base
  (``base_ref``: origin's default branch) and the first not, and the first parent merges cleanly
  with the second (``git merge-tree --write-tree``, exit 0); or
- an earlier segment in the same command merges the base into a non-base branch of the same
  checkout or a worktree created in that command, and that merge is clean.

The one bypass, for the case where ``land`` reported a conflict on that PR: prefix the push with
``LOOP_MERGE_MAIN=<reason>``. A merge that resolved a conflict, and a push that is no merge of the
base, pass. Anything it can't read or parse is allowed (exit 0), so a bug here never blocks work.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from heavy_run_guard import SHELL_DEPTH, loop_repo, segments, shell_string, strip_leading

BYPASS = "LOOP_MERGE_MAIN"
REFUSAL = (
    "push_merge_guard: refused, HEAD merges the base into this PR branch, and the PR merges cleanly "
    "into it. `land` merges the head onto main itself, and a merge of main changes the head, which "
    "voids the verifier's verdict and costs another pass (lead.md, step 8). Push without the merge "
    "(reset to the commit before it). If `land` reported `Conflicts in the landing batch` on this PR, "
    f"prefix the push with `{BYPASS}=<why>` to bypass this check."
)


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=8, check=False
    )


# seconds origin may take to say its default branch, inside the hook's 10 s budget
ASK_ORIGIN = 4


def base_ref(cwd: Path) -> str | None:
    """``origin/<default branch>``: the branch origin says its HEAD is now (``git ls-remote --symref``), else, when
    origin can't be reached or names none, ``origin/HEAD`` as the clone recorded it, else ``origin/main``; None when
    no such ref answers. Origin first, since ``git fetch`` never moves the recorded one, so a clone made while the
    default was another branch would judge against that branch (#3197). hold_guard reads its base here too."""
    try:
        said = subprocess.run(
            ["git", "-C", str(cwd), "ls-remote", "--symref", "origin", "HEAD"],
            capture_output=True,
            text=True,
            timeout=ASK_ORIGIN,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        asked = re.search(r"^ref: refs/heads/(\S+)\tHEAD$", said.stdout, re.MULTILINE)
    except (OSError, subprocess.TimeoutExpired):
        asked = None
    if asked and said.returncode == 0:
        return f"origin/{asked[1]}"
    head = git(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if head.returncode == 0 and head.stdout.strip():
        return head.stdout.strip()
    return (
        "origin/main"
        if git(cwd, "rev-parse", "--verify", "-q", "origin/main").returncode == 0
        else None
    )


def clean_base_merge(cwd: Path) -> bool:
    """Whether HEAD is a merge of the base into the branch that resolved no conflict."""
    parents = git(cwd, "rev-list", "--parents", "-n", "1", "HEAD").stdout.split()[1:]
    if len(parents) != 2 or (base := base_ref(cwd)) is None:
        return False
    first, second = parents
    in_base = lambda sha: git(cwd, "merge-base", "--is-ancestor", sha, base).returncode == 0
    if not in_base(second) or in_base(first):
        return False
    return git(cwd, "merge-tree", "--write-tree", first, second).returncode == 0


def _git_subcommand(rest: list[str]) -> tuple[str | None, list[str], Path | None]:
    """``(subcommand, args, -C dir)`` when ``rest`` runs ``git``, else ``(None, [], None)``."""
    if not rest or Path(rest[0]).name != "git":
        return None, [], None
    i, where = 1, None
    while i < len(rest) and rest[i].startswith("-"):
        if rest[i] == "-C" and i + 1 < len(rest):
            where = Path(rest[i + 1])
            i += 2
        else:
            i += 2 if rest[i] in ("-c", "--git-dir", "--work-tree") else 1
    if i >= len(rest):
        return None, [], where
    return rest[i], rest[i + 1 :], where


def pushing(rest: list[str]) -> tuple[bool, Path | None]:
    """Whether ``rest`` is a ``git push`` (not a deletion), and the directory ``-C`` names."""
    subcmd, args, where = _git_subcommand(rest)
    return subcmd == "push" and not any(a in ("--delete", "-d") for a in args), where


def _positional(args: list[str], valued: set[str], *, stop_at_dashdash: bool = False) -> list[str]:
    """Positional arguments in ``args``, skipping flags and the values of options in ``valued``."""
    out: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            if not stop_at_dashdash:
                out.extend(args[i + 1 :])
            break
        if arg in valued:
            i += 2
            continue
        if arg.startswith("-"):
            i += 1
            continue
        out.append(arg)
        i += 1
    return out


def _resolve_dir(here: Path, where: Path | None) -> Path:
    raw = (where if where.is_absolute() else here / where) if where else here
    return Path(os.path.normpath(raw))


def _worktree_add(args: list[str], repo_dir: Path) -> tuple[Path, str | None] | None:
    """``(worktree_path, start_ref)`` for ``git worktree add``, else None."""
    if not args or args[0] != "add":
        return None
    valued = {"-b", "-B", "--orphan", "--reason"}
    creates_branch = any(a in ("-b", "-B") for a in args[1:])
    pos = _positional(args[1:], valued)
    if not pos:
        return None
    wt_path = _resolve_dir(repo_dir, Path(pos[0]))
    if len(pos) >= 2:
        start_ref: str | None = pos[1]
    elif not creates_branch:
        # `git worktree add <path>` with no branch/commit checks out a branch matching the basename if it exists
        candidate = wt_path.name
        exists = (
            git(repo_dir, "rev-parse", "--verify", "-q", f"refs/heads/{candidate}").returncode == 0
        )
        start_ref = candidate if exists else "HEAD"
    else:
        start_ref = "HEAD"
    return wt_path, start_ref


def _checkout_target(subcmd: str, args: list[str]) -> str | None:
    """The branch or commit ``git checkout`` / ``git switch`` moves HEAD to, or None."""
    valued = (
        {"-b", "-B", "--orphan", "--conflict"}
        if subcmd == "checkout"
        else {"-c", "-C", "--orphan", "--conflict"}
    )
    pos = _positional(args, valued, stop_at_dashdash=True)
    if not pos or pos[0] == "-":
        return None
    return pos[0]


def _base_names(base: str) -> set[str]:
    short = base.removeprefix("origin/")
    return {base, short, f"refs/remotes/{base}", f"refs/heads/{short}"}


def _rev_commit(cwd: Path, ref: str) -> str | None:
    res = git(cwd, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}")
    return res.stdout.strip() if res.returncode == 0 and res.stdout.strip() else None


def _would_cleanly_merge_base(
    repo_dir: Path,
    base: str,
    branch_head: str,
    target: str,
    *,
    fetched_base: bool,
    fetched_any: bool,
) -> bool:
    """Whether merging ``target`` into ``branch_head`` in ``repo_dir`` would create a clean merge of ``base``."""
    base_names = _base_names(base)
    named_base = target in base_names or (target == "FETCH_HEAD" and fetched_base)
    in_base = lambda sha: git(repo_dir, "merge-base", "--is-ancestor", sha, base).returncode == 0
    is_anc = lambda a, b: git(repo_dir, "merge-base", "--is-ancestor", a, b).returncode == 0

    head_sha = _rev_commit(repo_dir, branch_head)
    merge_ref = base if target == "FETCH_HEAD" else target
    target_sha = _rev_commit(repo_dir, merge_ref) or (
        _rev_commit(repo_dir, base) if named_base else None
    )

    if head_sha is None or target_sha is None:
        # A chained `git fetch` may fetch the branch or base before `merge` executes.
        return fetched_any and named_base and branch_head not in base_names
    if not named_base and not in_base(target_sha):
        return False
    if in_base(head_sha) or is_anc(target_sha, head_sha):
        return False
    return git(repo_dir, "merge-tree", "--write-tree", head_sha, target_sha).returncode == 0


def _merge_targets(args: list[str]) -> list[str] | None:
    """Targets of ``git merge``, or None when flags rule out creating a merge commit."""
    if any(a in ("--abort", "--continue", "--quit", "--ff-only") for a in args):
        return None
    valued = {
        "-m",
        "-F",
        "-s",
        "-X",
        "--strategy",
        "--strategy-option",
        "--cleanup",
        "--into-name",
        "--file",
        "--message",
    }
    return _positional(args, valued)


def _pull_base_target(args: list[str], base: str) -> str | None:
    """The base ref when ``git pull`` explicitly merges ``base`` (not ``--rebase`` / ``--ff-only``), else None."""
    for a in args:
        if a in ("--rebase", "-r", "--ff-only"):
            return None
        if a.startswith("--rebase=") and a.split("=", 1)[1].lower() != "false":
            return None
    valued = {
        "-s",
        "-X",
        "--strategy",
        "--strategy-option",
        "--cleanup",
        "--depth",
        "--shallow-since",
        "--shallow-exclude",
        "--negotiation-tip",
        "--upload-pack",
        "-o",
        "--server-option",
        "-j",
        "--jobs",
        "--refmap",
        "--recurse-submodules",
    }
    pos = _positional(args, valued)
    if len(pos) < 2:
        return None
    refspec = pos[1].split(":", 1)[0]
    short = base.removeprefix("origin/")
    return base if refspec in {short, f"refs/heads/{short}"} else None


def judge(command: str, cwd: Path, depth: int = 0) -> bool:
    here: Path | None = cwd
    worktrees: dict[Path, tuple[Path, str]] = {}
    checked_out: dict[Path, str] = {}
    fetched_base: set[Path] = set()
    fetched_any: set[Path] = set()
    pending_base_merge: set[Path] = set()
    exported_bypass = False

    for words in segments(command):
        rest, _, here = strip_leading(words, here)
        if here is None or not rest:
            continue
        if (inner := shell_string(rest)) is not None:
            if depth < SHELL_DEPTH and judge(inner, here, depth + 1):
                return True
            continue
        if rest[0] == "export" and any(re.fullmatch(rf"{BYPASS}=.*\S.*", w) for w in rest[1:]):
            exported_bypass = True
            continue
        bypass = exported_bypass or any(
            re.fullmatch(rf"{BYPASS}=.*\S.*", w) for w in words[: len(words) - len(rest)]
        )
        subcmd, args, where = _git_subcommand(rest)
        if subcmd is None:
            continue
        run_in = _resolve_dir(here, where)
        repo_dir, default_head = worktrees.get(run_in, (run_in, "HEAD"))
        branch_head = checked_out.get(run_in, default_head)

        if subcmd == "worktree":
            if added := _worktree_add(args, repo_dir):
                wt_path, start_ref = added
                worktrees[wt_path] = (repo_dir, start_ref or "HEAD")
        elif subcmd in ("checkout", "switch"):
            if target := _checkout_target(subcmd, args):
                checked_out[run_in] = target
                pending_base_merge.discard(run_in)
        elif subcmd == "reset":
            pending_base_merge.discard(run_in)
        elif subcmd == "fetch":
            fetched_any.add(run_in)
            fetched_any.add(repo_dir)
            if loop_repo(repo_dir) is not None and (base := base_ref(repo_dir)) is not None:
                pos = _positional(
                    args,
                    {
                        "--depth",
                        "--shallow-since",
                        "--shallow-exclude",
                        "-o",
                        "--server-option",
                        "-j",
                        "--jobs",
                        "--refmap",
                        "--negotiation-tip",
                        "--upload-pack",
                    },
                )
                short = base.removeprefix("origin/")
                if len(pos) <= 1 or any(
                    r.split(":", 1)[0] in {short, f"refs/heads/{short}"} for r in pos[1:]
                ):
                    fetched_base.add(run_in)
                    fetched_base.add(repo_dir)
        elif subcmd == "merge":
            if "--abort" in args:
                pending_base_merge.discard(run_in)
                continue
            if bypass or (targets := _merge_targets(args)) is None:
                continue
            if (
                loop_repo(repo_dir) is not None
                and (base := base_ref(repo_dir)) is not None
                and any(
                    _would_cleanly_merge_base(
                        repo_dir,
                        base,
                        branch_head,
                        t,
                        fetched_base=(run_in in fetched_base or repo_dir in fetched_base),
                        fetched_any=(run_in in fetched_any or repo_dir in fetched_any),
                    )
                    for t in targets
                )
            ):
                pending_base_merge.add(run_in)
        elif subcmd == "pull":
            if bypass:
                continue
            if (
                loop_repo(repo_dir) is not None
                and (base := base_ref(repo_dir)) is not None
                and (target := _pull_base_target(args, base))
                and _would_cleanly_merge_base(
                    repo_dir,
                    base,
                    branch_head,
                    target,
                    fetched_base=True,
                    fetched_any=True,
                )
            ):
                pending_base_merge.add(run_in)
        elif subcmd == "push":
            if bypass or any(a in ("--delete", "-d") for a in args):
                continue
            if run_in in pending_base_merge:
                return True
            if loop_repo(run_in) is not None and clean_base_merge(run_in):
                return True
    return False


def verdict(payload: dict) -> tuple[int, str]:
    if payload.get("tool_name") not in (None, "Bash"):
        return 0, ""
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or "push" not in command:
        return 0, ""
    cwd = Path(payload.get("cwd") or os.getcwd())
    return (2, REFUSAL) if judge(command, cwd) else (0, "")


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        code, line = verdict(payload) if isinstance(payload, dict) else (0, "")
    except Exception:  # noqa: BLE001  (a parse bug must never block a command)
        return 0
    if line:
        print(line, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
