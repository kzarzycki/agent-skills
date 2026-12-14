"""What the gatekeeper's push guards (``push_merge_guard.py``, ``hold_guard.py``) and gatekeeper-hooks' Claude Code
hooks share: finding the gated repository, splitting a shell command into its simple commands, the base branch,
git's ``pre-push`` ref rows and the loop's local opt-out. Stdlib only, Python 3.9+, so git's own hook runs it with
no ``uv`` and no PyYAML. The guards' docs are the gatekeeper skill's SKILL.md, Push guards."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

# a gated repository: the gatekeeper's policy at its root, which the git hooks and these guards activate on
GATEKEEPER_FILE = Path(".gatekeeper.yml")
# legacy Markdown policy files that are no longer read since v0.37.44 (#4039, #4188): their presence without
# `.gatekeeper.yml` fails closed so a consumer bumping its pin without migrating never silently loses gating
LEGACY_GATEKEEPER_FILES = (
    Path("docs/agents/gatekeeper.md"),
    Path("docs/agents/loop.md"),
)
# a developer's own instructions at the repo root; the line `Engineering loop: off` in one keeps the loop's guards
# off their work (the loop line every loop repo's AGENTS.md starts with names the same files)
LOCAL_INSTRUCTIONS = ("AGENTS.local.md", "CLAUDE.local.md")
# the opt-out is a line of its own: a mention of it inside a sentence (``Never set `Engineering loop: off` ...``) is none
LOOP_OFF = re.compile(r"^[ \t]*Engineering loop:[ \t]*off[ \t]*$", re.IGNORECASE | re.MULTILINE)
HOST_RUN = "LOOP_HOST_RUN"
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
SEPARATORS = {"&&", "||", ";", "|", "&", "|&", ";;", "(", ")", "\n"}
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][\w.-]*)\1")
# words a segment's real command follows: shell keywords and grouping, and wrappers that run the
# rest of the line as it is
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}", "nohup", "exec"}
# wrappers that run the command after their own options, by the options that take a value
WRAPPERS = {
    "env": {"-u", "--unset", "-C", "--chdir"},
    "time": {"-f", "--format", "-o", "--output"},
    "sudo": {"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "-T", "--user", "--group"},
    "xargs": {"-n", "-I", "-P", "-L", "-d", "-a", "-s", "-E", "--max-args", "--max-procs"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
}
SHELLS = {"bash", "sh", "zsh", "dash"}
SHELL_DEPTH = 3  # nested ``sh -c`` strings judged; deeper ones are allowed
# seconds origin may take to say its default branch, inside a Claude hook's 10 s budget
ASK_ORIGIN = 4
ZERO_OID = "0" * 40
REMOTE = re.compile(r"github\.com[:/]+([^/\s]+/[^/\s]+?)(?:\.git)?/?$")
# `git push` options that take the next word as their value, so it is no remote or refspec
PUSH_VALUED = {"-o", "--push-option", "--repo", "--receive-pack", "--exec", "--upload-pack"}
# `git push` options that send refs beyond the ones its refspecs name
PUSH_UNNAMED = {"--all", "--branches", "--mirror", "--repo"}
# the most open PRs one `gh api` page lists; a full page may hide more, so a guard reading it stays on
PAGE = 100


def repo_root(cwd: Path) -> Path | None:
    """The nearest directory at or above ``cwd`` holding ``.git`` (a checkout or a worktree)."""
    for path in (cwd, *cwd.parents):
        if (path / ".git").exists():
            return path
    return None


def gated_repo(cwd: Path) -> Path | None:
    """The repository root when it is gated: it has ``.gatekeeper.yml`` at its root; else None."""
    root = repo_root(cwd)
    return root if root is not None and (root / GATEKEEPER_FILE).is_file() else None


def legacy_gated_files(cwd: Path) -> list[Path]:
    """Legacy Markdown policy files present at ``cwd``'s repo root when ``.gatekeeper.yml`` is absent (#4188)."""
    root = repo_root(cwd)
    if root is None or (root / GATEKEEPER_FILE).is_file():
        return []
    return [p for p in LEGACY_GATEKEEPER_FILES if (root / p).is_file()]


def legacy_layout_refusal(guard: str, files: list[Path]) -> str:
    """Fail-closed refusal naming the legacy Markdown files and the migration path (#4188)."""
    found = ", ".join(p.as_posix() for p in files)
    return (
        f"{guard}: refused, found legacy policy file(s) ({found}) without `{GATEKEEPER_FILE}`: "
        "since v0.37.44 the pack reads policy only from `.gatekeeper.yml` and `.agents/loop.yml`, "
        "so this repo would otherwise run ungated (fail-open). "
        "Migrate to `.gatekeeper.yml` + `.agents/loop.yml` (update via Copier from "
        "project-templates >= v0.21.0-dev.3, or follow gatekeeper's policy.md migration steps) "
        "and remove the legacy Markdown files."
    )


def main_checkout(root: Path) -> Path | None:
    """The main checkout of the linked worktree at ``root`` (its ``.git`` file names
    ``<main>/.git/worktrees/<name>``), else None. Read from the file, with no subprocess."""
    try:
        text = (root / ".git").read_text(errors="replace") if (root / ".git").is_file() else ""
    except OSError:
        return None
    found = re.match(r"gitdir:[ \t]*(.+?)[ \t]*$", text.strip())
    if not found:
        return None
    gitdir = Path(found[1])
    gitdir = gitdir if gitdir.is_absolute() else Path(os.path.normpath(root / gitdir))
    return (
        gitdir.parents[2] if gitdir.parent.name == "worktrees" and len(gitdir.parents) > 2 else None
    )


def loop_off(cwd: Path) -> bool:
    """Whether the developer turned the loop off for this checkout: ``Engineering loop: off`` in ``AGENTS.local.md``
    or ``CLAUDE.local.md`` at its root, or, in a linked worktree, at its main checkout's root, where those untracked
    files live."""
    root = repo_root(cwd)
    if root is None:
        return False
    for base in dict.fromkeys(r for r in (root, main_checkout(root)) if r is not None):
        for name in LOCAL_INSTRUCTIONS:
            try:
                if LOOP_OFF.search((base / name).read_text(errors="replace")):
                    return True
            except OSError:
                continue
    return False


def drop_heredocs(command: str) -> str:
    """``command`` without its here-documents' bodies, which are data, not commands."""
    out: list[str] = []
    ending: str | None = None
    for line in command.split("\n"):
        if ending is not None:
            if line.strip() == ending:
                ending = None
            continue
        out.append(line)
        if found := HEREDOC.search(line.replace("<<<", "   ")):
            ending = found.group(2)
    return "\n".join(out)


def segments(command: str) -> list[list[str]]:
    """The words of each simple command in ``command``, split at ``&&``, ``||``, ``;``, ``|``,
    ``&``, a newline and parentheses. Raises ValueError on a quote it can't close."""
    lex = shlex.shlex(drop_heredocs(command), posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = "#"
    parts: list[list[str]] = [[]]
    target = False  # the next word is a redirection's file, no argument
    for token in lex:
        if token in SEPARATORS or (token and set(token) <= set(";&|\n")):
            parts.append([])
            target = False
        elif token and set(token) <= set("<>&") and set(token) & set("<>"):
            if parts[-1] and parts[-1][-1].isdigit():  # the 2 of 2>file
                parts[-1].pop()
            target = True
        elif target:  # the file, or the 1 of 2>&1
            target = False
        else:
            parts[-1].append(token)
    return [p for p in parts if p]


def chdir(here: Path | None, target: str | None) -> Path | None:
    """The directory ``cd <target>`` moves to from ``here``; None when it can't be known (no
    target, ``-``, a variable or a substitution), and then nothing after it is judged."""
    if here is None or not target or target == "-" or "$" in target or "`" in target:
        return None
    path = Path(os.path.expanduser(target))
    if str(path).startswith("~"):
        return None
    return Path(os.path.normpath(path if path.is_absolute() else here / path))


def strip_leading(words: list[str], here: Path | None) -> tuple[list[str], bool, Path | None]:
    """The words after a segment's leading ``cd <dir>``, env assignments, shell keywords (``if``,
    ``then``, ``do``, ``!``, ``{`` and the like), ``nohup``, ``exec``, ``command`` and the wrappers
    in ``WRAPPERS`` with their options (and ``timeout``'s duration); whether a
    ``LOOP_HOST_RUN=<reason>`` assignment was among them; and the directory the rest runs in."""
    host = False
    i = 0
    while i < len(words):
        word = words[i]
        if ASSIGNMENT.match(word):
            name, _, value = word.partition("=")
            host |= name == HOST_RUN and bool(value.strip())
            i += 1
        elif word == "cd":
            here = chdir(here, words[i + 1] if i + 1 < len(words) else None)
            i += 2
        elif word in KEYWORDS:
            i += 1
        elif word == "command":  # ``command -v`` leaves ``-v`` first, which is no run
            i += 1
            while i < len(words) and words[i] == "-p":
                i += 1
        elif word in WRAPPERS:
            valued = WRAPPERS[word]
            i += 1
            while i < len(words) and words[i].startswith("-") and words[i] != "-":
                if words[i] == "--":
                    i += 1
                    break
                i += 2 if words[i] in valued else 1
            if word == "timeout":
                i += 1  # the duration
        else:
            break
    return words[i:], host, here


def shell_string(words: list[str]) -> str | None:
    """The command string of ``bash|sh|zsh|dash [options] -c <string>``, else None."""
    if not words or Path(words[0]).name not in SHELLS:
        return None
    i = 1
    while i < len(words) and words[i][:1] in "-+":
        word = words[i]
        if not word.startswith("--") and "c" in word[1:]:
            return words[i + 1] if i + 1 < len(words) else None
        i += 2 if word in ("-o", "+o") else 1
    return None


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=8, check=False
    )


def run(cwd: Path, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=8, check=False)


def base_ref(cwd: Path) -> str | None:
    """``origin/<default branch>``: the branch origin says its HEAD is now (``git ls-remote --symref``), else, when
    origin can't be reached or names none, ``origin/HEAD`` as the clone recorded it, else ``origin/main``; None when
    no such ref answers. Origin first, since ``git fetch`` never moves the recorded one, so a clone made while the
    default was another branch would judge against that branch (#3197)."""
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


def repo_of(cwd: Path) -> str | None:
    """``owner/name`` of the checkout's ``origin`` on GitHub, else None."""
    out = run(cwd, "git", "remote", "get-url", "origin")
    match = REMOTE.search(out.stdout.strip()) if out.returncode == 0 else None
    return match[1] if match else None


def api(cwd: Path, path: str, *fields: str):
    """``gh api -X GET <path>``'s JSON, else None (``gh`` missing, offline, refused or unparsable)."""
    try:
        out = run(cwd, "gh", "api", "-X", "GET", path, *fields)
    except (OSError, subprocess.TimeoutExpired):
        return None
    try:
        return json.loads(out.stdout) if out.returncode == 0 else None
    except ValueError:
        return None


def open_pulls(cwd: Path, repo: str, branch: str):
    """The open PRs whose head is ``branch`` of ``repo``, as ``gh api`` lists them; None when that can't be read."""
    owner = repo.split("/")[0]
    return api(cwd, f"repos/{repo}/pulls", "-f", f"head={owner}:{branch}", "-f", "state=open")


def current_branch(cwd: Path) -> str | None:
    """The branch checked out in ``cwd``; None when HEAD is detached or unreadable."""
    out = git(cwd, "symbolic-ref", "--short", "HEAD")
    return (out.stdout.strip() or None) if out.returncode == 0 else None


def push_destinations(args: list[str], head: str | None) -> list[str | None]:
    """The branches ``git push <args>`` updates, one per refspec: ``<src>:<dst>``'s ``dst``, a bare ``<name>``, and
    ``HEAD`` as ``head`` (the branch checked out where the push runs); with no refspec, ``head``. A tag or a deletion
    (``:<dst>``) updates no branch and is left out. None stands for a destination it can't name: ``--all``,
    ``--mirror`` or ``--repo``, a glob, ``HEAD`` on a detached checkout, or a ref outside ``refs/heads/``. The values of
    the options in ``PUSH_VALUED`` (``-o ci.skip``) are skipped, so none is read as the remote or a refspec."""
    words: list[str] = []
    i = 0
    while i < len(args):
        word = args[i]
        if word == "--":
            words += args[i + 1 :]
            break
        if word.split("=", 1)[0] in PUSH_UNNAMED:
            return [None]
        i += 2 if word in PUSH_VALUED else 1
        if not word.startswith("-"):
            words.append(word)
    if len(words) < 2:
        return [head]
    out: list[str | None] = []
    for spec in words[1:]:
        src, colon, dst = spec.lstrip("+").partition(":")
        dst = dst if colon else src
        if not src or not dst or dst.startswith("refs/tags/"):
            continue  # a deletion (``:<dst>``) or a tag
        if dst == "HEAD":
            out.append(None if colon else head)
        elif "*" in dst or (dst.startswith("refs/") and not dst.startswith("refs/heads/")):
            out.append(None)
        else:
            out.append(dst.removeprefix("refs/heads/"))
    return out


def from_git_stdin(text: str) -> bool:
    """Whether git's own ``pre-push`` rows reached the hook on stdin: then it sees every ref the push sends. Under the
    ``pre-commit`` framework it sees none, and only the first pushed ref, which pre-commit exports (``pushed_refs``)."""
    return any(len(line.split()) == 4 for line in text.splitlines())


def descends(cwd: Path, pull: object, repo: str, oid: str) -> bool | None:
    """Whether the pushed commit ``oid`` descends from (or is) the head of the open PR ``pull`` of ``repo`` (a ``gh
    api`` pull), so a push of it could move that PR's branch: True or False, None when that can't be read (no head
    sha, or the commit not here). A PR from a fork is False: a push to ``repo`` can't move its branch."""
    head = pull.get("head") if isinstance(pull, dict) else None
    if not isinstance(head, dict):
        return None
    home = head.get("repo")
    if isinstance(home, dict) and str(home.get("full_name", "")).lower() != repo.lower():
        return False
    sha = head.get("sha")
    if not isinstance(sha, str) or not sha:
        return None
    code = git(cwd, "merge-base", "--is-ancestor", sha, oid).returncode
    return True if code == 0 else False if code == 1 else None


def pushed_refs(text: str, cwd: Path | None = None) -> list[tuple[str, str, str]]:
    """``(local ref, local oid, remote ref)`` for each row git's ``pre-push`` hook feeds on stdin
    (``<local ref> <local oid> <remote ref> <remote oid>``), skipping deletions (an all-zero local oid) and
    anything malformed. Run through the ``pre-commit`` framework, which eats that stdin and exports
    ``PRE_COMMIT_LOCAL_BRANCH``, ``PRE_COMMIT_REMOTE_BRANCH`` and (not on a new-branch push)
    ``PRE_COMMIT_TO_REF`` instead, the one pushed ref comes from those (#3880)."""
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4 and set(parts[1]) != {"0"}:
            rows.append((parts[0], parts[1], parts[2]))
    if rows or not os.environ.get("PRE_COMMIT"):
        return rows
    local_ref = os.environ.get("PRE_COMMIT_LOCAL_BRANCH", "").strip()
    remote_ref = os.environ.get("PRE_COMMIT_REMOTE_BRANCH", "").strip()
    oid = os.environ.get("PRE_COMMIT_TO_REF", "").strip()
    if not local_ref:
        return []
    if not oid and cwd is not None:
        oid = git(cwd, "rev-parse", "--verify", "-q", f"{local_ref}^{{commit}}").stdout.strip()
    if not oid or set(oid) == {"0"}:
        return []
    return [(local_ref, oid, remote_ref or local_ref)]


def clear_git_env() -> None:
    """Drop the repository-local variables git exports to a hook (``GIT_DIR``, ``GIT_INDEX_FILE``, ...), so
    a linked worktree's hook run neither corrupts nor misreads the main checkout."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--local-env-vars"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        names = out.stdout.split() if out.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired):
        names = []
    for name in names or ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"):
        os.environ.pop(name, None)
