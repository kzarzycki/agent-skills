"""Unit tests for the typed rule ledger (scripts/rules.py) and hygiene.py integration (#5494)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts"
RULES_SCRIPT = SCRIPTS / "rules.py"
HYGIENE_SCRIPT = SCRIPTS / "hygiene.py"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import rules

NOW = "2026-11-25T12:00:00Z"


def _run_rules(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(RULES_SCRIPT), "--home", str(home), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _write_yaml(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


# ── Schema checks (`rules.py check`) ─────────────────────────────────────────


def test_check_no_rules_file_exits_zero(tmp_path: Path) -> None:
    proc = _run_rules(tmp_path, "check", "--now", NOW)
    assert proc.returncode == 0
    assert "no rules.yml found" in proc.stdout


def test_check_valid_root_and_project_rules(tmp_path: Path) -> None:
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "no-force-push",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Never force-push shared branches.",
                    "source": "decision-card-101 (2026-11-01)",
                    "confirmed_at": "2026-11-10",
                    "supersedes": ["legacy-push-rule"],
                },
                {
                    "id": "freeze-releases",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Hold package releases during migration.",
                    "source": "chat 2026-11-20T09:00:00Z",
                    "expires": "2026-12-01T00:00:00Z",
                },
            ]
        },
    )
    _write_yaml(
        tmp_path / "projects" / "alpha" / "rules.yml",
        {
            "rules": [
                {
                    "id": "wa-flaky-runner",
                    "scope": "alpha",
                    "kind": "workaround",
                    "rule": "Pin CI runner image until upstream fix lands.",
                    "source": "https://github.com/example/alpha/issues/42",
                    "until_closed": "example/alpha#42",
                }
            ]
        },
    )
    proc = _run_rules(tmp_path, "check", "--now", NOW, "--json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    assert payload["rules_count"] == 3
    assert payload["errors"] == []


def test_check_rejects_sourceless_open_ended_temp_and_uncheckable_workaround(
    tmp_path: Path,
) -> None:
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "missing-source",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Keep PRs small.",
                },
                {
                    "id": "open-ended-temp",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Pause nightly deploys.",
                    "source": "chat 2026-11-24T10:00:00Z",
                },
                {
                    "id": "naive-temp-expires",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Pause builds.",
                    "source": "chat 2026-11-24T10:00:00Z",
                    "expires": "2026-11-30T12:00:00",
                },
                {
                    "id": "uncheckable-wa",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Retry API calls twice.",
                    "source": "chat 2026-11-24T10:00:00Z",
                },
                {
                    "id": "Bad_ID",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Invalid id format.",
                    "source": "chat 2026-11-24T10:00:00Z",
                    "unknown_key": "nope",
                },
            ]
        },
    )
    res = rules.check_home(tmp_path, now=NOW)
    assert res["ok"] is False
    joined = "\n".join(res["errors"])
    assert "missing-source.source" in joined
    assert "open-ended-temp.expires" in joined
    assert "naive-temp-expires.expires" in joined
    assert "uncheckable-wa.until_closed" in joined
    assert "rules[4].id" in joined
    assert "unknown key(s): unknown_key" in joined


def test_check_enforces_temporary_max_ttl_unless_overridden(tmp_path: Path) -> None:
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "too-long-temp",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Pause merges for a month.",
                    "source": "chat 2026-11-25T10:00:00Z",
                    "expires": "2026-12-25T00:00:00Z",
                },
                {
                    "id": "justified-long-temp",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Hold release during holiday freeze.",
                    "source": "decision-card-200",
                    "expires": "2026-12-25T00:00:00Z",
                    "ttl_override": "Owner-approved 30d holiday freeze",
                },
            ]
        },
    )
    res = rules.check_home(tmp_path, now=NOW)
    assert res["ok"] is False
    assert len(res["errors"]) == 1
    assert "too-long-temp.expires" in res["errors"][0]
    assert "exceeds max 14d" in res["errors"][0]


def test_check_rejects_duplicate_ids_scope_mismatch_and_supersedes_conflicts(
    tmp_path: Path,
) -> None:
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "dup-rule",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Original global rule.",
                    "source": "chat 2026-11-01",
                },
                {
                    "id": "new-rule",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Replaces old-rule.",
                    "source": "chat 2026-11-20",
                    "supersedes": ["dup-rule"],
                },
            ]
        },
    )
    _write_yaml(
        tmp_path / "projects" / "beta" / "rules.yml",
        {
            "rules": [
                {
                    "id": "dup-rule",
                    "scope": "beta",
                    "kind": "permanent",
                    "rule": "Duplicate id in project file.",
                    "source": "chat 2026-11-15",
                },
                {
                    "id": "wrong-scope",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Global rule placed in project file.",
                    "source": "chat 2026-11-15",
                },
            ]
        },
    )
    res = rules.check_home(tmp_path, now=NOW)
    assert res["ok"] is False
    joined = "\n".join(res["errors"])
    assert "duplicate rule id" in joined
    assert "expected 'beta' in project file, got 'global'" in joined
    assert "unresolved supersedes conflict" in joined


# ── Inheritance & read-time expiry (`rules.py active`) ───────────────────────


def test_active_inherits_global_and_scope_with_read_time_expiry_filtering(
    tmp_path: Path,
) -> None:
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "global-perm",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Keep boards under 4 KB.",
                    "source": "chat 2026-11-01",
                },
                {
                    "id": "global-temp-expired",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Expired temporary pause.",
                    "source": "chat 2026-11-10",
                    "expires": "2026-11-20T00:00:00Z",
                },
                {
                    "id": "global-temp-live",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Active temporary pause.",
                    "source": "chat 2026-11-24",
                    "expires": "2026-11-30T00:00:00Z",
                },
                {
                    "id": "other-proj-rule",
                    "scope": "gamma",
                    "kind": "permanent",
                    "rule": "Only for gamma.",
                    "source": "chat 2026-11-01",
                },
            ]
        },
    )
    _write_yaml(
        tmp_path / "projects" / "alpha" / "rules.yml",
        {
            "rules": [
                {
                    "id": "alpha-wa",
                    "scope": "alpha",
                    "kind": "workaround",
                    "rule": "Skip slow job on alpha.",
                    "source": "issue example/alpha#7",
                    "until_closed": "example/alpha#7",
                },
                {
                    "id": "alpha-temp-expired",
                    "scope": "alpha",
                    "kind": "temporary",
                    "rule": "Expired alpha rule.",
                    "source": "chat 2026-11-15",
                    "expires": "2026-11-25T11:59:59Z",
                },
            ]
        },
    )

    # CLI works with --home after subcommand too
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "active",
            "--scope",
            "alpha",
            "--home",
            str(tmp_path),
            "--now",
            NOW,
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    assert data["scope"] == "alpha"
    ids = [r["id"] for r in data["rules"]]
    assert ids == ["global-perm", "global-temp-live", "alpha-wa"]


# ── Pruning (`rules.py prune`) ───────────────────────────────────────────────


def test_prune_archives_expired_temp_and_closed_workarounds_and_surfaces_stale_and_sprawl(
    tmp_path: Path,
) -> None:
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "expired-pause",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Pause deploys overnight.",
                    "source": "chat 2026-11-10",
                    "expires": "2026-11-20T00:00:00Z",
                },
                {
                    "id": "live-pause",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Keep batch size at 1.",
                    "source": "chat 2026-11-24",
                    "expires": "2026-12-01T00:00:00Z",
                },
                {
                    "id": "stale-perm-confirmed",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Require two reviewers on infra.",
                    "source": "decision-card-10",
                    "confirmed_at": "2026-08-01",
                },
                {
                    "id": "stale-perm-from-source",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Run nightly smoke checks.",
                    "source": "chat 2026-09-01T08:00:00Z",
                },
                {
                    "id": "fresh-perm",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Keep changelog fragments per issue.",
                    "source": "chat 2026-11-01",
                    "confirmed_at": "2026-11-15",
                },
            ]
        },
    )
    _write_yaml(
        tmp_path / "projects" / "alpha" / "rules.yml",
        {
            "rules": [
                {
                    "id": "wa-closed",
                    "scope": "alpha",
                    "kind": "workaround",
                    "rule": "Pin dependency until bug is fixed.",
                    "source": "chat 2026-11-01",
                    "until_closed": "example/alpha#12",
                },
                {
                    "id": "wa-open",
                    "scope": "alpha",
                    "kind": "workaround",
                    "rule": "Retry flaky step.",
                    "source": "chat 2026-11-05",
                    "until_closed": "example/alpha#99",
                },
                {
                    "id": "wa-unreachable",
                    "scope": "alpha",
                    "kind": "workaround",
                    "rule": "Workaround on unreachable repo.",
                    "source": "chat 2026-11-05",
                    "until_closed": "example/private#5",
                },
                {
                    "id": "wa-condition",
                    "scope": "alpha",
                    "kind": "workaround",
                    "rule": "Keep fallback until kernel 6.12 rollout.",
                    "source": "chat 2026-11-05",
                    "until_closed": "condition: kernel >= 6.12 on all runners",
                },
            ]
        },
    )
    board = tmp_path / "board.md"
    board.write_text(
        "# Board\n\n"
        "## Standing decisions\n"
        "- See rules.yml for active standing rules.\n"
        "- Temporary: do not merge Friday afternoon PRs.\n\n"
        "## Active\n"
        "- lead-1\n",
        encoding="utf-8",
    )

    def fake_forge(ref: str) -> str:
        if ref == "example/alpha#12":
            return "closed"
        if ref == "example/alpha#99":
            return "open"
        raise RuntimeError("HTTP 404")

    # 1. Dry-run writes nothing
    dry = rules.prune_home(tmp_path, now=NOW, dry_run=True, forge_checker=fake_forge, board=board)
    assert {item["id"] for item in dry["archived"]} == {"expired-pause", "wa-closed"}
    assert not (tmp_path / "archive").exists()

    # 2. Real prune archives expired temporary + closed workaround, keeps the rest
    res = rules.prune_home(tmp_path, now=NOW, dry_run=False, forge_checker=fake_forge, board=board)
    assert {item["id"] for item in res["archived"]} == {"expired-pause", "wa-closed"}
    archive_file = tmp_path / "archive" / "rules-2026-11-25.yml"
    assert archive_file.is_file()
    archived_data = yaml.safe_load(archive_file.read_text(encoding="utf-8"))
    assert [r["id"] for r in archived_data["rules"]] == ["expired-pause", "wa-closed"]
    assert all("archived_at" in r and "archive_reason" in r for r in archived_data["rules"])

    root_after = yaml.safe_load((tmp_path / "rules.yml").read_text(encoding="utf-8"))
    assert [r["id"] for r in root_after["rules"]] == [
        "live-pause",
        "stale-perm-confirmed",
        "stale-perm-from-source",
        "fresh-perm",
    ]
    alpha_after = yaml.safe_load(
        (tmp_path / "projects" / "alpha" / "rules.yml").read_text(encoding="utf-8")
    )
    assert [r["id"] for r in alpha_after["rules"]] == [
        "wa-open",
        "wa-unreachable",
        "wa-condition",
    ]

    # Stale permanent rules surfaced (60d+); fresh permanent rule excluded
    stale_ids = {item["id"] for item in res["stale_permanent"]}
    assert stale_ids == {"stale-perm-confirmed", "stale-perm-from-source"}

    # Board sprawl flagged only for non-pointer bullet
    assert len(res["board_sprawl"]) == 1
    assert "do not merge Friday afternoon PRs" in res["board_sprawl"][0]

    # Unreachable forge lookup reported cleanly without archiving
    assert len(res["not_reached"]) == 1
    assert "example/private#5" in res["not_reached"][0]


def test_prune_no_forge_skips_github_lookups(tmp_path: Path) -> None:
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "wa-gh",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Keep retry enabled.",
                    "source": "chat 2026-11-20",
                    "until_closed": "example/repo#1",
                }
            ]
        },
    )
    called: list[str] = []
    res = rules.prune_home(
        tmp_path,
        now=NOW,
        no_forge=True,
        forge_checker=lambda ref: called.append(ref) or "closed",
    )
    assert called == []
    assert res["archived"] == []
    assert res["not_reached"] == []


# ── hygiene.py integration ───────────────────────────────────────────────────


def test_hygiene_graceful_noop_without_rules_yml(tmp_path: Path) -> None:
    (tmp_path / "tmp" / "loop").mkdir(parents=True)
    (tmp_path / "tmp" / "loop" / "chief-of-staff.md").write_text(
        "# Board\n\n## Standing decisions\n- Legacy prose rule before rules.yml adoption.\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(HYGIENE_SCRIPT),
            "--home",
            str(tmp_path),
            "--today",
            "2026-11-25",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null"},
    )
    assert proc.returncode == 0, proc.stderr
    rep = json.loads(proc.stdout)
    assert rep["rules"] == []


def test_hygiene_runs_rules_check_and_prune_when_present(tmp_path: Path) -> None:
    (tmp_path / "tmp" / "loop").mkdir(parents=True)
    (tmp_path / "tmp" / "loop" / "chief-of-staff.md").write_text(
        "# Board\n\n## Standing decisions\n- Untyped rule sneaking back in.\n",
        encoding="utf-8",
    )
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "expired-temp",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Expired temporary rule.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-10T00:00:00Z",
                },
                {
                    "id": "sourceless",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Missing source.",
                },
            ]
        },
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(HYGIENE_SCRIPT),
            "--home",
            str(tmp_path),
            "--today",
            "2026-11-25",
            "--no-rules-forge",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null"},
    )
    assert proc.returncode == 1
    rep = json.loads(proc.stdout)
    joined = "\n".join(rep["rules"])
    assert "sourceless.source" in joined
    assert "archived rule [expired-temp]" in joined
    assert "Untyped rule sneaking back in." in joined
    assert (tmp_path / "archive" / "rules-2026-11-25.yml").is_file()


# ── Pass 2 regression tests (F1, F3, F5-F10, F12) ────────────────────────────


def test_prune_archive_safety_and_idempotent_retry(tmp_path: Path) -> None:
    """F1: bad archive destinations never delete rules from the live ledger; retries dedupe."""
    ledger = tmp_path / "rules.yml"
    initial = {
        "rules": [
            {
                "id": "expired-only-copy",
                "scope": "global",
                "kind": "temporary",
                "rule": "Must not be lost if archive fails.",
                "source": "chat 2026-11-01",
                "expires": "2026-11-10T00:00:00Z",
            }
        ]
    }
    _write_yaml(ledger, initial)
    original_text = ledger.read_text(encoding="utf-8")

    # 1. Directory archive destination -> exit 1, live ledger untouched
    dir_dest = tmp_path / "archive_dir"
    dir_dest.mkdir()
    proc_dir = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "prune",
            "--home",
            str(tmp_path),
            "--now",
            NOW,
            "--no-forge",
            "--archive",
            str(dir_dest),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_dir.returncode == 1
    assert ledger.read_text(encoding="utf-8") == original_text

    # 2. Malformed archive YAML -> exit 1, live ledger untouched
    malformed = tmp_path / "malformed.yml"
    malformed.write_text("rules: [unclosed\n", encoding="utf-8")
    proc_bad = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "prune",
            "--home",
            str(tmp_path),
            "--now",
            NOW,
            "--no-forge",
            "--archive",
            str(malformed),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_bad.returncode == 1
    assert ledger.read_text(encoding="utf-8") == original_text

    # 3. Valid YAML of unexpected shape -> exit 1, archive & live ledger both untouched
    wrong_shape = tmp_path / "wrong-shape.yml"
    wrong_shape.write_text("entries:\n  - previous\n", encoding="utf-8")
    proc_shape = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "prune",
            "--home",
            str(tmp_path),
            "--now",
            NOW,
            "--no-forge",
            "--archive",
            str(wrong_shape),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_shape.returncode == 1
    assert ledger.read_text(encoding="utf-8") == original_text
    assert yaml.safe_load(wrong_shape.read_text(encoding="utf-8")) == {"entries": ["previous"]}

    # 4. Custom --archive destination writes newly archived record (F12) and deduplicates exact retries (F1)
    custom_archive = tmp_path / "custom-archive.yml"
    _write_yaml(
        custom_archive,
        {
            "rules": [
                {
                    "id": "unrelated-archived-rule",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Previously archived unrelated rule.",
                    "source": "chat 2026-10-01",
                    "expires": "2026-10-10T00:00:00Z",
                    "archived_at": "2026-10-11T00:00:00Z",
                    "archive_reason": "expired (2026-10-10T00:00:00Z)",
                    "archived_from": "rules.yml",
                }
            ]
        },
    )
    proc_ok = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "prune",
            "--home",
            str(tmp_path),
            "--now",
            NOW,
            "--no-forge",
            "--archive",
            str(custom_archive),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr
    archived_payload = yaml.safe_load(custom_archive.read_text(encoding="utf-8"))
    assert [r["id"] for r in archived_payload["rules"]] == [
        "unrelated-archived-rule",
        "expired-only-copy",
    ]
    assert yaml.safe_load(ledger.read_text(encoding="utf-8"))["rules"] == []

    # Simulate a retry after a crash between archive write and live ledger write:
    # restoring the identical live rule and pruning again at a later timestamp deduplicates it.
    ledger.write_text(original_text, encoding="utf-8")
    proc_retry = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "prune",
            "--home",
            str(tmp_path),
            "--now",
            "2026-11-25T13:00:00Z",
            "--no-forge",
            "--archive",
            str(custom_archive),
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_retry.returncode == 0, proc_retry.stderr
    retry_payload = yaml.safe_load(custom_archive.read_text(encoding="utf-8"))
    assert [r["id"] for r in retry_payload["rules"]] == [
        "unrelated-archived-rule",
        "expired-only-copy",
    ]
    assert yaml.safe_load(ledger.read_text(encoding="utf-8"))["rules"] == []


def test_archive_dedup_preserves_distinct_records_with_same_id(tmp_path: Path) -> None:
    """F1: archiving a re-added rule with the same id but different content/provenance preserves both."""
    archive_file = tmp_path / "archive" / "rules-2026-11-25.yml"
    _write_yaml(
        archive_file,
        {
            "rules": [
                {
                    "id": "reused-id",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "First version of rule.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-10T00:00:00Z",
                    "archived_at": "2026-11-11T00:00:00Z",
                    "archive_reason": "expired (2026-11-10T00:00:00Z)",
                    "archived_from": "rules.yml",
                }
            ]
        },
    )
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "reused-id",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Second distinct version of rule.",
                    "source": "chat 2026-11-15",
                    "expires": "2026-11-20T00:00:00Z",
                }
            ]
        },
    )
    res = rules.prune_home(tmp_path, now=NOW, no_forge=True, archive_path=archive_file)
    assert [a["id"] for a in res["archived"]] == ["reused-id"]
    archived = yaml.safe_load(archive_file.read_text(encoding="utf-8"))["rules"]
    assert len(archived) == 2
    assert [r["rule"] for r in archived] == [
        "First version of rule.",
        "Second distinct version of rule.",
    ]
    assert yaml.safe_load((tmp_path / "rules.yml").read_text(encoding="utf-8"))["rules"] == []


def test_prune_refuses_archive_pointing_at_live_ledger(tmp_path: Path) -> None:
    """F13: prune refuses with exit 1 before any write when --archive resolves to a live ledger."""
    root_ledger = tmp_path / "rules.yml"
    proj_ledger = tmp_path / "projects" / "alpha" / "rules.yml"
    _write_yaml(
        root_ledger,
        {
            "rules": [
                {
                    "id": "expired-root",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Must not be clobbered.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-10T00:00:00Z",
                }
            ]
        },
    )
    _write_yaml(
        proj_ledger,
        {
            "rules": [
                {
                    "id": "alpha-perm",
                    "scope": "alpha",
                    "kind": "permanent",
                    "rule": "Project rule.",
                    "source": "chat 2026-11-01",
                }
            ]
        },
    )
    root_before = root_ledger.read_text(encoding="utf-8")
    proj_before = proj_ledger.read_text(encoding="utf-8")

    symlink_archive = tmp_path / "sneaky-archive.yml"
    symlink_archive.symlink_to(root_ledger)

    for bad_archive in (root_ledger, proj_ledger, symlink_archive):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(RULES_SCRIPT),
                "prune",
                "--home",
                str(tmp_path),
                "--now",
                NOW,
                "--no-forge",
                "--archive",
                str(bad_archive),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 1
        assert "live rules ledger" in proc.stderr
        assert root_ledger.read_text(encoding="utf-8") == root_before
        assert proj_ledger.read_text(encoding="utf-8") == proj_before


def test_pm_active_from_project_dir_autodetects_coordinator_root(tmp_path: Path) -> None:
    """F3: invoking `rules.py active --scope alpha` inside projects/alpha inherits global rules."""
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "global-rule",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Inherited global rule.",
                    "source": "chat 2026-11-01",
                }
            ]
        },
    )
    alpha_dir = tmp_path / "projects" / "alpha"
    _write_yaml(
        alpha_dir / "rules.yml",
        {
            "rules": [
                {
                    "id": "alpha-rule",
                    "scope": "alpha",
                    "kind": "permanent",
                    "rule": "Project-scoped rule.",
                    "source": "chat 2026-11-02",
                }
            ]
        },
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "active",
            "--scope",
            "alpha",
            "--now",
            NOW,
            "--json",
        ],
        cwd=str(alpha_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert [r["id"] for r in payload["rules"]] == ["global-rule", "alpha-rule"]


def test_until_closed_rejects_placeholders_and_malformed_refs(tmp_path: Path) -> None:
    """F5: placeholders and malformed GitHub refs are rejected; valid refs and structured conditions pass."""
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "bad-tbd",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Placeholder.",
                    "source": "chat 2026-11-01",
                    "until_closed": "TBD",
                },
                {
                    "id": "bad-todo",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Placeholder todo.",
                    "source": "chat 2026-11-01",
                    "until_closed": "TODO",
                },
                {
                    "id": "bad-na",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Placeholder na.",
                    "source": "chat 2026-11-01",
                    "until_closed": "N/A",
                },
                {
                    "id": "bad-none",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Placeholder none.",
                    "source": "chat 2026-11-01",
                    "until_closed": "none",
                },
                {
                    "id": "bad-gh-ref",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Malformed ref.",
                    "source": "chat 2026-11-01",
                    "until_closed": "org/repo#abc",
                },
                {
                    "id": "bad-check-placeholder",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Check placeholder.",
                    "source": "chat 2026-11-01",
                    "until_closed": "check: TBD",
                },
                {
                    "id": "good-gh-ref",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Valid GitHub ref.",
                    "source": "chat 2026-11-01",
                    "until_closed": "org/repo#123",
                },
                {
                    "id": "good-check",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Valid check command.",
                    "source": "chat 2026-11-01",
                    "until_closed": "check: gh pr view 123 --json state",
                },
                {
                    "id": "good-condition",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Valid structured condition.",
                    "source": "chat 2026-11-01",
                    "until_closed": "condition: upstream v2.1 ships",
                },
            ]
        },
    )
    res = rules.check_home(tmp_path, now=NOW)
    assert res["ok"] is False
    joined = "\n".join(res["errors"])
    for bad_id in (
        "bad-tbd",
        "bad-todo",
        "bad-na",
        "bad-none",
        "bad-gh-ref",
        "bad-check-placeholder",
    ):
        assert f"{bad_id}.until_closed" in joined
    for good_id in ("good-gh-ref", "good-check", "good-condition"):
        assert good_id not in joined


def test_supersedes_conflicts_respect_expiry_and_disjoint_scopes(tmp_path: Path) -> None:
    """F6 & F12: expired entries and disjoint scopes do not trigger supersedes conflicts; duplicates still do."""
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "expired-exact",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Expires at exact NOW instant.",
                    "source": "chat 2026-11-20",
                    "expires": NOW,
                },
                {
                    "id": "replacement-for-expired",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Replaces expired-exact cleanly.",
                    "source": "chat 2026-11-25",
                    "supersedes": ["expired-exact"],
                },
            ]
        },
    )
    _write_yaml(
        tmp_path / "projects" / "alpha" / "rules.yml",
        {
            "rules": [
                {
                    "id": "alpha-active",
                    "scope": "alpha",
                    "kind": "permanent",
                    "rule": "Active in alpha.",
                    "source": "chat 2026-11-01",
                }
            ]
        },
    )
    _write_yaml(
        tmp_path / "projects" / "beta" / "rules.yml",
        {
            "rules": [
                {
                    "id": "beta-replaces-alpha",
                    "scope": "beta",
                    "kind": "permanent",
                    "rule": "Disjoint scope supersedes alpha-active.",
                    "source": "chat 2026-11-20",
                    "supersedes": ["alpha-active"],
                }
            ]
        },
    )
    res = rules.check_home(tmp_path, now=NOW)
    assert res["ok"] is True, res["errors"]

    # Exact expiry instant boundary in active_rules (F6 & F12): expires == NOW is NOT active
    active_at_now = rules.active_rules(tmp_path, scope="global", now=NOW)
    assert [r["id"] for r in active_at_now] == ["replacement-for-expired"]

    # 1 microsecond before NOW, expired-exact would be active, and replacement-for-expired supersedes it
    # (verifies active supersession filters out the superseded ID while returning the replacement, F12)
    active_before = rules.active_rules(tmp_path, scope="global", now="2026-11-25T11:59:59.999999Z")
    assert [r["id"] for r in active_before] == ["replacement-for-expired"]

    # F15: an EXPIRED replacement superseding a LIVE target passes check (exit 0) and active returns the live target
    expired_repl_home = tmp_path / "expired-replacement-home"
    _write_yaml(
        expired_repl_home / "rules.yml",
        {
            "rules": [
                {
                    "id": "live-target",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Still active because its temporary override expired.",
                    "source": "chat 2026-11-01",
                },
                {
                    "id": "expired-override",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Temporary override that already expired.",
                    "source": "chat 2026-11-10",
                    "expires": "2026-11-20T00:00:00Z",
                    "supersedes": ["live-target"],
                },
            ]
        },
    )
    proc_check = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "check",
            "--home",
            str(expired_repl_home),
            "--now",
            NOW,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_check.returncode == 0, proc_check.stderr
    assert [r["id"] for r in rules.active_rules(expired_repl_home, scope="global", now=NOW)] == [
        "live-target"
    ]

    # Duplicate IDs across the ledger are still detected even if one is expired
    _write_yaml(
        tmp_path / "projects" / "gamma" / "rules.yml",
        {
            "rules": [
                {
                    "id": "expired-exact",
                    "scope": "gamma",
                    "kind": "permanent",
                    "rule": "Duplicate of expired rule id.",
                    "source": "chat 2026-11-20",
                }
            ]
        },
    )
    dup_res = rules.check_home(tmp_path, now=NOW)
    assert dup_res["ok"] is False
    assert any("duplicate rule id" in e for e in dup_res["errors"])


def test_unquoted_yaml_utc_timestamps_in_source_and_confirmed_at(tmp_path: Path) -> None:
    """F7: unquoted YAML UTC timestamps in source and confirmed_at normalize identically to quoted strings."""
    (tmp_path / "rules.yml").write_text(
        "rules:\n"
        "  - id: unquoted-ts\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Unquoted timestamp provenance.\n"
        "    source: 2026-11-25T12:00:00Z\n"
        "    confirmed_at: 2026-11-25T12:00:00Z\n"
        "  - id: quoted-ts\n"
        "    scope: global\n"
        "    kind: permanent\n"
        "    rule: Quoted timestamp provenance.\n"
        '    source: "2026-11-25T12:00:00Z"\n'
        '    confirmed_at: "2026-11-25T12:00:00Z"\n',
        encoding="utf-8",
    )
    chk = rules.check_home(tmp_path, now=NOW)
    assert chk["ok"] is True, chk["errors"]
    active = rules.active_rules(tmp_path, scope="global", now=NOW)
    assert [r["id"] for r in active] == ["unquoted-ts", "quoted-ts"]
    assert active[0]["source"] == active[1]["source"] == "2026-11-25T12:00:00Z"
    assert active[0]["confirmed_at"] == active[1]["confirmed_at"] == "2026-11-25T12:00:00Z"


def test_expires_rejects_date_only_and_preserves_subsecond_precision(tmp_path: Path) -> None:
    """F8: date-only expires are rejected and subsecond timestamps are not prematurely expired."""
    (tmp_path / "rules.yml").write_text(
        "rules:\n"
        "  - id: date-only-unquoted\n"
        "    scope: global\n"
        "    kind: temporary\n"
        "    rule: Date-only unquoted.\n"
        "    source: chat 2026-11-25\n"
        "    expires: 2026-11-26\n"
        "  - id: date-only-quoted\n"
        "    scope: global\n"
        "    kind: temporary\n"
        "    rule: Date-only quoted.\n"
        "    source: chat 2026-11-25\n"
        '    expires: "2026-11-26"\n',
        encoding="utf-8",
    )
    bad = rules.check_home(tmp_path, now=NOW)
    assert bad["ok"] is False
    joined = "\n".join(bad["errors"])
    assert "date-only-unquoted.expires" in joined
    assert "date-only-quoted.expires" in joined

    # Subsecond precision preserved in check, active, and prune
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "subsec-rule",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Expires 900ms after whole second.",
                    "source": "chat 2026-11-25",
                    "expires": "2026-11-25T12:00:00.900Z",
                }
            ]
        },
    )
    assert rules.check_home(tmp_path, now=NOW)["ok"] is True
    active_before = rules.active_rules(tmp_path, scope="global", now="2026-11-25T12:00:00Z")
    assert [r["id"] for r in active_before] == ["subsec-rule"]
    assert active_before[0]["expires"] == "2026-11-25T12:00:00.9Z"

    prune_before = rules.prune_home(tmp_path, now="2026-11-25T12:00:00Z", no_forge=True)
    assert prune_before["archived"] == []

    active_at = rules.active_rules(tmp_path, scope="global", now="2026-11-25T12:00:00.900Z")
    assert active_at == []
    prune_at = rules.prune_home(tmp_path, now="2026-11-25T12:00:00.900Z", no_forge=True)
    assert [item["id"] for item in prune_at["archived"]] == ["subsec-rule"]


def test_hygiene_falls_back_to_root_board_md_when_configured_board_missing(
    tmp_path: Path,
) -> None:
    """F9: hygiene.py scans root board.md when default configured board does not exist."""
    (tmp_path / "board.md").write_text(
        "# Board\n\n## Standing decisions\n- Untyped rule in root board.md.\n",
        encoding="utf-8",
    )
    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "perm-ok",
                    "scope": "global",
                    "kind": "permanent",
                    "rule": "Keep rules typed.",
                    "source": "chat 2026-11-20",
                }
            ]
        },
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(HYGIENE_SCRIPT),
            "--home",
            str(tmp_path),
            "--today",
            "2026-11-25",
            "--no-rules-forge",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null"},
    )
    assert proc.returncode == 1
    rep = json.loads(proc.stdout)
    assert any("Untyped rule in root board.md." in line for line in rep["rules"])


def test_misspelled_top_level_wrapper_fails_check_while_empty_passes(tmp_path: Path) -> None:
    """F10: misspelled top-level mapping key (rulez:) fails check; empty files still pass."""
    (tmp_path / "rules.yml").write_text(
        "rulez:\n  - id: oops\n    scope: global\n    kind: permanent\n    rule: x\n    source: y\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "-B", str(RULES_SCRIPT), "check", "--home", str(tmp_path), "--now", NOW],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "rules:" in proc.stderr

    # Truly empty file passes
    (tmp_path / "rules.yml").write_text("", encoding="utf-8")
    proc_empty = subprocess.run(
        [sys.executable, "-B", str(RULES_SCRIPT), "check", "--home", str(tmp_path), "--now", NOW],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_empty.returncode == 0


def test_prune_refuses_archive_creating_absent_project_ledger(tmp_path: Path) -> None:
    """F18: prune --archive rules.yml from projects/alpha refuses even before projects/alpha/rules.yml exists."""
    root_ledger = tmp_path / "rules.yml"
    _write_yaml(
        root_ledger,
        {
            "rules": [
                {
                    "id": "expired-root",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Must not write archive into absent project ledger.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-10T00:00:00Z",
                }
            ]
        },
    )
    alpha_dir = tmp_path / "projects" / "alpha"
    alpha_dir.mkdir(parents=True)
    root_before = root_ledger.read_text(encoding="utf-8")

    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "prune",
            "--now",
            NOW,
            "--no-forge",
            "--archive",
            "rules.yml",
        ],
        cwd=str(alpha_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "live rules ledger" in proc.stderr
    assert not (alpha_dir / "rules.yml").exists()
    assert root_ledger.read_text(encoding="utf-8") == root_before


def test_prune_refuses_archive_under_nonexistent_project_dir(tmp_path: Path) -> None:
    """F13/F18: prune --no-forge --archive projects/alpha/rules.yml refuses even when projects/alpha does not exist."""
    root_ledger = tmp_path / "rules.yml"
    _write_yaml(
        root_ledger,
        {
            "rules": [
                {
                    "id": "expired-root",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Must not create projects/alpha/rules.yml as an archive.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-10T00:00:00Z",
                }
            ]
        },
    )
    assert not (tmp_path / "projects" / "alpha").exists()
    root_before = root_ledger.read_text(encoding="utf-8")

    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "prune",
            "--home",
            str(tmp_path),
            "--now",
            NOW,
            "--no-forge",
            "--archive",
            "projects/alpha/rules.yml",
        ],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "live rules ledger" in proc.stderr
    assert not (tmp_path / "projects" / "alpha").exists()
    assert root_ledger.read_text(encoding="utf-8") == root_before


def test_prune_holds_flock_during_writes_and_discovers_mid_forge_project_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F20: second nonblocking flock fails during archive/live writes; mid-forge project ledger joins pass 2."""
    import fcntl

    _write_yaml(
        tmp_path / "rules.yml",
        {
            "rules": [
                {
                    "id": "closing-workaround",
                    "scope": "global",
                    "kind": "workaround",
                    "rule": "Skip flaky test while upstream is broken.",
                    "source": "issue org/repo#42",
                    "until_closed": "org/repo#42",
                }
            ]
        },
    )
    lock_file = tmp_path / rules.RULES_LOCK_NAME
    real_atomic_write = rules._atomic_write_yaml
    locked_writes: list[Path] = []

    def _checking_atomic_write(path: Path, payload: object) -> None:
        with lock_file.open("a+", encoding="utf-8") as probe, pytest.raises(BlockingIOError):
            fcntl.flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        locked_writes.append(path.resolve())
        real_atomic_write(path, payload)

    monkeypatch.setattr(rules, "_atomic_write_yaml", _checking_atomic_write)

    beta_ledger = tmp_path / "projects" / "beta" / "rules.yml"

    def _forge_creates_project_ledger(ref: str) -> str:
        assert ref == "org/repo#42"
        # Phase 1 runs outside the lock, so a nonblocking flock succeeds here.
        with lock_file.open("a+", encoding="utf-8") as probe:
            fcntl.flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(probe.fileno(), fcntl.LOCK_UN)
        _write_yaml(
            beta_ledger,
            {
                "rules": [
                    {
                        "id": "beta-expired",
                        "scope": "beta",
                        "kind": "temporary",
                        "rule": "Expired rule added during forge lookup.",
                        "source": "chat 2026-11-01",
                        "expires": "2026-11-10T00:00:00Z",
                    },
                    {
                        "id": "beta-keep",
                        "scope": "beta",
                        "kind": "permanent",
                        "rule": "Active rule added during forge lookup.",
                        "source": "chat 2026-11-20",
                    },
                ]
            },
        )
        return "closed"

    res = rules.prune_home(tmp_path, now=NOW, forge_checker=_forge_creates_project_ledger)
    assert [a["id"] for a in res["archived"]] == ["closing-workaround", "beta-expired"]

    expected_archive = (tmp_path / "archive" / "rules-2026-11-25.yml").resolve()
    assert expected_archive in locked_writes
    assert (tmp_path / "rules.yml").resolve() in locked_writes
    assert beta_ledger.resolve() in locked_writes

    remaining_beta = yaml.safe_load(beta_ledger.read_text(encoding="utf-8"))["rules"]
    assert [r["id"] for r in remaining_beta] == ["beta-keep"]


def test_prune_archive_source_only_change_dedup_semantics(tmp_path: Path) -> None:
    """F21: archiving identical text/expiry with source card-a, card-b, card-b retains card-a and card-b once each."""
    archive_file = tmp_path / "archive" / "rules-2026-11-25.yml"
    for src in ("card-a", "card-b", "card-b"):
        _write_yaml(
            tmp_path / "rules.yml",
            {
                "rules": [
                    {
                        "id": "same-id",
                        "scope": "global",
                        "kind": "temporary",
                        "rule": "Identical rule text.",
                        "source": src,
                        "expires": "2026-11-10T00:00:00Z",
                    }
                ]
            },
        )
        res = rules.prune_home(tmp_path, now=NOW, no_forge=True, archive_path=archive_file)
        assert [a["id"] for a in res["archived"]] == ["same-id"]

    archived = yaml.safe_load(archive_file.read_text(encoding="utf-8"))["rules"]
    assert [r["source"] for r in archived] == ["card-a", "card-b"]


@pytest.mark.parametrize("layout", ["projects_symlink", "project_entry_dangling_symlink"])
def test_prune_refuses_archive_through_symlinked_projects_layout(
    tmp_path: Path, layout: str
) -> None:
    """F18: prune --no-forge --archive projects/alpha/rules.yml refuses when projects -> store or projects/alpha -> ../alpha-data."""
    root_ledger = tmp_path / "rules.yml"
    _write_yaml(
        root_ledger,
        {
            "rules": [
                {
                    "id": "expired-root",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Must not create project ledger through symlinked projects layout.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-10T00:00:00Z",
                }
            ]
        },
    )
    if layout == "projects_symlink":
        store = tmp_path / "store"
        store.mkdir()
        (tmp_path / "projects").symlink_to("store")
        absent_target = store / "alpha"
    else:
        projects_dir = tmp_path / "projects"
        projects_dir.mkdir()
        (projects_dir / "alpha").symlink_to("../alpha-data")
        absent_target = tmp_path / "alpha-data"

    assert not absent_target.exists()
    root_before = root_ledger.read_text(encoding="utf-8")

    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(RULES_SCRIPT),
            "prune",
            "--home",
            str(tmp_path),
            "--now",
            NOW,
            "--no-forge",
            "--archive",
            "projects/alpha/rules.yml",
        ],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "live rules ledger" in proc.stderr
    assert not absent_target.exists()
    assert root_ledger.read_text(encoding="utf-8") == root_before


def test_prune_refuses_archive_targeting_symlinked_live_ledger_alias(tmp_path: Path) -> None:
    """F23: projects/bravo/rules.yml symlinked to home/data.yml refuses archive targeting data.yml."""
    root_ledger = tmp_path / "rules.yml"
    _write_yaml(
        root_ledger,
        {
            "rules": [
                {
                    "id": "expired-root",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Must not overwrite aliased live project ledger.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-10T00:00:00Z",
                }
            ]
        },
    )
    data_file = tmp_path / "data.yml"
    _write_yaml(
        data_file,
        {
            "rules": [
                {
                    "id": "bravo-live",
                    "scope": "bravo",
                    "kind": "permanent",
                    "rule": "Live bravo rule stored at aliased data.yml.",
                    "source": "chat 2026-11-20",
                }
            ]
        },
    )
    bravo_dir = tmp_path / "projects" / "bravo"
    bravo_dir.mkdir(parents=True)
    (bravo_dir / "rules.yml").symlink_to(data_file)

    root_before = root_ledger.read_text(encoding="utf-8")
    data_before = data_file.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="live rules ledger"):
        rules.prune_home(tmp_path, now=NOW, no_forge=True, archive_path=data_file)

    assert root_ledger.read_text(encoding="utf-8") == root_before
    assert data_file.read_text(encoding="utf-8") == data_before

    # Directly verify the discovered-live-ledger check in _assert_archive_not_live_ledger.
    other_alias = tmp_path / "external-live.yml"
    with pytest.raises(ValueError, match="live rules ledger"):
        rules._assert_archive_not_live_ledger(
            other_alias,
            tmp_path,
            [(other_alias, "bravo")],
        )


def test_prune_auto_emits_policy_decisions_only_when_configured_and_not_dry_run(
    tmp_path: Path,
) -> None:
    """rules.py prune emits kind='policy' JSONL entries when decisions.file is configured (#5495)."""
    # 1. Standalone home (no cos.yml / decisions.file) emits nothing
    standalone = tmp_path / "standalone"
    _write_yaml(
        standalone / "rules.yml",
        {
            "rules": [
                {
                    "id": "expired-standalone",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Temp pause.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-10T00:00:00Z",
                }
            ]
        },
    )
    res_standalone = rules.prune_home(standalone, now=NOW, no_forge=True)
    assert [r["id"] for r in res_standalone["archived"]] == ["expired-standalone"]
    assert not list(standalone.rglob("decisions-*.jsonl"))

    # 2. Configured home: dry-run emits nothing; real prune emits kind='policy'
    configured = tmp_path / "configured"
    configured.mkdir()
    (configured / "cos.yml").write_text("decisions:\n  file: log/decisions.md\n", encoding="utf-8")
    _write_yaml(
        configured / "rules.yml",
        {
            "rules": [
                {
                    "id": "expired-temp",
                    "scope": "global",
                    "kind": "temporary",
                    "rule": "Temp freeze.",
                    "source": "chat 2026-11-01",
                    "expires": "2026-11-20T00:00:00Z",
                }
            ]
        },
    )
    _write_yaml(
        configured / "projects" / "alpha" / "rules.yml",
        {
            "rules": [
                {
                    "id": "wa-closed",
                    "scope": "alpha",
                    "kind": "workaround",
                    "rule": "Workaround for closed bug.",
                    "source": "example/alpha#77",
                    "until_closed": "example/alpha#77",
                }
            ]
        },
    )

    dry = rules.prune_home(configured, now=NOW, dry_run=True, forge_checker=lambda ref: "closed")
    assert len(dry["archived"]) == 2
    jsonl_path = configured / "tmp" / "loop" / "log" / "decisions-2026-11.jsonl"
    assert not jsonl_path.exists()

    real = rules.prune_home(configured, now=NOW, forge_checker=lambda ref: "closed")
    assert len(real["archived"]) == 2
    assert jsonl_path.is_file()
    records = [json.loads(ln) for ln in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 2
    assert all(r["kind"] == "policy" and r["actor"] == "cos" for r in records)
    by_scope = {r["scope"]: r for r in records}
    assert "expired-temp" in by_scope["global"]["summary"]
    assert "wa-closed" in by_scope["alpha"]["summary"]
    assert "example/alpha#77" in by_scope["alpha"]["refs"]


def test_emit_policy_decision_sanitizes_control_chars_and_multiline_fields(tmp_path: Path) -> None:
    """F2: emit_policy_decision collapses newlines, tabs, and control chars before JSONL append."""
    dec_path = tmp_path / "decisions.md"
    rules.emit_policy_decision(
        dec_path,
        scope="global",
        summary="Pruned rule\tr1\n(expired)",
        why="Line 1\nLine 2\r\nLine 3\x00end",
        undo="Restore\tr1\nfrom archive",
        actor="cos",
        refs=["rules.yml#r1\n", "  archive/rules.yml\t"],
        now="2026-11-25T12:00:00Z",
    )
    jsonl_path = tmp_path / "decisions-2026-11.jsonl"
    records = [json.loads(ln) for ln in jsonl_path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 1
    rec = records[0]
    assert rec["summary"] == "Pruned rule r1 (expired)"
    assert rec["why"] == "Line 1 Line 2 Line 3 end"
    assert rec["undo"] == "Restore r1 from archive"
    assert rec["refs"] == ["rules.yml#r1", "archive/rules.yml"]
