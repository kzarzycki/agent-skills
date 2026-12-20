"""agent-hygiene asks about a leftover temp-dir test container, an empty Omnigent tmux server and an oversized
fseventsd, once each, and stops none of them (#4749). `docker`, `ps` and `top` are fakes; names are fake."""

from __future__ import annotations

import os
import time

from test_agent_hygiene_drift import world

SOCK = "/tmp/omnigent-terminal-abc123/tmux.sock"


def started(hours_ago):
    return time.strftime(
        "%Y-%m-%dT%H:%M:%S.000000000Z", time.gmtime(time.time() - hours_ago * 3600)
    )


def fake(home, name, body):
    (home / "fakebin" / name).write_text(f"#!/bin/sh\n{body}\n")
    (home / "fakebin" / name).chmod(0o755)


def fake_docker(home, containers, daemon=True):
    rows = "\n".join(f"/{n}\t{s}\t{d}" for n, s, d in containers)
    fake(
        home,
        "docker",
        f"""case "$1" in info) exit {0 if daemon else 1};; ps) echo c1;; inspect) cat <<'E'\n{rows}\nE\n;; esac""",
    )


def fake_ps(home, *rows):
    uid = os.getuid()
    fake(
        home, "ps", "\n".join(f"echo '{pid} {ppid} {uid} {pid} S {cmd}'" for pid, ppid, cmd in rows)
    )


def asks(run):
    return [line for line in run("--hold-asks").splitlines() if line.startswith("ASK:")]


def test_a_temp_dir_container_up_over_a_day_is_asked_and_a_missing_docker_daemon_is_skipped(
    tmp_path, monkeypatch
):
    _c, _h, run, calls, _git = world(tmp_path, monkeypatch, ["acme/managed"])
    home = tmp_path.resolve()
    monkeypatch.setenv("TMPDIR", str(home / "scratch"))
    fake_docker(
        home,
        [
            ("old-test-db", started(30), str(home / "scratch/proj")),
            ("fresh-test-db", started(2), str(home / "scratch/proj")),
            ("real-app", started(300), "/srv/app"),
        ],
    )
    out = run("--hold-asks")
    assert "LEFTOVER container old-test-db: compose dir" in out and "days" in out, out
    assert "fresh-test-db" not in out and "real-app" not in out, out
    run()
    run()
    told = [t for r, t in calls if r is None and "old-test-db" in t]
    assert len(told) == 1 and "docker stop old-test-db" in told[0], calls
    fake_docker(home, [("old-test-db", started(30), str(home / "scratch/proj"))], daemon=False)
    assert "old-test-db" not in run("--dry-run"), "no daemon: skipped quietly"


def test_an_omnigent_tmux_server_with_no_child_is_asked_and_one_with_a_pane_is_not(
    tmp_path, monkeypatch
):
    _c, _h, run, calls, _git = world(tmp_path, monkeypatch, ["acme/managed"])
    fake_ps(
        tmp_path.resolve(),
        (500, 1, f"tmux -S {SOCK} new-session"),
        (501, 1, "tmux -S /tmp/omnigent-terminal-busy/tmux.sock new-session"),
        (502, 501, "-zsh"),
        (503, 777, "tmux -S /tmp/omnigent-terminal-owned/tmux.sock new-session"),
        (504, 1, "tmux -S /tmp/other/tmux.sock new-session"),
    )
    lines = asks(run)
    assert len(lines) == 1 and f"empty Omnigent tmux server 500 (socket {SOCK})" in lines[0], lines
    assert f"tmux -S {SOCK} kill-server" in lines[0], lines
    run()
    run()
    assert len([t for r, t in calls if r is None and "tmux server 500" in t]) == 1, calls


def test_an_fseventsd_over_the_threshold_counts_compressed_memory_and_advises_a_restart(
    tmp_path, monkeypatch
):
    _c, _h, run, _calls, _git = world(tmp_path, monkeypatch, ["acme/managed"])
    home = tmp_path.resolve()
    fake_ps(home, (90, 1, "/System/Library/CoreServices/fseventsd"))
    fake(home, "top", 'echo "Processes: 1 total"; echo; echo MEM; echo "6500M+"')
    lines = asks(run)
    assert len(lines) == 1 and "fseventsd 90 has a memory footprint over 6 GB" in lines[0], lines
    assert "sudo killall fseventsd" in lines[0], lines
    assert not asks_for(run, "--fseventsd-gb", "8"), "under a raised threshold"
    fake(home, "top", 'echo MEM; echo "900M"')
    assert not asks_for(run), "under the default 4 GB"


def asks_for(run, *flags):
    return [
        line
        for line in run("--hold-asks", *flags).splitlines()
        if line.startswith("ASK: fseventsd")
    ]
