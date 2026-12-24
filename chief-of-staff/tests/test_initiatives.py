"""initiatives.py: schema validation and atomic CLI upkeep for Factory Dashboard's initiatives.yml."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "skills" / "chief-of-staff" / "scripts" / "initiatives.py"
)


def run(*args: str, home: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *([f"--home={home}"] if home else []), *args],
        capture_output=True,
        text=True,
        check=False,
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
        "podman-pilot",
        "--title",
        "Rootless Podman Pilot",
        "--owner",
        "infra-pm",
        "--summary",
        "Preprod container rollout",
        "--label",
        "podman",
        "--issue",
        "owner-a/infra#530",
        "--pr",
        "owner-a/app#1412",
        "--session",
        "1ee4716a",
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
        "podman-pilot",
        "--issue",
        "owner-a/app#1409",
        "--clear-progress",
        home=tmp_path,
    )
    assert up2.returncode == 0, up2.stderr
    text = manifest.read_text()
    assert "owner-a/infra#530" in text and "owner-a/app#1409" in text
    assert "progress_override" not in text

    assert (
        run(
            "pause", "--id", "podman-pilot", "--reason", "host hold til 18:00Z", home=tmp_path
        ).returncode
        == 0
    )
    listed = run("list", home=tmp_path)
    assert listed.returncode == 0 and "[paused: host hold til 18:00Z]" in listed.stdout
    assert run("resume", "--id", "podman-pilot", home=tmp_path).returncode == 0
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
                "initiatives": [
                    {"id": "finished-one", "state": "done"},
                    {"id": "podman-pilot", "state": "active"},
                ]
            }
        )
    )
    pruned = run("prune", "--factory-json", str(snap), home=tmp_path)
    assert pruned.returncode == 0 and "pruned 1" in pruned.stdout
    out = run("list", home=tmp_path).stdout
    assert "podman-pilot" in out and "finished-one" not in out

    assert run("remove", "--id", "podman-pilot", home=tmp_path).returncode == 0
    assert run("remove", "--id", "podman-pilot", home=tmp_path).returncode == 1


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
