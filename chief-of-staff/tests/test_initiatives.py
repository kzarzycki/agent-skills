"""initiatives.py: schema validation and atomic CLI upkeep for Factory Dashboard's initiatives.yml."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts" / "initiatives.py"
)


def run(
    *args: str, home: Path | None = None, timeout: float | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *([f"--home={home}"] if home else []), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
        env={"PATH": os.environ["PATH"]},
    )


def test_missing_manifest_validates_empty(tmp_path: Path) -> None:
    done = run("validate", home=tmp_path)
    assert done.returncode == 0, done.stderr
    assert "0 initiatives" in done.stdout


def test_upsert_pause_resume_prune_and_remove_cli(tmp_path: Path) -> None:
    (tmp_path / "cos.yml").write_text("dashboard:\n  initiatives: custom-init.yml\n")
    up = run(
        "upsert",
        "--id",
        "widget-rewrite",
        "--title",
        "Widget Rewrite",
        "--owner",
        "example-pm",
        "--summary",
        "Example summary",
        "--label",
        "widget",
        "--issue",
        "owner-a/infra#1",
        "--pr",
        "owner-a/app#2",
        "--session",
        "00000000",
        "--progress",
        "40",
        home=tmp_path,
    )
    assert up.returncode == 0, up.stderr
    manifest = tmp_path / "custom-init.yml"
    assert manifest.exists()
    assert run("validate", home=tmp_path).returncode == 0

    # Updating preserves existing refs and appends new ones by default.
    up2 = run(
        "upsert",
        "--id",
        "widget-rewrite",
        "--issue",
        "owner-a/app#3",
        "--clear-progress",
        home=tmp_path,
    )
    assert up2.returncode == 0, up2.stderr
    text = manifest.read_text()
    assert "owner-a/infra#1" in text and "owner-a/app#3" in text
    assert "progress_override" not in text

    assert (
        run(
            "pause", "--id", "widget-rewrite", "--reason", "waiting on example", home=tmp_path
        ).returncode
        == 0
    )
    listed = run("list", home=tmp_path)
    assert listed.returncode == 0 and "[paused: waiting on example]" in listed.stdout
    assert run("resume", "--id", "widget-rewrite", home=tmp_path).returncode == 0
    assert "[paused:" not in run("list", home=tmp_path).stdout

    # Add a second entry and prune via factory JSON snapshot.
    assert (
        run("upsert", "--id", "finished-one", "--title", "Done thing", home=tmp_path).returncode
        == 0
    )
    snap = tmp_path / "data.json"
    snap.write_text(
        json.dumps(
            {
                "work": {
                    "main": [
                        {"id": "finished-one", "source": "manifest", "finished": True},
                        {"id": "widget-rewrite", "source": "manifest", "finished": False},
                    ]
                }
            }
        )
    )
    pruned = run("prune", "--factory-json", str(snap), home=tmp_path)
    assert pruned.returncode == 0 and "pruned 1" in pruned.stdout
    out = run("list", home=tmp_path).stdout
    assert "widget-rewrite" in out and "finished-one" not in out

    assert run("remove", "--id", "widget-rewrite", home=tmp_path).returncode == 0
    assert run("remove", "--id", "widget-rewrite", home=tmp_path).returncode == 1


def test_validation_rejects_bad_schema_and_refs(tmp_path: Path) -> None:
    bad = tmp_path / "initiatives.yml"
    bad.write_text(
        "initiatives:\n"
        "  - id: Bad Slug!\n"
        "    title: ''\n"
        "    issues: ['not-a-ref']\n"
        "    unknown_key: 1\n"
        "    progress_override: {pct: 150, updated_at: nope}\n"
    )
    done = run("validate", home=tmp_path)
    assert done.returncode == 1
    for expected in ("id:", "title:", "issues:", "unknown key", "pct:", "invalid ISO"):
        assert expected in done.stderr, done.stderr


def test_a_changing_command_waits_for_the_manifest_lock(tmp_path: Path) -> None:
    with (tmp_path / "initiatives.yml.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(subprocess.TimeoutExpired):
            run("upsert", "--id", "a", "--title", "t", home=tmp_path, timeout=2)
        assert run("list", home=tmp_path, timeout=30).returncode == 0  # reading takes no lock
    assert run("upsert", "--id", "a", "--title", "t", home=tmp_path).returncode == 0
