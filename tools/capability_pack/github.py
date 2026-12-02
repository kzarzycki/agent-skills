from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path


class GitHubError(RuntimeError):
    pass


def _command(arguments: list[str], repository: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        arguments,
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )


def reconcile_pr(
    repository: Path,
    *,
    branch: str,
    title: str,
    body: str,
    commit_message: str,
    base: str = "main",
    ready: bool = True,
    supersede_prefix: str | None = None,
    command_runner: Callable[[list[str], Path], subprocess.CompletedProcess[str]] = _command,
) -> int:
    """Write an automation branch and reconcile its one PR; return its number.

    `ready` opens the PR ready for review and leaves a ready one ready, but marks a draft one ready; without it
    the PR is a draft and a ready one goes back to draft (the deprecated `reconcile_draft_pr`). With
    `supersede_prefix`, every other open PR whose head branch starts with it is closed with a "superseded by
    #<n>" comment and its branch deleted. A failure to close one is reported on stderr and leaves it for the
    next run: the new PR already stands."""

    def run(arguments: list[str], *, check: bool = True) -> str:
        completed = command_runner(arguments, repository)
        if check and completed.returncode:
            raise GitHubError((completed.stderr or completed.stdout or "command failed").strip())
        return completed.stdout.strip()

    branch_written = False
    try:
        run(["git", "config", "user.name", "engineering-updater[bot]"])
        run(["git", "config", "user.email", "engineering-updater[bot]@users.noreply.github.com"])
        run(["git", "add", "--all"])
        if command_runner(["git", "diff", "--cached", "--quiet"], repository).returncode:
            run(["git", "commit", "-m", commit_message])
        run(["gh", "auth", "setup-git"])
        run(
            ["git", "fetch", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"],
            check=False,
        )
        run(["git", "push", "--force-with-lease", "origin", f"HEAD:refs/heads/{branch}"])
        branch_written = True
        matches = json.loads(
            run(
                [
                    "gh",
                    "pr",
                    "list",
                    "--state",
                    "open",
                    "--head",
                    branch,
                    "--json",
                    "number,isDraft",
                ]
            )
            or "[]"
        )
        if len(matches) > 1:
            raise GitHubError("multiple open pull requests use the automation branch")
        if matches:
            number = int(matches[0]["number"])
            run(["gh", "pr", "edit", str(number), "--title", title, "--body", body])
            if ready and matches[0].get("isDraft"):
                run(["gh", "pr", "ready", str(number)])
            elif not ready and not matches[0].get("isDraft"):
                run(["gh", "pr", "ready", "--undo", str(number)])
        else:
            created = run(
                [
                    "gh",
                    "pr",
                    "create",
                    *([] if ready else ["--draft"]),
                    "--base",
                    base,
                    "--head",
                    branch,
                    "--title",
                    title,
                    "--body",
                    body,
                ]
            )
            number = int(created.rstrip("/").split("/")[-1])
    except Exception as error:
        code = "branch_written_pr_failed" if branch_written else "branch_write_failed"
        raise GitHubError(f"{code}: {error}") from error
    if supersede_prefix:
        _supersede(run, number, supersede_prefix, branch)
    return number


def _supersede(run: Callable[..., str], number: int, prefix: str, branch: str) -> None:
    try:
        others = json.loads(
            run(
                [
                    "gh",
                    "pr",
                    "list",
                    "--state",
                    "open",
                    "--limit",
                    "200",
                    "--json",
                    "number,headRefName",
                ]
            )
            or "[]"
        )
    except (GitHubError, ValueError) as error:
        print(f"supersede skipped, the next run retries: {error}", file=sys.stderr)
        return
    for other in others:
        if other["number"] == number or not other["headRefName"].startswith(prefix):
            continue
        if other["headRefName"] == branch:
            continue
        try:
            run(
                [
                    "gh",
                    "pr",
                    "close",
                    str(other["number"]),
                    "--comment",
                    f"superseded by #{number}",
                    "--delete-branch",
                ]
            )
        except GitHubError as error:
            print(f"could not close #{other['number']}: {error}", file=sys.stderr)


def reconcile_draft_pr(
    repository: Path,
    *,
    branch: str,
    title: str,
    body: str,
    commit_message: str,
    command_runner: Callable[[list[str], Path], subprocess.CompletedProcess[str]] = _command,
) -> int:
    """Deprecated alias of `reconcile_pr(ready=False)`, kept for one release: a fixed branch and its one draft PR."""
    return reconcile_pr(
        repository,
        branch=branch,
        title=title,
        body=body,
        commit_message=commit_message,
        ready=False,
        command_runner=command_runner,
    )
