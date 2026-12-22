from __future__ import annotations

import argparse
import re
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from tools.capability_pack.consumer import assert_codex_inventory, prepare_consumer
from tools.capability_pack.github import GitHubError, reconcile_draft_pr, reconcile_pr
from tools.capability_pack.install_check import check_installs_alone, pinned_apm
from tools.capability_pack.qualify import (
    BreakingDriftError,
    ConfigurationError,
    PortRequiredError,
    QualificationError,
    QualificationTimeoutError,
    _git_output,
    qualify,
    run_smoke,
    upstream_deltas,
    validate_release_candidate,
)
from tools.capability_pack.release import (
    MAGNITUDES,
    check_changelog_names,
    cut_release,
    release_tags,
    verify_release,
)

# EX_CONFIG: this machine isn't ready. A step that stops on QUALIFY_TIMEOUT failed for the
# host's load, not the change, so a .gatekeeper.yml naming it as checks.not_ready_exit has local-ci refuse it as a
# machine fault, never a red gate.
MACHINE_EXIT = 78


def write_deltas(directory: Path, error: PortRequiredError) -> list[dict]:
    """Save each pending upstream delta for the porter; a fetch failure is evidence too."""
    shutil.rmtree(directory / "deltas", ignore_errors=True)
    diagnostics = [
        {
            "code": "port_required",
            "path": f"skills/{name}",
            "detail": f"{source} {error.old_commit}..{error.new_commit}",
        }
        for name, source in error.skills
    ]
    try:
        deltas = upstream_deltas(error)
    except QualificationError as fetch_error:
        return [*diagnostics, {"code": "delta_unavailable", "detail": str(fetch_error)}]
    folder = directory / "deltas"
    folder.mkdir(parents=True, exist_ok=True)
    for name, diff in deltas.items():
        (folder / f"{name}.diff").write_text(diff)
    return diagnostics


def _repository_root(package: Path) -> Path:
    return Path(_git_output(["rev-parse", "--show-toplevel"], cwd=package.resolve()))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="capability-pack")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("update", "check", "regenerate"):
        subparser = subparsers.add_parser(command)
        subparser.add_argument("package", type=Path)
        subparser.add_argument("--summary", type=Path)
    release = subparsers.add_parser("release-check")
    release.add_argument("package", type=Path)
    release.add_argument("tag")
    release.add_argument(
        "--no-install",
        action="store_true",
        help="check the tag's metadata only: before its tags are pushed, apm can't fetch the release (#2767)",
    )
    smoke = subparsers.add_parser(
        "smoke-run",
        help="on demand, never a release gate: run the private-repository smoke workflow for a commit",
    )
    smoke.add_argument("commit", help="full 40-character sha, or a ref of the current checkout")
    cut = subparsers.add_parser(
        "cut-release",
        help="cut a lockstep release of all packages when any has pending changelog.d entries; commits nothing",
    )
    cut.add_argument("--root", type=Path, default=Path("."))
    cut.add_argument("--magnitude", choices=MAGNITUDES, default="patch")
    cut.add_argument("--dry-run", action="store_true", help="print the releases, write nothing")
    verify = subparsers.add_parser(
        "release-verify", help="refuse unless HEAD is exactly the release cut of --base"
    )
    verify.add_argument("--root", type=Path, default=Path("."))
    verify.add_argument("--base", required=True)
    verify.add_argument("--head", default="HEAD")
    names = subparsers.add_parser(
        "changelog-check", help="refuse a changelog.d entry not named <issue>.md, as the cut does"
    )
    names.add_argument("--root", type=Path, default=Path("."))
    tags = subparsers.add_parser(
        "release-tags", help="print the lockstep tag of every released package on a release commit"
    )
    tags.add_argument("--root", type=Path, default=Path("."))
    consumer = subparsers.add_parser("prepare-consumer")
    consumer.add_argument("repository", type=Path)
    consumer.add_argument("source_tag")
    consumer.add_argument("source_commit")
    consumer.add_argument(
        "--pack",
        type=Path,
        help="a clone of the pack repository, when the consumer is another repository",
    )
    inventory = subparsers.add_parser("assert-codex-inventory")
    inventory.add_argument("repository", type=Path)
    inventory.add_argument("source_tag")
    inventory.add_argument("source_commit")
    inventory.add_argument("--pack", type=Path, help="as for prepare-consumer")
    pull_request = subparsers.add_parser(
        "reconcile-pr", help="write an automation branch and open or update its one PR"
    )
    pull_request.add_argument("repository", type=Path)
    pull_request.add_argument("--branch", required=True)
    pull_request.add_argument("--title", required=True)
    pull_request.add_argument("--body-file", type=Path, required=True)
    pull_request.add_argument("--commit-message", required=True)
    pull_request.add_argument("--base", default="main")
    pull_request.add_argument(
        "--supersede-prefix", help="close every other open PR whose branch starts with this"
    )
    state = pull_request.add_mutually_exclusive_group()
    state.add_argument("--ready", dest="ready", action="store_true", default=True)
    state.add_argument("--draft", dest="ready", action="store_false")
    proposal = subparsers.add_parser(
        "reconcile-draft-pr", help="deprecated: reconcile-pr --draft, kept for one release"
    )
    proposal.add_argument("repository", type=Path)
    proposal.add_argument("--branch", required=True)
    proposal.add_argument("--title", required=True)
    proposal.add_argument("--body-file", type=Path, required=True)
    proposal.add_argument("--commit-message", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as error:
        return int(error.code)
    try:
        if args.command == "reconcile-pr":
            reconcile_pr(
                args.repository,
                branch=args.branch,
                title=args.title,
                body=args.body_file.read_text(),
                commit_message=args.commit_message,
                base=args.base,
                ready=args.ready,
                supersede_prefix=args.supersede_prefix,
            )
            return 0
        if args.command == "reconcile-draft-pr":
            print("reconcile-draft-pr is deprecated: use reconcile-pr", file=sys.stderr)
            reconcile_draft_pr(
                args.repository,
                branch=args.branch,
                title=args.title,
                body=args.body_file.read_text(),
                commit_message=args.commit_message,
            )
            return 0
        if args.command == "prepare-consumer":
            prepare_consumer(args.repository, args.source_tag, args.source_commit, args.pack)
            return 0
        if args.command == "assert-codex-inventory":
            assert_codex_inventory(args.repository, args.source_tag, args.source_commit, args.pack)
            return 0
        if args.command == "changelog-check":
            check_changelog_names(args.root)
            return 0
        if args.command in ("cut-release", "release-verify"):
            if args.command == "cut-release":
                releases = cut_release(args.root, magnitude=args.magnitude, dry_run=args.dry_run)
            else:
                releases = verify_release(args.root, args.base, args.head)
                print(f"{args.head} is the release cut of {args.base}")
            for release in releases:
                suffix = f" ({' '.join(release.entries)})" if release.entries else " (lockstep)"
                print(f"{release.package} {release.version}{suffix}")
                if args.command == "cut-release" and args.dry_run:
                    print(release.section.rstrip("\n"))
            return 0
        if args.command == "release-tags":
            print("\n".join(release_tags(args.root)))
            return 0
        if args.command == "release-check":
            validate_release_candidate(args.package, args.tag)
            if not args.no_install:
                print(
                    check_installs_alone(
                        args.package.resolve().name,
                        args.tag,
                        pinned=pinned_apm(_repository_root(args.package) / "mise.toml"),
                    )
                )
            return 0
        if args.command == "smoke-run":
            commit = args.commit
            if not re.fullmatch(r"[0-9a-f]{40}", commit):
                commit = _git_output(["rev-parse", f"{commit}^{{commit}}"], cwd=Path.cwd())
            url, conclusion = run_smoke(commit)
            print(f"smoke run: {conclusion}: {url}")
            return 0 if conclusion == "success" else 1
        mode = "locked" if args.command == "check" else args.command
        result = qualify(args.package, mode, args.summary)
    except PortRequiredError as error:
        print(error, file=sys.stderr)
        directory = args.package.resolve().parent / "artifacts" / f"{args.package.name}-deltas"
        for item in write_deltas(directory, error):
            print(f"  {item.get('path', item['code'])}: {item['detail']}", file=sys.stderr)
        print(f"deltas: {directory / 'deltas'}", file=sys.stderr)
        return 5
    except ConfigurationError as error:
        print(error, file=sys.stderr)
        return 2
    except BreakingDriftError as error:
        print(error, file=sys.stderr)
        return 3
    except QualificationTimeoutError as error:
        print(error, file=sys.stderr)
        return MACHINE_EXIT
    except (QualificationError, GitHubError, OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 4
    if result.summary:
        print(result.summary, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
