"""gh-quota: the logging shim leaves gh's output and exit code alone and logs one masked line per call; the report
ranks callers; rate counts spend across a reset."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "gh-quota" / "scripts"
spec = importlib.util.spec_from_file_location("gh_quota", SCRIPTS / "gh_quota.py")
assert spec and spec.loader
gq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gq)

FAKE_GH = """#!/bin/sh
printf 'out:%s\\n' "$*"
printf 'err:%s\\n' "$*" >&2
read -r line && printf 'stdin:%s\\n' "$line"
exit 3
"""


@pytest.fixture
def setup(tmp_path: Path) -> tuple[dict[str, str], Path]:
    real = tmp_path / "real"
    real.mkdir()
    (real / "gh").write_text(FAKE_GH)
    (real / "gh").chmod(0o755)
    shims = tmp_path / "shims"
    log = tmp_path / "calls.log"
    env = {
        "PATH": f"{shims}:{real}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "GH_QUOTA_LOG": str(log),
        "OMNIGENT_SESSION_ID": "s1",
        "SECRET_ENV": "never-logged",  # pragma: allowlist secret
    }
    assert gq.install(shims, env["PATH"]) == 0
    return env, log


def test_the_shim_keeps_output_exit_code_and_stdin(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    done = subprocess.run(
        ["gh", "api", "repos/o/r/pulls/12"],
        input="hello\n",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stdout, done.stderr) == (
        3,
        "out:api repos/o/r/pulls/12\nstdin:hello\n",
        "err:api repos/o/r/pulls/12\n",
    )
    [line] = log.read_text().splitlines()
    when, host, session, cwd, parent, args = line.split("\t")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", when)
    assert (session, args) == ("s1", "api repos/o/r/pulls/12")
    assert host and cwd and parent


def test_the_shim_masks_tokens_and_logs_no_env(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    token = "ghp_" + "A1b2" * 9
    subprocess.run(
        [
            "gh",
            "api",
            "user",
            "-H",
            f"Authorization: token {token}",
            "-f",
            f"note=github_pat_{'x' * 30}",
        ],
        input="",
        env=env,
        capture_output=True,
        check=False,
    )
    text = log.read_text()
    assert token not in text and "github_pat_x" not in text and "never-logged" not in text
    assert "Authorization: ***" in text and "github_pat_***" in text and "A1b2" not in text


def test_a_log_it_cannot_write_never_stops_the_call(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, _ = setup
    blocked = tmp_path / "file"
    blocked.write_text("")
    env = {**env, "GH_QUOTA_LOG": str(blocked / "calls.log")}
    done = subprocess.run(
        ["gh", "status"], input="", env=env, capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout) == (3, "out:status\n")


def test_install_refuses_a_real_gh_and_a_folder_behind_it(
    tmp_path: Path, setup: tuple[dict[str, str], Path]
) -> None:
    env, _ = setup
    real = tmp_path / "real"
    assert gq.install(real, env["PATH"]) == 1
    assert "gh-quota's logging shim" not in (real / "gh").read_text()
    behind = tmp_path / "behind"
    assert gq.install(behind, f"{real}:{behind}") == 1
    assert gq.install(tmp_path / "shims", env["PATH"]) == 0  # again over its own copy


def test_report_ranks_callers_and_folds_numbers(tmp_path: Path) -> None:
    now = datetime.now(UTC)
    stamp = lambda minutes: (now - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        f"{stamp(1)}\th1\ts1\t/w\tpython3 /a/b/approvals.py land --wait\tapi repos/o/r/pulls/{n}/reviews"
        for n in (1, 2, 3)
    ]
    lines.append(f"{stamp(2)}\th2\t-\t/w\tpython3 /c/omnigent_agent.py supervise\tpr view 5")
    lines.append(f"{stamp(90)}\th3\t-\t/w\told caller\tapi x")  # outside the window
    log = tmp_path / "calls.log"
    log.write_text("\n".join(lines) + "\nnot a line\n")
    counted = gq.tally([log], now - timedelta(minutes=10))
    assert (
        counted[("h1", "s1", "python3 approvals.py land --wait", "api repos/o/r/pulls/N/reviews")]
        == 3
    )
    text = gq.report(counted, 10, 20)
    assert text.splitlines()[0] == "4 gh calls in the last 10 min (0.4/min), by caller:"
    assert text.index("approvals.py land --wait") < text.index("omnigent_agent.py supervise")
    assert "old caller" not in text
    posted = tmp_path / "counts.tsv"
    posted.write_text("".join(f"{n}\t{h}\t{s}\t{p}\t{c}\n" for (h, s, p, c), n in counted.items()))
    assert gq.read_counts([posted]) == counted


def test_spent_counts_across_a_reset() -> None:
    assert gq.spent([(0, 100, 1), (60, 250, 1), (120, 40, 2), (180, 90, 2)]) == 150 + 40 + 50


def test_spent_skips_a_sample_from_another_bucket() -> None:
    # a first reply from another token's window (10 used) is not 4061 calls spent in a minute
    assert gq.spent([(0, 10, 5), (60, 4071, 9), (120, 4117, 9)]) == 46


def test_shim_runs_under_plain_sh() -> None:
    assert subprocess.run(["sh", "-n", str(SCRIPTS / "gh")], check=False).returncode == 0
    assert os.access(SCRIPTS / "gh", os.X_OK)


def logged_args(log: Path) -> list[str]:
    return [line.split("\t")[5] for line in log.read_text().splitlines()]


def test_the_shim_passes_each_argument_whole(setup: tuple[dict[str, str], Path]) -> None:
    env, _ = setup
    done = subprocess.run(
        ["gh", "api", "-f", "body=two words", "*"],
        input="",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout.splitlines()[0] == "out:api -f body=two words *"
    # a fake gh that counts its arguments shows "a b" stayed one
    real = Path(env["PATH"].split(":")[1]) / "gh"
    real.write_text('#!/bin/sh\necho "$#"\n')
    assert (
        subprocess.run(
            ["gh", "a b", "c"], env=env, capture_output=True, text=True, check=False
        ).stdout
        == "2\n"
    )


@pytest.mark.parametrize(
    ("args", "hidden"),
    [
        (["api", "user", "-H", "AUTHORIZATION: bearer abc123secret"], "abc123secret"),
        (["api", "x", "-f", "token=" + "0123456789abcdef" * 2 + "01234567"], "0123456789abcdef"),
        (["secret", "set", "NAME", "--body", "s3cr3t-value"], "s3cr3t-value"),
        (["secret", "set", "NAME", "--body=s3cr3t-value"], "s3cr3t-value"),
        (["variable", "set", "NAME", "-b", "s3cr3t-value"], "s3cr3t-value"),
        (["api", "x", "-F", "client_secret=s3cr3t-value"], "s3cr3t-value"),
    ],
)
def test_the_shim_masks_secret_values(
    setup: tuple[dict[str, str], Path], args: list[str], hidden: str
) -> None:
    env, log = setup
    subprocess.run(["gh", *args], input="", env=env, capture_output=True, check=False)
    assert hidden not in log.read_text() and "***" in log.read_text()


def test_the_shim_logs_both_session_ids_and_cuts_long_arguments(
    setup: tuple[dict[str, str], Path],
) -> None:
    env, log = setup
    env = {**env, "OMNIGENT_RUNNER_PRIMARY_SESSION_ID": "p1"}
    subprocess.run(
        ["gh", "api", "-f", "body=" + "x" * 1000],
        input="",
        env=env,
        capture_output=True,
        check=False,
    )
    line = log.read_text().splitlines()[-1].split("\t")
    assert line[2] == "s1/p1" and len(line[5]) == 400


def test_a_shell_parent_names_the_command_that_ran_it(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    subprocess.run(
        ["python3", "-c", "import subprocess; subprocess.run(['sh', '-c', 'gh x; true'])"],
        env=env,
        check=False,
    )
    parent = log.read_text().splitlines()[-1].split("\t")[4]
    assert parent.startswith("python3 -c import subprocess") and " > sh -c gh x; true" in parent


SHIM_TOOLS = (
    "sh",
    "dirname",
    "basename",
    "head",
    "grep",
    "mkdir",
    "date",
    "hostname",
    "uname",
    "ps",
    "cut",
    "tr",
    "sed",
    "cksum",
)


def tools_only(tmp_path: Path) -> Path:
    """A folder of the shim's own tools and no gh: a CI runner has a real gh in /usr/bin."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for tool in SHIM_TOOLS:
        if found := shutil.which(tool):
            (tools / tool).symlink_to(found)
    return tools


def test_a_second_copy_is_skipped_and_no_real_gh_exits_127(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, log = setup
    other = tmp_path / "other"
    other.mkdir()
    (other / "gh").write_bytes((SCRIPTS / "gh").read_bytes())
    (other / "gh").chmod(0o755)
    env = {**env, "PATH": f"{tmp_path / 'shims'}:{other}:{env['PATH']}"}
    done = subprocess.run(
        ["gh", "status"], input="", env=env, capture_output=True, text=True, check=False, timeout=10
    )
    assert (done.returncode, done.stdout) == (3, "out:status\n") and len(
        log.read_text().splitlines()
    ) == 1
    tools = tools_only(tmp_path)
    alone = {**env, "PATH": f"{tmp_path / 'shims'}:{other}:{tools}"}
    done = subprocess.run(
        ["gh", "status"], env=alone, capture_output=True, text=True, check=False, timeout=10
    )
    assert done.returncode == 127 and "no real gh" in done.stderr


def test_command_keeps_the_route_past_flags() -> None:
    assert (
        gq.command("api -X POST repos/o/r/pulls/12/reviews -f body=x")
        == "api POST repos/o/r/pulls/N/reviews"
    )
    assert (
        gq.command("api -H Accept:x repos/o/r/commits/abcdef1234567/status")
        == "api repos/o/r/commits/N/status"
    )
    assert gq.command("api --method=PATCH repos/o/r/issues/5") == "api PATCH repos/o/r/issues/N"
    assert gq.command("pr view 5 --json x") == "pr view"


def test_the_report_reads_a_flag_value_with_a_space(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    subprocess.run(
        ["gh", "api", "-H", "Accept: x", "repos/o/r/rulesets/7"],
        input="",
        env=env,
        capture_output=True,
        check=False,
    )
    assert gq.command(logged_args(log)[-1]) == "api repos/o/r/rulesets/N"


@pytest.mark.parametrize("flag", ["-bs3cr3t-value", "-b=s3cr3t-value"])
def test_a_joined_secret_body_is_masked(setup: tuple[dict[str, str], Path], flag: str) -> None:
    env, log = setup
    subprocess.run(
        ["gh", "secret", "set", "NAME", flag], input="", env=env, capture_output=True, check=False
    )
    assert "s3cr3t-value" not in log.read_text()


def test_a_token_in_the_parent_command_is_masked(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    hexed = "0123456789abcdef" * 2 + "01234567"
    subprocess.run(
        ["sh", "-c", f"GH_TOKEN={hexed} gh x; X={hexed}; true"],
        env=env,
        check=False,
        capture_output=True,
    )
    assert hexed not in log.read_text()


def test_the_host_falls_back_to_uname(setup: tuple[dict[str, str], Path], tmp_path: Path) -> None:
    env, log = setup
    fakes = tmp_path / "fakes"
    fakes.mkdir()
    (fakes / "hostname").write_text("#!/bin/sh\nexit 1\n")
    (fakes / "uname").write_text("#!/bin/sh\necho fallback.example\n")
    for fake in fakes.iterdir():
        fake.chmod(0o755)
    env = {**env, "PATH": f"{tmp_path / 'shims'}:{fakes}:{env['PATH']}"}
    subprocess.run(["gh", "x"], input="", env=env, capture_output=True, check=False)
    assert log.read_text().splitlines()[-1].split("\t")[1] == "fallback"


@pytest.mark.parametrize(
    "value",
    ["body=it's done", "Authorization: token abc", "a\tb", "x\ny"],
)
def test_a_flag_value_with_a_quote_tab_or_newline_keeps_the_route(
    setup: tuple[dict[str, str], Path], value: str
) -> None:
    env, log = setup
    subprocess.run(
        [
            "gh",
            "api",
            "-H" if value.startswith("Auth") else "-f",
            value,
            "repos/o/r/issues/1/comments",
        ],
        input="",
        env=env,
        capture_output=True,
        check=False,
    )
    assert gq.command(logged_args(log)[-1]) == "api repos/o/r/issues/N/comments"


def test_a_named_token_in_the_parent_is_masked_whatever_its_shape(
    setup: tuple[dict[str, str], Path],
) -> None:
    env, log = setup
    subprocess.run(
        ["sh", "-c", "gh_token=not-hex-but-secret; GH_TOKEN=s3cr3t-not-hex gh x; true"],
        env=env,
        check=False,
        capture_output=True,
    )
    assert "s3cr3t-not-hex" not in log.read_text()


def test_a_token_past_the_parent_cut_leaves_no_part_of_itself(
    setup: tuple[dict[str, str], Path],
) -> None:
    env, log = setup
    hexed = "0123456789abcdef" * 2 + "01234567"
    subprocess.run(
        ["sh", "-c", f"X={'y' * 170} {hexed}; gh x; true"],
        env=env,
        check=False,
        capture_output=True,
    )
    assert "0123456789abcdef0123" not in log.read_text()  # pragma: allowlist secret


def test_spent_counts_nothing_for_a_step_back_to_an_earlier_window() -> None:
    assert gq.spent([(0, 4000, 9), (60, 10, 5)]) == 0  # an older window's reply, not a reset


def test_a_quote_without_whitespace_is_quoted_too(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    subprocess.run(
        ["gh", "api", "-H", "Accept: x", "-f", "body=don't", "repos/o/r/issues/1/comments"],
        input="",
        env=env,
        capture_output=True,
        check=False,
    )
    assert gq.command(logged_args(log)[-1]) == "api repos/o/r/issues/N/comments"


def test_a_one_word_authorization_value_keeps_the_route(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    subprocess.run(
        ["gh", "api", "-H", "authorization:abc", "repos/o/r/pulls/3"],
        input="",
        env=env,
        capture_output=True,
        check=False,
    )
    assert "abc" not in logged_args(log)[-1]
    assert gq.command(logged_args(log)[-1]) == "api repos/o/r/pulls/N"


def test_a_lowercase_token_name_in_the_parent_is_masked(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    subprocess.run(
        ["sh", "-c", "gh_token=lower-s3cr3t; gh x; true"], env=env, check=False, capture_output=True
    )
    assert "lower-s3cr3t" not in log.read_text()


def test_the_grandparent_is_masked_too(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    hexed = "0123456789abcdef" * 2 + "01234567"
    script = f"import subprocess; x = 'GH_TOKEN=grand-s3cr3t {hexed}'; subprocess.run(['sh', '-c', 'gh x; true'])"
    subprocess.run(["python3", "-c", script], env=env, check=False, capture_output=True)
    parent = log.read_text().splitlines()[-1].split("\t")[4]
    assert " > sh -c" in parent and "grand-s3cr3t" not in parent and hexed not in parent


def test_a_long_interpreter_path_keeps_the_script_name(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, log = setup
    deep = tmp_path.joinpath(*["d" * 30] * 6)
    deep.mkdir(parents=True)
    script = deep / "approvals.py"
    script.write_text("import subprocess, sys; subprocess.run(['gh', 'x'])\n")
    subprocess.run(
        ["python3", str(script), "land", "--wait"], env=env, check=False, capture_output=True
    )
    assert log.read_text().splitlines()[-1].split("\t")[4] == "python3 approvals.py land --wait"


def test_a_macos_framework_python_is_logged_as_python3(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, log = setup
    framework = tmp_path / "Python.app" / "Contents" / "MacOS"
    framework.mkdir(parents=True)
    (framework / "Python").symlink_to(sys.executable)
    script = tmp_path / "approvals.py"
    script.write_text("import subprocess; subprocess.run(['gh', 'x'])\n")
    subprocess.run(
        [str(framework / "Python"), str(script), "land"], env=env, check=False, capture_output=True
    )
    assert log.read_text().splitlines()[-1].split("\t")[4] == "python3 approvals.py land"


@pytest.mark.parametrize(
    "header",
    [
        "Authorization: Digest x1secret",
        "Authorization: Bot x1secret",
        "Authorization: bearer  x1secret",
        "Authorization:Bearer x1secret",
        "Authorization: Api-Key x1secret",
        'Authorization: Digest username="u", response="x1secret"',
    ],
)
def test_any_authorization_scheme_is_masked(
    setup: tuple[dict[str, str], Path], header: str
) -> None:
    env, log = setup
    subprocess.run(
        ["gh", "api", "-H", header, "repos/o/r/pulls/3"],
        input="",
        env=env,
        capture_output=True,
        check=False,
    )
    assert "x1secret" not in log.read_text()
    assert gq.command(logged_args(log)[-1]) == "api repos/o/r/pulls/N"


def test_an_authorization_header_in_the_parent_is_masked(
    setup: tuple[dict[str, str], Path],
) -> None:
    env, log = setup
    subprocess.run(
        ["sh", "-c", "gh x; : -H Authorization: Bearer p4rent; : Authorization: Api-Key p5rent"],
        env=env,
        check=False,
        capture_output=True,
    )
    assert "p4rent" not in log.read_text() and "p5rent" not in log.read_text()


def test_a_long_grandparent_path_keeps_its_script_name(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, log = setup
    deep = tmp_path.joinpath(*["d" * 30] * 6)
    deep.mkdir(parents=True)
    script = deep / "land.py"
    script.write_text("import subprocess; subprocess.run(['sh', '-c', 'gh x; true'])\n")
    subprocess.run(["python3", str(script), "--wait"], env=env, check=False, capture_output=True)
    assert (
        log.read_text().splitlines()[-1].split("\t")[4].startswith("python3 land.py --wait > sh -c")
    )


def test_a_token_with_a_slash_is_masked_whole(setup: tuple[dict[str, str], Path]) -> None:
    env, log = setup
    subprocess.run(
        ["sh", "-c", "GH_TOKEN=abc/def123 gh x; true"], env=env, check=False, capture_output=True
    )
    assert "def123" not in log.read_text()  # the mask runs before paths are cut to their file names


@pytest.fixture
def managed(setup: tuple[dict[str, str], Path], tmp_path: Path) -> tuple[dict[str, str], Path]:
    """A fake mise shim (a gh that runs the next gh on PATH) ahead of the logging shim, the real gh behind both."""
    env, log = setup
    mise = tmp_path / ".local" / "share" / "mise" / "shims"
    mise.mkdir(parents=True)
    (mise / "gh").write_text(
        '#!/bin/sh\nme=$(cd "$(dirname "$0")" && pwd -P)\nIFS=:\nfor d in $PATH; do\n'
        '  [ "$d" = "$me" ] && continue\n  [ -x "$d/gh" ] && exec "$d/gh" "$@"\ndone\nexit 1\n'
    )
    (mise / "gh").chmod(0o755)
    return {**env, "PATH": f"{mise}:{env['PATH']}"}, log


def test_a_mise_shim_ahead_of_the_shim_reaches_the_real_gh_with_one_log_line(
    managed: tuple[dict[str, str], Path],
) -> None:
    env, log = managed
    done = subprocess.run(
        ["gh", "--version"], env=env, input="", capture_output=True, text=True, check=False
    )
    assert (done.returncode, done.stdout) == (3, "out:--version\n")
    assert len(log.read_text().splitlines()) == 1


def test_a_mise_shim_behind_the_shim_is_skipped_too(
    managed: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, log = managed
    mise = env["PATH"].split(":")[0]
    rest = env["PATH"].split(":")[1:]
    env = {**env, "PATH": ":".join([rest[0], mise, *rest[1:]])}
    done = subprocess.run(
        ["gh", "x"], env=env, input="", capture_output=True, text=True, check=False
    )
    assert done.stdout == "out:x\n"
    assert len(log.read_text().splitlines()) == 1


def test_gh_quota_real_still_overrides_the_lookup(
    managed: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, log = managed
    other = tmp_path / "other"
    other.mkdir()
    (other / "gh").write_text("#!/bin/sh\necho other\n")
    (other / "gh").chmod(0o755)
    done = subprocess.run(
        ["gh", "v"],
        env={**env, "GH_QUOTA_REAL": str(other / "gh")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout == "other\n"
    assert len(log.read_text().splitlines()) == 1


def test_install_warns_when_a_version_manager_shim_is_ahead(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    real = tmp_path / "real"
    mise = tmp_path / "mise" / "shims"
    for folder in (real, mise):
        folder.mkdir(parents=True)
    for folder in (real, mise):
        (folder / "gh").write_text(FAKE_GH)
        (folder / "gh").chmod(0o755)
    path = f"{mise}:{tmp_path / 'bin'}:{real}"
    assert gq.install(tmp_path / "bin", path) == 0
    assert "mise/shims" in capsys.readouterr().err
    assert gq.install(tmp_path / "bin", f"{tmp_path / 'bin'}:{mise}:{real}") == 0
    assert capsys.readouterr().err == ""


def test_real_ghs_skips_a_version_manager_shim_and_a_link_to_mise(  # pragma: allowlist secret
    tmp_path: Path,
) -> None:
    real = tmp_path / "real"
    mise = tmp_path / "mise" / "shims"
    linked = tmp_path / "linked"
    for folder in (real, mise, linked):
        folder.mkdir(parents=True)
    for folder in (real, mise):
        (folder / "gh").write_text(FAKE_GH)
        (folder / "gh").chmod(0o755)
    binary = tmp_path / "bin" / "mise"
    binary.parent.mkdir()
    binary.write_text("#!/bin/sh\n")
    binary.chmod(0o755)
    (linked / "gh").symlink_to(binary)
    assert gq.real_ghs(f"{mise}:{linked}:{real}") == [real / "gh"]


# `gh api rate_limit` answers from a counter the headers of a real call disagree with (#4963). Each call reads the next
# `used remaining reset` line of its bucket's file, the last one again once they run out.
HEADERS_GH = """#!/bin/sh
here=$(dirname "$0")
echo "$*" >>"$here/calls"
case "$*" in
"api rate_limit") echo '{"resources":{"core":{"limit":5000,"used":254,"remaining":4746,"reset":9}}}'; exit 0 ;;
"api -i user") bucket=core ;;
"api graphql -i "*) bucket=graphql ;;
*) exit 1 ;;
esac
n=$(($(cat "$here/$bucket.n" 2>/dev/null || echo 0) + 1))
echo $n >"$here/$bucket.n"
line=$(sed -n "${n}p" "$here/$bucket")
[ -n "$line" ] || line=$(tail -n 1 "$here/$bucket")
set -- $line
[ "$1" = none ] && { echo 'connect: refused' >&2; exit 1; }
status='200 OK'
code=0
[ "$2" = 0 ] && { status='403 Forbidden'; code=1; }
printf 'HTTP/2.0 %s\r\nX-Ratelimit-Limit: 5000\r\nX-Ratelimit-Remaining: %s\r\n' "$status" "$2"
printf 'X-Ratelimit-Reset: %s\r\nx-ratelimit-used: %s\r\n\r\n{}\n' "$3" "$1"
exit $code
"""


def headers_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **buckets: list[str]) -> Path:
    (tmp_path / "gh").write_text(HEADERS_GH)
    (tmp_path / "gh").chmod(0o755)
    for bucket, lines in buckets.items():
        (tmp_path / bucket).write_text("".join(f"{line}\n" for line in lines))
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}/usr/bin{os.pathsep}/bin")
    return tmp_path / "calls"


def run_rate(monkeypatch: pytest.MonkeyPatch, samples: int, bucket: str = "core") -> int:
    """`rate` over exactly `samples` samples: a fake clock that each sleep moves a minute on."""
    now = [0.0]
    # the module's own `time`, never the real module's functions: another thread's sleep would move the clock
    clock = SimpleNamespace(
        monotonic=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)
    )
    monkeypatch.setattr(gq, "time", clock)
    return gq.main(["rate", "--minutes", str(samples - 1), "--every", "60", "--bucket", bucket])


def test_rate_reads_the_headers_of_a_refused_call_not_rate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls_made = headers_gh(tmp_path, monkeypatch, core=["5000 0 9"])
    assert run_rate(monkeypatch, 2) == 0
    out = capsys.readouterr().out
    assert "core used 5000/5000, 0 left" in out and "4746" not in out
    assert "core: 0 calls" in out
    assert calls_made.read_text().splitlines() == ["api -i user", "api -i user"]


@pytest.mark.parametrize(
    ("lines", "total"),
    [
        (
            ["100 4900 9", "111 4889 9", "112 4888 9"],
            10,
        ),  # each answered sample's own call is left out
        (
            ["100 4900 9", "5000 0 9"],
            4900,
        ),  # a refused call is not counted by GitHub, so nothing to leave out
        (
            ["100 4900 9", "41 4959 99"],
            40,
        ),  # after a reset the new window's count holds the sample's call too
    ],
)
def test_rate_leaves_its_own_calls_out(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    lines: list[str],
    total: int,
) -> None:
    headers_gh(tmp_path, monkeypatch, core=lines)
    assert run_rate(monkeypatch, len(lines)) == 0
    assert f"core: {total} calls" in capsys.readouterr().out


def test_rate_samples_graphql_with_a_graphql_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls_made = headers_gh(tmp_path, monkeypatch, graphql=["10 4990 9", "31 4969 9"])
    assert run_rate(monkeypatch, 2, "graphql") == 0
    assert "graphql: 20 calls" in capsys.readouterr().out
    assert all(call.startswith("api graphql -i ") for call in calls_made.read_text().splitlines())


def test_rate_skips_a_reply_without_the_headers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    headers_gh(tmp_path, monkeypatch, core=["none", "100 4900 9"])
    assert run_rate(monkeypatch, 2) == 1
    err = capsys.readouterr().err
    assert "core not read" in err and "connect: refused" in err
    assert "too few" in err


# A launcher wrapper: a `gh` script that looks `gh` up on PATH again, skipping only its own folder (#5373).
# `{add}` lets a test model a launcher that puts a folder back on PATH before it looks.
WRAPPER = """#!/bin/sh
{add}
own=$(cd "$(dirname "$0")" && pwd -P)
ifs=$IFS
IFS=:
for dir in $PATH; do
    [ -x "$dir/gh" ] && [ "$(cd "$dir" && pwd -P)" != "$own" ] || continue
    IFS=$ifs
    {run} "$dir/gh" "$@"
    exit
done
echo "wrapper: no gh" >&2
exit 127
"""


def wrapped(
    env: dict[str, str], tmp_path: Path, *, run: str = "", add: str = "", first: bool = False
) -> dict[str, str]:
    """`env` with a launcher wrapper on PATH, behind the shim or (`first`) ahead of it."""
    folder = tmp_path / "launcher"
    folder.mkdir()
    (folder / "gh").write_text(WRAPPER.format(run=run, add=add))
    (folder / "gh").chmod(0o755)
    shims, rest = env["PATH"].split(":", 1)
    order = [str(folder), shims, rest] if first else [shims, str(folder), rest]
    return {**env, "PATH": ":".join(order)}


def call(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    # the timeout is what fails a recursion loop
    return subprocess.run(
        ["gh", *args], input="", env=env, capture_output=True, text=True, check=False, timeout=20
    )


@pytest.mark.parametrize("first", [False, True], ids=["behind", "ahead"])
@pytest.mark.parametrize("run", ["exec", ""], ids=["execs", "spawns"])
def test_a_path_searching_wrapper_never_loops_and_counts_once(
    setup: tuple[dict[str, str], Path], tmp_path: Path, run: str, first: bool
) -> None:
    env, log = setup
    done = call(wrapped(env, tmp_path, run=run, first=first), "status")
    assert (done.returncode, done.stdout) == (3, "out:status\n")
    assert logged_args(log) == ["status"]


@pytest.mark.parametrize("run", ["exec", ""], ids=["execs", "spawns"])
def test_a_wrapper_that_puts_the_shim_back_on_path_reaches_the_next_gh(
    setup: tuple[dict[str, str], Path], tmp_path: Path, run: str
) -> None:
    env, log = setup
    add = f'PATH="{tmp_path / "shims"}:$PATH"'
    done = call(wrapped(env, tmp_path, run=run, add=add), "status")
    assert (done.returncode, done.stdout) == (3, "out:status\n")
    assert logged_args(log) == ["status"]


def test_a_wrapper_with_no_gh_to_reach_is_refused_not_looped(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, _ = setup
    add = f'PATH="{tmp_path / "shims"}:$PATH"'
    env = wrapped(env, tmp_path, add=add)
    (tmp_path / "real" / "gh").unlink()
    env = {**env, "PATH": env["PATH"].replace("/usr/bin:/bin", str(tools_only(tmp_path)))}
    done = call(env, "status")
    assert done.returncode == 127 and "calling back into" in done.stderr


def test_gh_quota_real_naming_a_wrapper_does_not_loop(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, log = setup
    add = f'PATH="{tmp_path / "shims"}:$PATH"'
    env = wrapped(env, tmp_path, add=add)
    env = {**env, "GH_QUOTA_REAL": str(tmp_path / "launcher" / "gh")}
    done = call(env, "status")
    assert (done.returncode, done.stdout) == (3, "out:status\n")
    assert logged_args(log) == ["status"]


def test_a_binary_gh_keeps_the_shim_on_path_so_its_own_calls_count(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, log = setup
    # a binary, as the real gh is: `sh` under the name gh, standing for gh running an extension that calls gh
    real = tmp_path / "real" / "gh"
    real.unlink()
    shutil.copy(Path(shutil.which("sh") or "/bin/sh").resolve(), real)
    real.chmod(0o755)
    done = call(env, "-c", "command -v gh")
    assert done.stdout == f"{tmp_path / 'shims' / 'gh'}\n"
    done = call(env, "-c", "gh -c true")
    assert done.returncode == 0 and logged_args(log)[-2:] == ["-c 'gh -c true'", "-c true"]


def test_find_system_gh_takes_a_binary_over_a_wrapper_and_skips_every_shim(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, _ = setup
    other = tmp_path / "other"
    other.mkdir()
    shutil.copy(SCRIPTS / "gh", other / "gh")
    env = wrapped(env, tmp_path)
    binary = tmp_path / "bin"
    binary.mkdir()
    (binary / "gh").write_bytes(b"\x7fELF")
    (binary / "gh").chmod(0o755)
    path = f"{tmp_path / 'shims'}:{other}:{tmp_path / 'launcher'}:{binary}"
    assert gq.find_system_gh(path) == binary / "gh"
    assert gq.find_system_gh(f"{other}:{tmp_path / 'launcher'}") == tmp_path / "launcher" / "gh"
    assert gq.find_system_gh(str(other)) is None


def test_rate_runs_the_launcher_ahead_of_a_binary_gh_and_skips_every_shim(
    setup: tuple[dict[str, str], Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, log = setup
    # the next gh answers only with the credential the launcher sets; a binary gh behind them has none
    (tmp_path / "real" / "gh").write_text(
        '#!/bin/sh\n[ -n "$LAUNCHER_TOKEN" ] || exit 4\n'
        "printf 'X-Ratelimit-Limit: 5000\\nX-Ratelimit-Remaining: 4999\\n"
        "X-Ratelimit-Used: 1\\nX-Ratelimit-Reset: 9\\n\\n'\n"
    )
    other = tmp_path / "other"
    other.mkdir()
    shutil.copy(SCRIPTS / "gh", other / "gh")
    binary = tmp_path / "bin"
    binary.mkdir()
    shutil.copy(Path(shutil.which("false") or "/bin/false").resolve(), binary / "gh")
    env = wrapped(env, tmp_path, add="export LAUNCHER_TOKEN=1", first=True)
    monkeypatch.delenv("LAUNCHER_TOKEN", raising=False)
    monkeypatch.setenv("PATH", f"{other}:{env['PATH']}:{binary}")
    monkeypatch.setenv("HOME", env["HOME"])
    monkeypatch.setenv("GH_QUOTA_LOG", str(log))
    assert gq.read_headers("core")[0]["used"] == 1
    assert not log.exists()


def test_rate_through_a_wrapper_logs_nothing(
    setup: tuple[dict[str, str], Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env, log = setup
    (tmp_path / "real" / "gh").write_text(
        "#!/bin/sh\nprintf 'X-Ratelimit-Limit: 5000\\nX-Ratelimit-Remaining: 4999\\n"
        "X-Ratelimit-Used: 1\\nX-Ratelimit-Reset: 9\\n\\n'\n"
    )
    env = wrapped(env, tmp_path, first=True)
    for name in ("PATH", "HOME", "GH_QUOTA_LOG"):
        monkeypatch.setenv(name, env[name])
    found, own = gq.read_headers("core")
    assert (found["used"], own) == (1, 1)
    assert not log.exists()


def test_a_script_gh_runs_without_any_shim_folder_on_path(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, _ = setup
    other = tmp_path / "other"
    other.mkdir()
    shutil.copy(SCRIPTS / "gh", other / "gh")
    (tmp_path / "real" / "gh").write_text('#!/bin/sh\nprintf "%s" "$PATH"\n')
    shims, rest = env["PATH"].split(":", 1)
    done = call({**env, "PATH": f"{shims}:{other}:{rest}"}, "status")
    assert done.stdout == rest


def test_a_pr_created_through_a_calling_back_wrapper_is_recorded_once(
    setup: tuple[dict[str, str], Path], tmp_path: Path
) -> None:
    env, _ = setup
    (tmp_path / "real" / "gh").write_text("#!/bin/sh\necho https://github.com/o/r/pull/7\n")
    driver = tmp_path / "driver.py"
    seen = tmp_path / "recorded"
    driver.write_text(
        f"import sys\nopen({str(seen)!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
    )
    env = wrapped(env, tmp_path, add=f'PATH="{tmp_path / "shims"}:$PATH"')
    env = {**env, "GH_QUOTA_OMNIGENT": str(driver)}
    env["PATH"] += f":{Path(sys.executable).parent}"
    assert call(env, "pr", "create").returncode == 0
    assert seen.read_text() == "own-pr o/r#7\n"
