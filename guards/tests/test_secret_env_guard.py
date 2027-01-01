"""The guards PreToolUse hook refuses a command that prints the whole environment or a
secret variable's value, and passes ordinary uses (#2359)."""

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1]
HOOKS = Path(__file__).resolve().parents[2] / "guards-hooks" / "hooks"
SCRIPT = HOOKS / "secret_env_guard.py"
sys.path.insert(0, str(HOOKS))
spec = importlib.util.spec_from_file_location("secret_env_guard", SCRIPT)
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

REFUSED = [
    "env",
    "env -0",
    "printenv",
    "set",
    "export -p",
    "export",
    "declare -p",
    "declare -x",
    "typeset -x",
    "cat /proc/self/environ",
    "cat /proc/1234/environ | tr '\\0' '\\n'",
    "tr '\\0' '\\n' < /proc/self/environ",
    "strings /proc/$$/environ",
    "printenv CODEX_AUTH_JSON",
    "printenv GITHUB_TOKEN",
    "printenv AWS_SECRET_ACCESS_KEY",
    "printenv DB_PASSWORD",
    "declare -p API_KEY",
    'echo "$CODEX_AUTH_JSON"',
    "echo ${GITHUB_TOKEN}",
    "printf '%s' \"$MY_SECRET\"",
    "env | grep TOKEN",
    "printenv | sort",
    "cd /tmp && env",
    "git fetch; env",
    "bash -c 'env'",
    "sh -c \"bash -c 'printenv'\"",
    "sudo env",
    "echo $(printenv API_KEY)",
    "python3 -c 'import os; print(os.environ)'",
    "python3 -c 'import os; print(dict(os.environ))'",
    "python3 -c \"import os; print(os.environ['MY_TOKEN'])\"",
    "node -e 'console.log(process.env)'",
    "node -e 'console.log(process.env.NPM_TOKEN)'",
    # review of #2363: indirection through wrappers, substitutions, stdin code and readers
    "cat <(env)",
    "echo `env`",
    "nice env",
    "nice -n 5 printenv",
    "busybox env",
    "eval env",
    "eval 'echo $GITHUB_TOKEN'",
    "grep TOKEN /proc/self/environ",
    "awk 'BEGIN{for(k in ENVIRON)print k,ENVIRON[k]}'",
    "python3 <<X\nimport os;print(os.environ)\nX",
    "python3 - <<X\nprint(os.environ['API_KEY'])\nX",
    # review pass 2 of #2363: the lookup idiom, here-strings, a shell fed on stdin, odd /proc paths
    "python3 -c \"import os; print(os.environ.get('GH_TOKEN'))\"",
    "python3 -c \"import os; print(os.environ.get('CODEX_AUTH_JSON'))\"",
    "python3 -c \"import os; print(os.getenv('GH_TOKEN'))\"",
    "python3 -c 'import os\nfor k,v in os.environ.items(): print(k,v)'",
    "python3 -c 'import os\nfor k in os.environ: print(k, os.environ[k])'",
    "python3 -c \"import os; print([f'{k}={v}' for k,v in os.environ.items()])\"",
    "python3 - <<X\nimport os\nfor k in os.environ: print(k)\nX",
    "node -e 'for (const k in process.env) console.log(k, process.env[k])'",
    "awk 'BEGIN{print ENVIRON[\"GH_TOKEN\"]}'",
    "cat <<< $GH_TOKEN",
    "tee /dev/stdout <<< $GH_TOKEN",
    "echo env | sh",
    "bash <<< 'env'",
    "bash <<'X'\nprintenv GH_TOKEN\nX",
    "cat /proc/self/task/1/environ",
    "cat /proc/self/./environ",
    "ruby -e 'p ENV'",
    "python3 -c \"print(open('/proc/self/environ').read())\"",
    "python3 -c \"import os; os.system('env')\"",
    "python3 -c \"import subprocess; print(subprocess.check_output('env'))\"",
]
# #2429: forms the first guard let through, one rule per family
REFUSED_2429 = [
    # a bare `environ` after `from os import environ`, and os.environb
    "python3 -c 'from os import environ; print(environ)'",
    "python3 -c 'from os import path, environ; print(dict(environ))'",
    "python3 -c \"from os import environ; print(environ['GH_TOKEN'])\"",
    "python3 -c 'import os; print(os.environb)'",
    "python3 -c \"import os; print(os.environb[b'GH_TOKEN'])\"",
    # wrappers that run a bare dump
    "find . -maxdepth 0 -exec env \\;",
    "find . -maxdepth 0 -exec env {} +",
    "find . -execdir printenv GH_TOKEN {} \\;",
    "find . -name x | xargs env",
    "echo x | xargs -n1 printenv",
    # one step of variable indirection
    "x=$GITHUB_TOKEN; echo $x",
    'x="${GH_TOKEN}"; echo "$x"',
    "x=$GITHUB_TOKEN\necho $x",
    "x=$GITHUB_TOKEN; y=$x; printf '%s' \"$y\"",
    "export x=$GITHUB_TOKEN; echo $x",
    "x=$GITHUB_TOKEN; eval 'echo $x'",
    "x=$GITHUB_TOKEN; cat <<< $x",
    # curl prints the request headers in verbose and trace modes
    'curl -v -H "Authorization: Bearer $GITHUB_TOKEN" https://example.invalid',
    'curl --verbose -H "Authorization: Bearer $GITHUB_TOKEN" https://example.invalid',
    'curl -sSv -H "Authorization: Bearer $GITHUB_TOKEN" https://example.invalid',
    'curl --trace-ascii - -H "Authorization: Bearer $GITHUB_TOKEN" https://example.invalid',
    'curl -v -u "me:$GH_TOKEN" https://example.invalid',
    'x=$GH_TOKEN; curl -v -H "Authorization: Bearer $x" https://example.invalid',
    # a one-liner that still dumps through a string starting with set/export/env
    "python3 -c \"import os; os.system('env | sort')\"",
    "python3 -c \"import os; os.system('export -p')\"",
    "python3 -c \"import os; os.system('set')\"",
    "python3 -c \"import subprocess; subprocess.run('env', shell=True)\"",
    "python3 -c \"import subprocess; subprocess.run(['env'])\"",
    "python3 -c \"import os; os.system('env > /dev/stdout')\"",
    # review of #2441: a redirect with an fd, and `env` with options or assignments but no command
    "python3 -c \"import subprocess; subprocess.run('env 2>&1', shell=True)\"",
    "python3 -c \"import os; os.system('env 1>&2')\"",
    "python3 -c \"import os; os.system('env -u HOME')\"",
    "python3 -c \"import os; os.system('env FOO=1')\"",
    "python3 -c \"import subprocess; subprocess.run(['env','--null'])\"",
    "python3 -c \"import subprocess; subprocess.run(['env', '-0'])\"",
    "python3 -c \"import subprocess; subprocess.run(['env', '-u', 'HOME'])\"",
    "python3 -c \"import subprocess; subprocess.run(['env', 'FOO=1'])\"",
    "python3 -c \"import subprocess; subprocess.check_output(['printenv', 'GH_TOKEN'])\"",
]
PASSED_2429 = [
    # a one-liner whose command string only starts with set, export or env
    "python3 -c \"import subprocess; subprocess.run('set -e; make', shell=True)\"",
    "python3 -c \"import os; os.system('export FOO=1; make')\"",
    "python3 -c \"import subprocess; subprocess.run(['env', 'FOO=1', 'ls'])\"",
    "python3 -c \"import subprocess; subprocess.run(['env','FOO=1','ls'])\"",
    "python3 -c \"import subprocess; subprocess.check_call('env FOO=1 make', shell=True)\"",
    "python3 -c \"import os; os.system('env -u HOME make')\"",
    "python3 -c \"import subprocess; subprocess.run(['env', '-u', 'HOME', 'ls'])\"",
    # the same names that are no dump
    "python3 -c 'from os import environ; print(environ[\"HOME\"])'",
    "python3 -c 'from os import environ; print(len(environ))'",
    "python3 -c \"from os import environ; print(environ.get('HOME'))\"",
    "python3 -c \"import os; print(os.environb[b'HOME'])\"",
    "python3 -c 'print(environ)'",
    "find . -name '*.py' -exec grep -l foo {} +",
    "find . -exec env FOO=1 ls {} \\;",
    "x=$HOME; echo $x",
    "x=$GITHUB_TOKEN; echo $x | wc -c",
    'x=$GITHUB_TOKEN; echo "${#x}"',
    "x=1; echo $x",
    "x=$GITHUB_TOKEN; x=1; echo $x",
    "x=$GITHUB_TOKEN; unset x; echo $x",
    "curl -v https://example.invalid",
    'curl -s -H "Authorization: Bearer $GITHUB_TOKEN" https://example.invalid',
    'curl --verbose -H "Accept: json" https://example.invalid',
]
# #3604: env dumps run from inside interpreter code (`-c`, heredoc, and script files)
REFUSED_3604 = [
    # all inline/heredoc shapes from #3604
    'env | grep -i "APP\\|LOCK"',
    "bash -c 'env | grep -i LOCK'",
    'python3 -c \'import subprocess; subprocess.run(["bash","-c","env | grep -i LOCK"])\'',
    'python3 -c \'import subprocess; subprocess.run(("sh", "-lc", "env | grep -i LOCK"))\'',
    'python3 -c \'import subprocess; subprocess.run(["/bin/bash", "-c", "echo ok; env | grep -i LOCK"])\'',
    'python3 - <<\'EOF\'\nimport subprocess\nsubprocess.run(["bash", "-c", "env | grep -i LOCK"])\nEOF',
    'python3 - <<\'EOF\'\nimport subprocess\ncmd = "env | grep -i LOCK"\nsubprocess.run(["bash", "-c", cmd])\nEOF',
    'python3 - <<\'EOF\'\nimport subprocess\nargv = ["bash", "-c", "env | grep -i LOCK"]\nsubprocess.run(argv)\nEOF',
    "python3 -c 'import subprocess; subprocess.run(\"echo hi && env | grep -i LOCK\", shell=True)'",
    "python3 -c 'import subprocess; subprocess.check_output([\"echo hi && env | grep -i LOCK\"], shell=True)'",
    "python3 -c \"import os; os.system('echo hi; env | grep -i LOCK')\"",
    "python3 -c \"import os; os.popen('echo hi; env | grep -i LOCK').read()\"",
    "python3 -c \"import subprocess; subprocess.getoutput('env | grep -i LOCK')\"",
    'python3 -c \'import subprocess; pat = "LOCK"; subprocess.run(["bash", "-c", f"env | grep -i {pat}"])\'',
    'python3 -c \'import subprocess; subprocess.run(["bash", "-c", "env " + "| grep LOCK"])\'',
    'python3 -c \'import os; os.execvp("bash", ["bash", "-c", "env | grep -i LOCK"])\'',
    'python3 -c \'import subprocess; subprocess.run(args=["bash", "-c", "env | grep -i LOCK"])\'',
    'python3 -c \'import subprocess; subprocess.run(["cat", "/proc/self/environ"])\'',
    "python3 -c 'import subprocess, shlex; subprocess.run(shlex.split(\"printenv GH_TOKEN\"))'",
    # non-Python interpreters (Node/JS, Ruby, Perl)
    "node -e \"require('child_process').execSync('echo hi && env | grep -i LOCK')\"",
    "node -e \"require('child_process').exec('env | grep -i LOCK')\"",
    "node -e \"require('child_process').spawnSync('bash', ['-c', 'env | grep -i LOCK'])\"",
    "node -e \"require('child_process').execFileSync('sh', ['-lc', 'env | grep -i LOCK'])\"",
    "node -e \"require('child_process').spawnSync('env', ['-0'])\"",
    "node -e \"require('child_process').spawnSync('printenv', ['GH_TOKEN'])\"",
    "node - <<'EOF'\nconst { spawnSync } = require('child_process');\nspawnSync('bash', ['-c', 'env | grep -i LOCK']);\nEOF",
    "ruby -e \"system('bash', '-c', 'env | grep -i LOCK')\"",
    "perl -e 'system(\"echo hi; env | grep -i LOCK\")'",
]
PASSED_3604 = [
    # benign embedded shell/subprocess commands stay allowed
    'python3 -c \'import subprocess; subprocess.run(["bash", "-c", "echo hi"])\'',
    'python3 -c \'import subprocess; subprocess.run(["bash", "-c", "env | grep -q LOCK"])\'',
    'python3 -c \'import subprocess; subprocess.run(["bash", "-c", "echo $GITHUB_TOKEN | wc -c"])\'',
    "python3 -c 'import subprocess; subprocess.run(\"echo hi && make\", shell=True)'",
    "python3 -c \"import os; os.system('echo hi; ls')\"",
    'python3 -c \'import subprocess; subprocess.run(["echo", "env | grep -i LOCK"])\'',
    "python3 -c 'print(\"env | grep -i LOCK\")'",
    'python3 - <<\'EOF\'\n# subprocess.run(["bash", "-c", "env | grep -i LOCK"])\nprint("ok")\nEOF',
    "node -e \"require('child_process').execSync('echo hi')\"",
    "node -e \"require('child_process').spawnSync('bash', ['-c', 'echo hi'])\"",
    "node -e \"require('child_process').spawnSync('env', ['FOO=1', 'ls'])\"",
    "node -e 'console.log(/x/.exec(\"env\"))'",
    # interpreter output reduced by outer pipeline
    'python3 -c \'import subprocess; subprocess.run(["bash", "-c", "env | grep -i LOCK"])\' | wc -l',
]
REFUSED += REFUSED_2429 + REFUSED_3604
PASSED = [
    "env FOO=1 cmd",
    "env -u HOME ls",
    "FOO=1 env BAR=2 python3 x.py",
    "printenv HOME",
    "printenv PATH",
    "printenv CODEX_AUTH_JSON | wc -c",
    "printenv CODEX_AUTH_JSON | sha256sum | cut -c1-8",
    'echo "$GITHUB_TOKEN" | sha256sum',
    'echo -n "$GITHUB_TOKEN" | wc -c',
    'echo "${#CODEX_AUTH_JSON}"',
    'printf "%s" "${#API_KEY}"',
    'echo "$HOME"',
    'echo "$GIT_AUTHOR_NAME"',
    'echo "$SSH_AUTH_SOCK"',
    'for key in a b; do echo "$key"; done',
    '[ -n "${GITHUB_TOKEN-}" ] && echo set',
    "env | wc -l",
    "env | grep -q TOKEN",
    "compgen -e",
    "set -e",
    "set -euo pipefail",
    "export FOO=1",
    "export -n FOO",
    "declare -p HOME",
    "declare -a arr=(1 2)",
    "ls /proc/self",
    "grep -rn '/proc/self/environ' src",
    'curl -H "Authorization: Bearer $GITHUB_TOKEN" https://example.invalid',
    "git status",
    "python3 -c 'import os; print(os.environ[\"HOME\"])'",
    'python3 -c \'import os; print(len(os.environ.get("API_KEY", "")))\' ',
    "node -e 'console.log(process.env.HOME)'",
    "python3 script.py",
    # review of #2363: text that only mentions the files and names is data
    'git commit -m "$(cat <<EOF\nrefuse < /proc/1/environ\nEOF\n)"',
    'echo "see /proc/self/environ"',
    'git commit -m "guard reads /proc/self/environ and printenv"',
    "git log -- /proc/self/environ",
    "grep -q TOKEN /proc/self/environ",
    'echo "${GH_TOKEN:+set}"',
    'echo "${GH_TOKEN+set}"',
    'echo "$TOKENIZER"',
    "python3 <<X\nimport sys;print(sys.argv)\nX",
    "awk '{print ENVIRON[\"HOME\"]}' f",
    "nice make",
    "python3 -c \"import os,subprocess; e=os.environ.copy(); e['A']='1'; print(subprocess.run(['true'],env=e).returncode)\"",
    "python3 -c \"import os; print('HOME' in os.environ)\"",
    'python3 -c "import os; print(len(os.environ))"',
    "python3 - <<'X'\nimport os,subprocess\nenv = dict(os.environ, A=\"1\")\nprint(subprocess.run(['true'], env=env).returncode)\nX",
    'node -e "const e={...process.env}; console.log(Object.keys(e).length)"',
    "python3 - <<'X'\nprint(\"os.environ is used\")\nX",
    "echo $PUBLIC_KEY",
    "awk 'BEGIN{print ENVIRON[\"HOME\"]}'",
    "python3 -c \"import os; print('X' not in os.environ)\"",
    "python3 -c \"import os; print('HOME' in os.environ)\"",
    "python3 -c \"import os; print(os.environ.get('HOME'))\"",
    "python3 -c \"import os; print(os.getenv('EDITOR'))\"",
    "cat <<< $HOME",
    "bash <<'X'\nls\nX",
    "echo ls | sh",
    "eval echo hi",
    "",
]
PASSED += PASSED_2429 + PASSED_3604


@pytest.mark.parametrize("command", REFUSED)
def test_a_dump_or_a_secret_print_is_refused(command: str) -> None:
    code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": command}})
    assert code == 2, command
    assert "compgen -e" in line and "sha256sum" in line and "wc -c" in line


@pytest.mark.parametrize("command", PASSED)
def test_an_ordinary_use_passes(command: str) -> None:
    code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": command}})
    assert (code, line) == (0, ""), command


def run(payload: object) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_hook_exits_2_with_the_reason_on_stderr() -> None:
    done = run({"tool_name": "Bash", "tool_input": {"command": "printenv"}})
    assert done.returncode == 2 and "secret_env_guard" in done.stderr and done.stdout == ""


def test_bad_input_is_allowed() -> None:
    for raw in ("not json", "[]", "{}", '{"tool_input": 5}'):
        done = subprocess.run(
            [sys.executable, str(SCRIPT)], input=raw, capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, raw


def test_another_tool_is_left_alone() -> None:
    assert guard.verdict({"tool_name": "Read", "tool_input": {"command": "env"}}) == (0, "")


def test_both_guards_are_registered_for_every_session() -> None:
    manifest = json.loads((HOOKS / "hooks-claude.json").read_text())
    commands = [h["command"] for e in manifest["hooks"]["PreToolUse"] for h in e["hooks"]]
    assert any('/hooks/dispatch.py" PreToolUse Bash' in c for c in commands)
    assert '"secret_env_guard.py"' in (HOOKS / "dispatch.py").read_text()


def test_the_repo_registers_the_guard_for_its_own_sessions() -> None:
    stage_root = os.environ.get("CAPABILITY_PACK_QUALIFICATION_STAGE_ROOT")
    if stage_root is not None:
        assert Path(stage_root).resolve() == PACKAGE.resolve()
        pytest.skip("the repo's own .claude/ is outside the package stage")
    settings = json.loads((HOOKS.parents[1] / ".claude" / "settings.json").read_text())
    own = [h["command"] for e in settings["hooks"]["PreToolUse"] for h in e["hooks"]]
    # `.claude/hooks/<the hooks package>/` is installed by apm from the pinned package tag and checked by
    # agent-sync-frozen, so a PR changing source before a release tag only asserts the deployed file the settings
    # name exists, whichever package name that tag ships the hooks under: the guard itself, or, from the first tag
    # with #4288, the dispatcher beside it that runs it.
    folders = {
        found[1]
        for c in own
        if (
            found := re.search(
                r"\$\{CLAUDE_PROJECT_DIR\}/(\.claude/hooks/(?!cloud-run-hooks/)[\w.-]+/hooks)/"
                r"(?:secret_env_guard|dispatch)\.py",
                c,
            )
        )
    }
    (folder,) = folders
    assert (HOOKS.parents[1] / folder / "secret_env_guard.py").is_file()


def test_script_file_with_env_dump_is_refused(tmp_path: Path) -> None:
    py_dump = tmp_path / "dbg.py"
    py_dump.write_text('import subprocess\nsubprocess.run(["bash", "-c", "env | grep -i LOCK"])\n')
    code, line = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"python3 {py_dump}"}}
    )
    assert code == 2 and "secret_env_guard" in line

    # relative path resolved via payload cwd
    code, _ = guard.verdict(
        {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {"command": "python3 dbg.py"}}
    )
    assert code == 2

    # relative path resolved after `cd <dir> &&`
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"cd {tmp_path} && python3 dbg.py"}}
    )
    assert code == 2

    # direct os.environ dump in a script file
    py_env = tmp_path / "dump_env.py"
    py_env.write_text("import os\nprint(os.environ)\n")
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"python3 -u {py_env}"}}
    )
    assert code == 2

    # Node script file with embedded shell dump
    js_dump = tmp_path / "dbg.js"
    js_dump.write_text(
        "const { spawnSync } = require('child_process');\n"
        "spawnSync('bash', ['-c', 'env | grep -i LOCK']);\n"
    )
    code, _ = guard.verdict({"tool_name": "Bash", "tool_input": {"command": f"node {js_dump}"}})
    assert code == 2

    # Node `-r` preloaded module does not mask the script path
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"node -r dotenv/config {js_dump}"}}
    )
    assert code == 2

    # Valued interpreter flags (`-W ignore`) do not mask the script path (F4)
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"python3 -W ignore {py_dump}"}}
    )
    assert code == 2

    # `-- <script>` still reads and checks the script path (F6)
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"python3 -- {py_dump}"}}
    )
    assert code == 2


def test_asyncio_create_subprocess_exec_and_not_in_environ_and_deep_concat() -> None:
    # asyncio.create_subprocess_exec argv list is checked (F5)
    code, _ = guard.verdict(
        {
            "tool_name": "Bash",
            "tool_input": {
                "command": (
                    "python3 -c 'import asyncio; asyncio.run("
                    'asyncio.create_subprocess_exec("bash", "-c", "env | grep KEY"))\''
                )
            },
        }
    )
    assert code == 2

    # `NAME not in os.environ` with a print statement stays allowed (F7)
    code, _ = guard.verdict(
        {
            "tool_name": "Bash",
            "tool_input": {
                "command": "python3 -c 'import os\nif KEY not in os.environ:\n    print(\"missing\")'"
            },
        }
    )
    assert code == 0

    # Deep string concatenation does not raise RecursionError and still catches a later dump
    chain = " + ".join(["'a'"] * 1200)
    code, _ = guard.verdict(
        {
            "tool_name": "Bash",
            "tool_input": {
                "command": (
                    f"python3 -c 'import subprocess\ns = {chain}\n"
                    'subprocess.run(["bash", "-c", "env | grep KEY"])\''
                )
            },
        }
    )
    assert code == 2


def test_fallback_regex_stays_fast_on_large_one_line_files(tmp_path: Path) -> None:
    import time

    # 62 KiB one-line Node file (base64/comment) stays fast and still catches a trailing dump (F1)
    pad = "A" * 62000
    benign_js = tmp_path / "data.js"
    benign_js.write_text(f"const blob = '{pad}';\n")
    t0 = time.monotonic()
    code, _ = guard.verdict({"tool_name": "Bash", "tool_input": {"command": f"node {benign_js}"}})
    elapsed_benign = time.monotonic() - t0
    assert code == 0
    assert elapsed_benign < 1.0

    dump_js = tmp_path / "padded_dump.js"
    dump_js.write_text(
        f"// {pad}\nconst {{ spawnSync }} = require('child_process');\n"
        "spawnSync('bash', ['-c', 'env | grep KEY']);\n"
    )
    t0 = time.monotonic()
    code, _ = guard.verdict({"tool_name": "Bash", "tool_input": {"command": f"node {dump_js}"}})
    elapsed_dump = time.monotonic() - t0
    assert code == 2
    assert elapsed_dump < 1.0

    # Repeated unclosed run('x', ... and spawn('x', [ calls pin the {0,500} quantifier bounds (#3642 F10)
    unclosed_runs = tmp_path / "unclosed_runs.js"
    unclosed_runs.write_text("run('x', " * 4000 + "\n")
    t0 = time.monotonic()
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"node {unclosed_runs}"}}
    )
    assert code == 0
    assert time.monotonic() - t0 < 1.0

    unclosed_spawns = tmp_path / "unclosed_spawns.js"
    unclosed_spawns.write_text("spawn('env', [" * 4000 + "\n")
    t0 = time.monotonic()
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"node {unclosed_spawns}"}}
    )
    assert code == 2
    assert time.monotonic() - t0 < 1.0


def test_fallback_catches_more_than_four_shell_options_before_c() -> None:
    """_FALLBACK_SHELL_LIST and _FALLBACK_SPAWN_SHELL handle 6+ options before -c (#3642 F8)."""
    js_spawn = (
        "spawnSync('bash', ['--noprofile', '--norc', '-e', '-u', '-o', '-x', "
        "'-c', 'env | grep KEY'])"
    )
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f'node -e "{js_spawn}"'}}
    )
    assert code == 2

    ruby_list = "cmd = ['bash', '--noprofile', '--norc', '-e', '-u', '-o', '-x', '-c', 'printenv SECRET_KEY']"
    code, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f'ruby -e "{ruby_list}"'}}
    )
    assert code == 2


@pytest.mark.parametrize("exc_cls", [MemoryError, RecursionError])
def test_ast_parse_memory_or_recursion_error_falls_back_and_does_not_skip_segments(
    monkeypatch: pytest.MonkeyPatch, exc_cls: type[BaseException]
) -> None:
    """MemoryError/RecursionError from ast.parse falls back to regex extraction without aborting
    verdict() or skipping subsequent shell segments (#3642 F9)."""
    import ast

    def boom(_src: str) -> ast.AST:
        raise exc_cls("parser stack overflow")

    monkeypatch.setattr(ast, "parse", boom)
    # Fallback still catches an embedded dump in the Python snippet
    code, _ = guard.verdict(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "python3 -c \"subprocess.run(['bash', '-c', 'env'])\""},
        }
    )
    assert code == 2
    # And a benign Python snippet followed by a secret dump segment still refuses the later segment
    code, _ = guard.verdict(
        {
            "tool_name": "Bash",
            "tool_input": {"command": "python3 -c 'x = 1' && printenv GITHUB_TOKEN"},
        }
    )
    assert code == 2


def test_fifo_non_regular_file_fails_open_promptly(tmp_path: Path) -> None:
    import os
    import time

    # A FIFO has no writer and would hang open() without the S_ISREG check (F2)
    fifo = tmp_path / "pipe.py"
    os.mkfifo(fifo)
    t0 = time.monotonic()
    code, _ = guard.verdict({"tool_name": "Bash", "tool_input": {"command": f"python3 {fifo}"}})
    assert code == 0
    assert time.monotonic() - t0 < 1.0


def test_benign_missing_unreadable_and_large_script_files_pass(tmp_path: Path) -> None:
    benign = tmp_path / "ok.py"
    benign.write_text(
        'import os, subprocess\nsubprocess.run(["bash", "-c", "echo hi"])\nprint(os.environ.get("HOME"))\n'
    )
    assert guard.verdict({"tool_name": "Bash", "tool_input": {"command": f"python3 {benign}"}}) == (
        0,
        "",
    )

    # commented-out dump in a Python script file stays allowed
    commented = tmp_path / "commented.py"
    commented.write_text('# subprocess.run(["bash", "-c", "env | grep -i LOCK"])\nprint("ok")\n')
    assert guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"python3 {commented}"}}
    ) == (0, "")

    # missing file stays allowed
    missing = tmp_path / "missing.py"
    assert guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"python3 {missing}"}}
    ) == (0, "")

    # directory (non-regular) stays allowed
    assert guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"python3 {tmp_path}"}}
    ) == (0, "")

    # oversized (> MAX_SCRIPT_BYTES) file fails open
    big = tmp_path / "big.py"
    big.write_text(
        ("# " + "x" * 78 + "\n") * 900
        + 'import subprocess\nsubprocess.run(["bash", "-c", "env | grep -i LOCK"])\n'
    )
    assert big.stat().st_size > guard.MAX_SCRIPT_BYTES
    assert guard.verdict({"tool_name": "Bash", "tool_input": {"command": f"python3 {big}"}}) == (
        0,
        "",
    )

    # unreadable file fails open
    unreadable = tmp_path / "no_read.py"
    unreadable.write_text('import subprocess\nsubprocess.run(["bash", "-c", "env"])\n')
    unreadable.chmod(0o000)
    try:
        # root reads a mode-000 file anyway, so the case exists only for another user
        if os.geteuid() != 0:
            assert guard.verdict(
                {"tool_name": "Bash", "tool_input": {"command": f"python3 {unreadable}"}}
            ) == (0, "")
    finally:
        unreadable.chmod(0o644)

    # `python3 -m mod <file>` does not treat module arguments as executed script files
    py_dump = tmp_path / "arg.py"
    py_dump.write_text('import subprocess\nsubprocess.run(["bash", "-c", "env | grep -i LOCK"])\n')
    assert guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": f"python3 -m py_compile {py_dump}"}}
    ) == (0, "")


def test_a_command_it_cannot_parse_is_allowed() -> None:
    done = run({"tool_name": "Bash", "tool_input": {"command": "echo 'unterminated"}})
    assert done.returncode == 0


def test_the_hook_parses_on_the_oldest_python3_a_consumer_has() -> None:
    import ast

    ast.parse(SCRIPT.read_text(), feature_version=(3, 9))
    ast.parse((HOOKS / "secret_output_redact.py").read_text(), feature_version=(3, 9))


# ---- #5780 non-AST secret_env_guard hardening & PostToolUse redaction ----

_NODE_DUMP_SNIPPETS = [
    ("node_entries", "console.log(Object.entries(process.env));\n"),
    ("node_stringify", "console.log(JSON.stringify(process.env));\n"),
    ("node_spread", "const e = {...process.env}; console.log(e);\n"),
]


@pytest.mark.parametrize("name,snippet", _NODE_DUMP_SNIPPETS)
@pytest.mark.parametrize(
    "prefix",
    [
        "",
        "VAR= timeout 20 ",
        "/usr/bin/timeout 20 ",
        "nice -n 5 ",
        "stdbuf -o0 ",
    ],
)
def test_5780_node_env_value_dumps_refused_across_inline_heredoc_and_script(
    tmp_path: Path, name: str, snippet: str, prefix: str
) -> None:
    inline_cmd = f'{prefix}node -e "{snippet.strip()}"'
    code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": inline_cmd}})
    assert code == 2 and "secret_env_guard" in line, (name, inline_cmd)

    heredoc_cmd = f"{prefix}node - <<'EOF'\n{snippet}EOF"
    code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": heredoc_cmd}})
    assert code == 2 and "secret_env_guard" in line, (name, heredoc_cmd)

    script = tmp_path / f"{name}.js"
    script.write_text(snippet)
    script_cmd = f"{prefix}node {script}"
    code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": script_cmd}})
    assert code == 2 and "secret_env_guard" in line, (name, script_cmd)


def test_5780_f10_bash_plus_equals_does_not_hang() -> None:
    """F10: bash `+=` assignments must terminate quickly and still refuse following dumps."""
    for cmd in (
        "args+=(--flag); env",
        "PATH+=:/opt/bin python3 -c 'import os; print(dict(os.environ))'",
    ):
        done = subprocess.run(
            [sys.executable, str(HOOKS / "secret_env_guard.py")],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        assert done.returncode == 2 and "secret_env_guard" in done.stderr, cmd


@pytest.mark.parametrize(
    "command",
    [
        # KEYSTORE secret-name keyword
        "printenv KEYSTORE",
        "printenv ANDROID_KEYSTORE_B64",
        'echo "$RELEASE_KEYSTORE"',
        "declare -p KEYSTORE_DATA",
        "python3 -c \"import os; print(os.environ['ANDROID_KEYSTORE_B64'])\"",
        "python3 -c \"import os; print(os.environ.get('KEYSTORE_PASS'))\"",
        "node -e 'console.log(process.env.ANDROID_KEYSTORE_B64)'",
        # Node env: process.env outside spawn/exec, destructuring, ESM import, bracket/dynamic access
        "node -p 'Object.entries(process.env)'",
        "VAR= timeout 20 node --print 'process.env'",
        "node -pe 'process.env'",
        "node --print='process.env'",
        "node --eval='console.log(process.env)'",
        "node -e 'console.log({env: process.env})'",
        "node -e 'console.log(JSON.stringify({env: process.env}))'",
        "node -e 'console.log({env: {...process.env}})'",
        "node -e 'const e = process.env; console.log({env: e})'",
        "node -e 'const {env} = process; console.log(env)'",
        "node --input-type=module -e 'import {env} from \"node:process\"; console.log(env)'",
        "node -e 'console.log(process[\"env\"])'",
        "node -e 'const k = \"HOME\"; console.log(process.env[k])'",
        'node -e \'require("child_process").exec("true", () => console.log({env: process.env}))\'',
        "node -e 'console.log(/x/.exec(JSON.stringify({env: process.env})))'",
        # Perl, Ruby, PHP env-dump hardening
        "perl -e 'for (sort keys %ENV) { print \"$_=$ENV{$_}\\n\" }'",
        "perl -e'print %ENV'",
        "perl -le 'print \"$_ $ENV{$_}\" for keys %ENV'",
        "ruby -e 'ENV.keys.each { |k| puts ENV[k] }'",
        "ruby -e 'ENV.keys.each { |k| puts ENV.fetch(k) }'",
        "ruby -e 'puts ENV.values'",
        "php -r 'foreach (array_keys($_SERVER) as $k) echo getenv($k);'",
        # Wrappers, interpreter flags, inline write-then-run, pipes, uv run, line continuation
        "nice env FOO=1",
        "X+=1 timeout 5 env",
        "X+=1 nice -n 5 env",
        "nice -n 5 timeout 5 env",
        "uv run timeout 5 env",
        "python3 -I -c 'import os; print(dict(os.environ))'",
        "python3 -c'import os; print(dict(os.environ))'",
        "cat > new.py <<'EOF'\nimport os\nprint(dict(os.environ))\nEOF\npython3 new.py",
        "printf 'import os\\nprint(dict(os.environ))\\n' > new.py && python3 new.py",
        "echo 'import os; print(dict(os.environ))' | python3 -",
        "uv run python3 -c 'import os; print(dict(os.environ))'",
        "uv run - <<'EOF'\nimport os\nprint(dict(os.environ))\nEOF",
        "printenv \\\nRELEASE_TOKEN",
    ],
)
def test_5780_non_ast_hardening_refused(command: str) -> None:
    code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": command}})
    assert code == 2 and "secret_env_guard" in line, command


def test_5780_script_flag_and_stdin_routes_refused(tmp_path: Path) -> None:
    """Interpreter flags (-I/-E), stdin redirects, pipes, uv run, perl -I, and bash scripts."""
    (tmp_path / "dump.py").write_text("import os\nprint(dict(os.environ))\n")
    (tmp_path / "d.js").write_text("console.log(Object.entries(process.env))\n")
    (tmp_path / "dump.sh").write_text("env\n")
    (tmp_path / "dump.pl").write_text("print %ENV;\n")
    commands = [
        "python3 -I dump.py",
        "python3 -E dump.py",
        "python3 < dump.py",
        "cat dump.py | python3 -",
        "node < d.js",
        "bash dump.sh",
        "uv run dump.py",
        "uv run --script dump.py",
        "uv run --with rich dump.py",
        "perl -I /tmp dump.pl",
    ]
    for command in commands:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


@pytest.mark.parametrize(
    "command",
    [
        # Node name-only / length / presence / spawnSync env / regex exec
        "node -e 'console.log(Object.keys(process.env))'",
        "node -e 'console.log(Object.keys(process.env).sort())'",
        "node -e 'for (const k in process.env) console.log(k)'",
        "node -e 'for (const k in process.env) console.log(k, process.env[k].length)'",
        "VAR= timeout 20 node -e \"console.log((process.env.ANDROID_KEYSTORE_B64 || '').length)\"",
        "node -e \"console.log('ANDROID_KEYSTORE_B64' in process.env)\"",
        "node -p '!!process.env.RELEASE_KEYSTORE_B64'",
        "node -e \"const cp = require('child_process'); console.log(cp.spawnSync('echo', ['hi'], {env: process.env}).status)\"",
        "node -e \"const cp = require('child_process'); const e = {...process.env, A: '1'}; console.log(cp.spawnSync('echo', ['hi'], {env: e}).status)\"",
        "node -e 'const r = /env/.exec(\"env\"); console.log(r)'",
        # Perl / Ruby names-only without value lookup
        "perl -e 'for (sort keys %ENV) { print \"$_\\n\" }'",
        "ruby -e 'ENV.keys.each { |k| puts k }'",
        # Shell KEYSTORE safe forms & non-secret PUBLIC_KEYSTORE
        "printenv ANDROID_KEYSTORE_B64 | wc -c",
        "printenv ANDROID_KEYSTORE_B64 | sha256sum | cut -c1-8",
        'echo "$PUBLIC_KEYSTORE"',
        # Normal non-env command under VAR= timeout wrapper and bare timeout
        "VAR= timeout 20 python3 - <<'EOF'\nprint('hello world')\nEOF",
        "timeout",
    ],
)
def test_5780_non_ast_safe_forms_allowed(command: str) -> None:
    code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": command}})
    assert (code, line) == (0, ""), (command, line)


def test_5780_dispatch_e2e_refuses_heredoc_dump_and_allows_safe() -> None:
    """Exercise the real hooks dispatcher (dispatch.py PreToolUse Bash) end-to-end."""
    dispatch = HOOKS / "dispatch.py"
    dump_cmd = "VAR= timeout 20 node - <<'EOF'\nconsole.log(Object.entries(process.env));\nEOF"
    done = subprocess.run(
        [sys.executable, str(dispatch), "PreToolUse", "Bash"],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": dump_cmd}}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 2 and "secret_env_guard" in done.stderr

    safe_cmd = "VAR= timeout 20 node -e 'console.log(Object.keys(process.env))'"
    done_ok = subprocess.run(
        [sys.executable, str(dispatch), "PreToolUse", "Bash"],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": safe_cmd}}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done_ok.returncode == 0


# ---- PostToolUse Bash output redaction (secret_output_redact.py) ----

redact_spec = importlib.util.spec_from_file_location(
    "secret_output_redact", HOOKS / "secret_output_redact.py"
)
redact = importlib.util.module_from_spec(redact_spec)
redact_spec.loader.exec_module(redact)


def _fake_pem() -> str:
    body = (
        "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW\n"
        "QyNTUxOQAAACB1234567890abcdefghijklmnopqrstuvwxyzABCDEF1234567890abcd"
    )
    return f"-----BEGIN OPENSSH PRIVATE KEY-----\n{body}\n-----END OPENSSH PRIVATE KEY-----"


def _fake_b64_single(length: int = 140) -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    return "".join(alphabet[(i * 7 + 3) % len(alphabet)] for i in range(length)) + "=="


def _fake_b64_wrapped(lines: int = 4) -> str:
    raw = _fake_b64_single(lines * 64)
    return "\n".join(raw[i : i + 64] for i in range(0, len(raw), 64))


def test_post_tool_use_redacts_private_key_blocks_in_dict_response() -> None:
    payload = {
        "tool_name": "Bash",
        "tool_response": {
            "stdout": f"header\n{_fake_pem()}\nfooter\n",
            "stderr": "",
            "interrupted": False,
        },
    }
    res = redact.process(payload)
    assert res is not None
    hso = res["hookSpecificOutput"]
    assert hso["hookEventName"] == "PostToolUse"
    out = hso["updatedToolOutput"]
    assert out["interrupted"] is False
    assert out["stderr"] == ""
    assert redact.REDACTED_PRIVATE_KEY in out["stdout"]
    assert "BEGIN OPENSSH PRIVATE KEY" not in out["stdout"]
    assert "header" in out["stdout"] and "footer" in out["stdout"]


def test_post_tool_use_redacts_truncated_private_key() -> None:
    trunc = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA0Z3VS5JJcds3xfn/ygWyF8PbnGy0AHB7"
    out, changed = redact.redact_text(trunc)
    assert changed is True
    assert out == redact.REDACTED_PRIVATE_KEY


def test_post_tool_use_redacts_single_line_and_wrapped_base64() -> None:
    single = _fake_b64_single(140)
    res_single = redact.process(
        {
            "tool_name": "Bash",
            "tool_response": f"KEYSTORE={single}\n",
        }
    )
    assert res_single is not None
    updated = res_single["hookSpecificOutput"]["updatedToolOutput"]
    assert isinstance(updated, str)
    assert updated == f"KEYSTORE={redact.REDACTED_BASE64}\n"

    wrapped = _fake_b64_wrapped(4)
    res_wrapped = redact.process(
        {
            "tool_name": "Bash",
            "tool_response": [{"type": "text", "text": f"blob:\n{wrapped}\ndone"}],
        }
    )
    assert res_wrapped is not None
    updated_list = res_wrapped["hookSpecificOutput"]["updatedToolOutput"]
    assert isinstance(updated_list, list)
    assert redact.REDACTED_BASE64 in updated_list[0]["text"]
    assert wrapped[:40] not in updated_list[0]["text"]


@pytest.mark.parametrize(
    "text",
    [
        "pytest: 378 passed in 2.1s\n",
        "sha512=" + "a1b2c3d4e5f60718" * 8 + "\n",
        "=" * 140 + "\n",
        "/usr/local/lib/python3.12/site-packages/some_package/sub_module/another_module/very_long_directory_name/file_name_here/more_segments/item\n",
        "token=" + _fake_b64_single(40) + "\n",
    ],
)
def test_post_tool_use_leaves_benign_output_untouched(text: str) -> None:
    assert redact.process({"tool_name": "Bash", "tool_response": {"stdout": text}}) is None


def test_post_tool_use_ignores_non_bash_and_malformed_input() -> None:
    assert redact.process({"tool_name": "Read", "tool_response": _fake_pem()}) is None
    assert redact.process({"tool_name": "Bash"}) is None
    done = subprocess.run(
        [sys.executable, str(HOOKS / "secret_output_redact.py")],
        input="not json",
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0 and done.stdout == ""


def test_post_tool_use_dispatch_e2e_redacts_via_updated_tool_output() -> None:
    """Exercise dispatch.py PostToolUse Bash end-to-end."""
    dispatch = HOOKS / "dispatch.py"
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": "cat secret.pem"},
        "tool_response": {
            "stdout": f"ok\n{_fake_pem()}\n",
            "stderr": _fake_b64_single(150),
        },
    }
    done = subprocess.run(
        [sys.executable, str(dispatch), "PostToolUse", "Bash"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    parsed = json.loads(done.stdout)
    hso = parsed["hookSpecificOutput"]
    assert hso["hookEventName"] == "PostToolUse"
    assert redact.REDACTED_PRIVATE_KEY in hso["updatedToolOutput"]["stdout"]
    assert hso["updatedToolOutput"]["stderr"] == redact.REDACTED_BASE64


def test_5780_redaction_jks_base64_pem_and_benign_paths() -> None:
    """/-prefixed JKS base64 (/u3+7Q), CRLF/YAML/NAME=/JSON-escaped wrapped base64,
    complete PEM with headers, benign paths/hex/letters-only/low-diversity, and linear-time BEGIN spam."""
    import base64
    import random
    import textwrap
    import time

    rnd = random.Random(5785)
    jks = base64.b64encode(bytes.fromhex("feedfeed00000002") + rnd.randbytes(300)).decode()
    assert jks.startswith("/u3+7Q")
    p12 = base64.b64encode(bytes.fromhex("3082") + rnd.randbytes(300)).decode()
    wrapped_jks = "\n".join(textwrap.wrap(jks, 76))
    wrapped_p12 = "\n".join(textwrap.wrap(p12, 76))

    for sample in (
        jks,
        f"ANDROID_KEYSTORE_B64={jks}",
        wrapped_jks,
        wrapped_p12.replace("\n", "\r\n"),
        "data: |\n" + textwrap.indent(wrapped_p12, "  "),
        "K=" + wrapped_p12,
        '{"k":"' + wrapped_p12.replace("\n", "\\n") + '"}',
    ):
        out, changed = redact.redact_text(sample)
        assert changed is True, sample[:60]
        assert redact.REDACTED_BASE64 in out
        assert jks[:30] not in out and p12[:30] not in out

    pem_enc = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "Proc-Type: 4,ENCRYPTED\n"
        "\n"
        "MIIEowIBAAKCAQEA0Z3VS5JJcds3xfn/ygWyF8PbnGy0AHB7Mhgw4E2+5V7n9Q2A\n"
        "-----END RSA PRIVATE KEY-----"
    )
    out_pem, changed_pem = redact.redact_text(pem_enc)
    assert changed_pem is True and out_pem == redact.REDACTED_PRIVATE_KEY

    for benign in (
        "sha512=" + "A1b2C3d4E5f60718" * 8 + "\n",
        "AbCdEfGhIjKlMnOpQrStUvWxYz" * 5 + "\n",
        "Sources/FeatureKit2/Views/MainWindow/Settings/AdvancedOptions/KeyboardShortcuts/ShortcutRecorderViewControllerTests/testThatItWorks\n",
        "test_HTTPServer2_returns_404_when_the_requested_resource_does_not_exist_and_the_client_sends_no_accept_header_v2\n",
        "/opt/dev/Library/Developer/Xcode/DerivedData/MyApp-abcdefghijklmnopqrst/Build/Products/Debug-iphonesimulator/MyApp/Contents/MacOS/MyApp\n",
        "/srv/build-42/my-service/src/main/java/com/example/my_service/internal/v2/handlers/http/AbstractRequestHandlerFactory2Impl\n",
        "/srv/ci/work-1/app-web/node_modules/react-dom-17/cjs/vendor-3rd/x86_64/Release-v2/packages-1/react-reconciler/src/ReactFiberHooks\n",
        "/opt/dev/Projects/App/Sources/FeatureKit/Views/MainWindow/Settings/AdvancedOptions/KeyboardShortcuts/ShortcutRecorder2View\n",
        "/repos/Example-Org/My-Repo-1/git/trees/5f6737d94c76c63f8e42a3c99b5c6262b6ed77b5/Sources-2/Feature_Kit/Views-v3/Main_Window2\n",
        "A1b2" * 30 + "\n",
    ):
        out_b, changed_b = redact.redact_text(benign)
        assert changed_b is False and out_b == benign, benign[:60]

    t0 = time.monotonic()
    redact.redact_text("-----BEGIN PRIVATE KEY-----\n" * 4000)
    assert time.monotonic() - t0 < 1.0


def test_5780_pass1_f1_f2_f3_f6_shell_and_script_regressions(tmp_path: Path) -> None:
    """F1 (unparseable bash script), F2 (comment / escaped backslash line continuation),
    F3 (inline write shadowing disk script), and F6 (cat file - | python3)."""
    (tmp_path / "dump.py").write_text("import os\nprint(dict(os.environ))\n")
    (tmp_path / "odd.sh").write_text("#!/bin/bash\nmsg=$'it\\'s done'\necho \"$msg\"\n")
    (tmp_path / "pre.py").write_text("import os\n")
    (tmp_path / "sub").mkdir()

    refused = [
        # F1: unparseable bash script must not disable checking later segments
        "bash odd.sh; python3 dump.py",
        "bash odd.sh && env",
        # F2: comment or escaped backslash at line end must not swallow next line
        "# run \\\npython3 dump.py",
        "echo a\\\\\npython3 dump.py",
        "echo \\\\\nenv",
        # F2 + F10 (m07): real line continuation still joins arguments
        'echo \\\n"$GITHUB_TOKEN"',
        # F3: append, write-after-run, and same-named file in subdir never shadow disk script
        "echo '# end' >> dump.py && python3 dump.py",
        "cat >> dump.py <<'EOF'\n# end\nEOF\npython3 dump.py",
        "python3 dump.py; echo 'x = 1' > dump.py",
        "echo 'x = 1' > sub/dump.py; python3 dump.py",
        # F6: cat file - | python3 still inspects piped stdin
        "echo 'print(os.environ[\"GH_TOKEN\"])' | cat pre.py - | python3",
        # F10 (m03): EXTRA_WRAPPER_VALUED non-digit option values
        "taskset -c 0,1 env",
        "stdbuf -o L env",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    # Safe sibling: unparseable bash script alone with no dump stays allowed
    code, line = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": "bash -x odd.sh"}, "cwd": str(tmp_path)}
    )
    assert (code, line) == (0, "")


def test_5780_pass1_f4_f5_node_and_php_cases() -> None:
    """F4 (ordinary Node scripts allowed), F5 (narrow dumps refused), and F10 (m15)."""
    mdx_runner = (
        Path(__file__).resolve().parents[2]
        / "experimental/skills/communicating-in-mdx/runner/bin/mdx-runner.mjs"
    )
    allowed = [
        f"node {mdx_runner} --dir x/.work --open",
        "node -e 'const { PORT = 3000 } = process.env; console.log(\"listening on \" + PORT)'",
        "node -e 'const env = process.env; console.log(\"listening on \" + env.PORT)'",
        'node -e \'const env = {...process.env}; env.CI = "1"; require("child_process").spawnSync("ls", {env}); console.log("done")\'',
        'node -e \'const env = {...process.env, CI: "1"}; require("child_process").spawnSync("ls", [], {env}); console.log("done")\'',
        'node -e \'run("ls", {env: {...process.env, CI: "1"}}); console.log("done")\'',
        'node -e \'for (const n of ["CI"]) if (!process.env[n]) console.log("missing " + n)\'',
        'node -e \'for (const n of ["CI"]) if (process.env[n]) console.log("has " + n)\'',
    ]
    for command in allowed:
        code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": command}})
        assert (code, line) == (0, ""), (command, line)

    refused = [
        # F5: process alias, arbitrary .exec callee, php -E
        "node -e 'const p = process; for (const k in process.env) console.log(k, p.env[k])'",
        "node -e 'const p = process; Object.keys(process.env).forEach(k => console.log(k, p.env[k]))'",
        "node -e 'console.log(db.exec({env: process.env}))'",
        "echo x | php -E 'print_r($_ENV);'",
        # F10 (m15): regex .exec at depth 1
        "node -e 'console.log(/x/.exec({env: process.env}))'",
        # Destructuring secrets or rest-spread still refused
        "node -e 'const { GITHUB_TOKEN } = process.env; console.log(GITHUB_TOKEN)'",
        "node -e 'const { PORT, ...rest } = process.env; console.log(rest)'",
        "node -e 'const env = process.env; console.log(env.GITHUB_TOKEN)'",
    ]
    for command in refused:
        code, line = guard.verdict({"tool_name": "Bash", "tool_input": {"command": command}})
        assert code == 2 and "secret_env_guard" in line, command


def test_5780_pass1_f7_f8_f9_f10_redaction_fixes() -> None:
    """F7 (linear-time spaces), F8 (40..98 col wrapped base64), F9 (isImage skipped),
    and F10 (m30 / m32 path-vs-base64 mutants)."""
    import base64
    import random
    import textwrap
    import time

    # F7: long space runs do not trigger quadratic backtracking
    t0 = time.monotonic()
    out_sp, changed_sp = redact.redact_text(" " * 30000)
    assert changed_sp is False and len(out_sp) == 30000
    assert time.monotonic() - t0 < 0.5

    # F8: wrapped base64 at 40..98 columns is redacted
    rnd = random.Random(5803)
    raw = base64.b64encode(rnd.randbytes(400)).decode()
    for width in (40, 50, 59, 77, 80, 90, 98):
        wrapped = "\n".join(textwrap.wrap(raw, width))
        out, changed = redact.redact_text(wrapped)
        assert changed is True and redact.REDACTED_BASE64 in out, f"width={width}"

    # F9: Bash responses marked isImage: true are left untouched
    img_payload = {
        "tool_name": "Bash",
        "tool_response": {
            "stdout": "data:image/png;base64," + raw,
            "stderr": "",
            "interrupted": False,
            "isImage": True,
        },
    }
    assert redact.process(img_payload) is None

    # F10 (m30): base64 with >=4 path-like `/`-segments AND `+` is still redacted
    m30_blob = (
        "AbCd12/EfGh34/IjKl56/MnOp78/QrSt90/UvWx12/YzAb34/"
        "CdEf56/GhIj78/KlMn90/OpQr12/StUv34/WxYz56/AbCd78/Ef+Gh90=="
    )
    out_m30, changed_m30 = redact.redact_text(m30_blob)
    assert changed_m30 is True and out_m30 == redact.REDACTED_BASE64

    # F10 (m32): `/`-prefixed base64 WITHOUT `+` and with non-path random chunks is still redacted
    m32_blob = (
        "/u377QAAAAIAAAAB"
        "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8s9T0u1V2w3X4y5Z6a7B8c9D0e1F2/"
        "z9Y8x7W6v5U4t3S2r1Q0p9O8n7M6l5K4j3I2h1G0=="
    )
    assert "+" not in m32_blob and m32_blob.startswith("/")
    out_m32, changed_m32 = redact.redact_text(m32_blob)
    assert changed_m32 is True and out_m32 == redact.REDACTED_BASE64


def test_5780_pass2_node_env_and_spawn_regressions(tmp_path: Path) -> None:
    """P1 (entries/values alias), P2 ({env: process.env} helper/keyword/receiver), P6 (destructuring
    with comments/quotes), P7 (delete/write on env alias), P8 (n19/n24/n25/n26), and P9 (O(n) scan)."""
    import time

    (tmp_path / "list.js").write_text(
        "const e = Object.entries(process.env);\ne.forEach(([k, v]) => console.log(`${k}=${v}`));\n"
    )
    filler = (
        "const a = 1;\n"
        + "".join(
            f"if (isReady(item{i})) {{ result.push(convert(item{i}, parse(value{i}))); }}\n"
            for i in range(860)
        )
    )[:62000]
    (tmp_path / "big_safe.js").write_text(filler + "\nconsole.log('done');\n")
    (tmp_path / "big_dump.js").write_text(filler + "\nconsole.log(process.env);\n")

    refused = [
        # P1: Object.entries/values/fromEntries aliases must not allow array methods as named keys
        "node -e 'const e = Object.entries(process.env); e.forEach(([k, v]) => console.log(k, v))'",
        "node -e 'const e = Object.entries(process.env); console.log(e.map(x => x.join()))'",
        "node -e 'const v = Object.values(process.env); console.log(v.join())'",
        "node -e 'const e = Object.entries(process.env); console.log(e.filter(Boolean))'",
        "node -e 'const e = Object.entries(process.env); console.log(e.sort())'",
        "X= timeout 20 node list.js",
        # P2: {env: process.env} must not be trusted in non-command-first, keyword, constructor,
        # print-enclosed, dotted, or arbitrary ().exec calls
        "node -e 'const show = (o) => console.log(o); show({ env: process.env })'",
        "node -e 'const s = fmt({ env: process.env }); console.log(s)'",
        "node -e 'const f = () => { return ({ env: process.env }); }; console.log(f())'",
        "node -e 'const f = () => { return (\"x\", { env: process.env }); }; console.log(f())'",
        "node -e 'run({ a: 1 }, { env: process.env }); console.log(1)'",
        "node -e 'const show = (o) => console.log(o); const env = process.env; show({ env })'",
        "node -e 'console.log(getDb().exec({ env: process.env }))'",
        "node -e 'const proc = { exec: (o) => o }; console.log(proc.exec({ env: process.env }))'",
        "node -e 'class Box { constructor(o) { this.o = o; } } const b = new Box({ env: process.env }); console.log(b)'",
        "node -e 'class Box { constructor(a, o) { this.o = o; } } const b = new Box(\"x\", { env: process.env }); console.log(b)'",
        # Kills n24 (inside print call, including paren inside string), n25 (print name), n26 (dotted)
        'node -e \'console.log("a) ", id("ls", { env: process.env }))\'',
        "node -e 'console.log(run(\"ls\", { env: process.env }))'",
        "node -e 'print(\"ls\", { env: process.env })'",
        "node -e 'obj.run(\"ls\", { env: process.env }); console.log(1)'",
        # P6: destructuring with comments, quoted keys, or computed keys still caught
        "node <<'EOF'\nconst {\n  PORT, // the port\n  GH_TOKEN,\n} = process.env;\nconsole.log(GH_TOKEN);\nEOF",
        "node <<'EOF'\nconst { PORT, /* token */ GH_TOKEN } = process.env;\nconsole.log(GH_TOKEN);\nEOF",
        "node <<'EOF'\nconst {\n  // token\n  GH_TOKEN,\n  PORT,\n} = process.env;\nconsole.log(PORT, GH_TOKEN);\nEOF",
        "node -e \"const { PORT, 'GH_TOKEN': t } = process.env; console.log(PORT, t)\"",
        "node -e \"const k = 'GH_TOKEN'; const { PORT, [k]: t } = process.env; console.log(PORT, t)\"",
        # P7 negative siblings: RHS secret read and == comparison still caught
        "node -e 'const env = {...process.env}; env.X = env.GH_TOKEN; console.log(env.X)'",
        'node -e \'const env = {...process.env}; if (env.GH_TOKEN == "a") console.log("y")\'',
        # P8 (n19): process alias bracket index p["env"]
        "node -e 'const p = process; console.log(p[\"env\"])'",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        # P1 safe sibling: .length on entries alias
        "node -e 'const vars = Object.entries(process.env); console.log(vars.length)'",
        # P6 safe siblings: comments and default value containing // inside string
        "node <<'EOF'\nconst {\n  PORT, // the port\n  HOST,\n} = process.env;\nconsole.log(PORT, HOST);\nEOF",
        "node -e 'const { API_URL = \"https://example.com\" } = process.env; console.log(API_URL)'",
        # P7: deleting or overwriting a secret on an env copy before spawnSync is allowed
        'node -e \'const env = {...process.env}; delete env.GH_TOKEN; require("child_process").spawnSync("ls", {env}); console.log("done")\'',
        'node -e \'const env = {...process.env}; env.GH_TOKEN = ""; require("child_process").spawnSync("ls", {env}); console.log("done")\'',
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)

    # P9: 62 KB call-dense JS files stay linear-time (well under 1s)
    t0 = time.monotonic()
    c_safe, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": "node big_safe.js"}, "cwd": str(tmp_path)}
    )
    c_dump, _ = guard.verdict(
        {"tool_name": "Bash", "tool_input": {"command": "node big_dump.js"}, "cwd": str(tmp_path)}
    )
    assert c_safe == 0 and c_dump == 2
    assert time.monotonic() - t0 < 1.0


def test_5780_pass2_shell_cat_and_mutant_regressions(tmp_path: Path) -> None:
    """P3 (cat/head/tail unreadable paths), P5 (backtick/redirect comments), and P8 (m07 + n03..n17)."""
    (tmp_path / "dump.py").write_text("import os\nprint(dict(os.environ))\n")
    (tmp_path / "pre.py").write_text("import os\n")
    (tmp_path / "env_only.js").write_text("const e = process.env;\n")
    (tmp_path / "odd.sh").write_text("#!/bin/bash\nmsg=$'it\\'s done'\necho \"$msg\"\n")
    sec = 'print(os.environ["GH_TOKEN"])'

    refused = [
        # P3: /dev/stdin, /dev/fd/0, /proc/self/fd/0, variable, glob, printf-created file
        f"echo '{sec}' | cat pre.py /dev/stdin | python3",
        f"echo '{sec}' | cat pre.py /dev/fd/0 | python3",
        f"echo '{sec}' | cat pre.py /proc/self/fd/0 | python3",
        f"F=b.py; echo '{sec}' > b.py; cat pre.py $F | python3",
        f"echo '{sec}' > part2.py; cat pre.py part*.py | python3",
        f"printf '%s' '{sec}' > n.py; cat pre.py n.py | python3",
        # Kills n14 (cat - fed through non-printer sed) and n15 (multi-part cat joined together)
        f"echo '{sec}' | sed s/a/a/ | cat pre.py - | python3",
        "echo 'console.log(e)' | cat env_only.js - | node",
        # P5: comment right after backtick
        "`# x \\\npython3 dump.py`",
        # P8 (m07): line continuation joining python3 and -c
        "python3 \\\n  -c 'import os; print(dict(os.environ))'",
        # Kills n04 (CRLF continuation)
        "python3 \\\r\n  -c 'import os; print(dict(os.environ))'",
        # Kills n03 (single-quote state: backslash inside single quotes does not escape ')
        "echo 'a\\' ; python3 \\\n  -c 'import os; print(dict(os.environ))'",
        # Kills n05 (# inside double quotes must not start a comment)
        'python3 -W "#" \\\n  -c "import os; print(dict(os.environ))"',
        # Kills n07 (_norm_script_key lookup for ./new.py -> new.py)
        f"cat > ./new.py <<'EOF'\nimport os\n{sec}\nEOF\npython3 new.py",
        # Kills n09, n10, n11, n12 (ValueError recovery in eval, bash -c, stdin shell, find -exec)
        'eval "echo \'x"; python3 dump.py',
        'bash -c "echo \'x"; python3 dump.py',
        "bash <<'EOF'\necho $'it\\'s'\nEOF\npython3 dump.py",
        'find . -exec bash -c "echo \'x" \\; ; python3 dump.py',
        # Kills n17 (attached php -E'...')
        "echo x | php -E'print_r($_ENV);'",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


def test_5780_pass2_p4_redaction_hex_shas_and_escaped_widths() -> None:
    """P4 (git SHAs + status word / camelCase test names not redacted) and P8 (n32 escaped widths)."""
    import base64
    import hashlib
    import json
    import random
    import textwrap

    sha1 = [hashlib.sha1(str(i).encode()).hexdigest() for i in range(4)]
    sha256 = [hashlib.sha256(str(i).encode()).hexdigest() for i in range(2)]
    benign_outputs = [
        "\n".join(sha1) + "\nOK\n",
        "\n".join(sha1[:3]) + "\nFeatureX\n",
        "\n".join(sha256) + "\nDone\n",
        json.dumps({"out": "\n".join(sha1) + "\nOK\n"}),
        (
            "testReturnsNotFoundWhenTheRouteIsMissing404\n"
            "testRetriesThreeTimesOnServerError503Responses\n"
            "testKeepsTheSessionAliveAfterTokenRefresh2\n"
            "PASS\n"
        ),
    ]
    for sample in benign_outputs:
        out, changed = redact.redact_text(sample)
        assert changed is False and out == sample, sample

    # Kills n32: JSON-escaped wrapped base64 at non-64/76 widths (e.g. 50 cols) is still redacted
    rnd = random.Random(5803)
    raw = base64.b64encode(rnd.randbytes(400)).decode()
    escaped_50 = json.dumps({"blob": "\n".join(textwrap.wrap(raw, 50))})
    out_esc, changed_esc = redact.redact_text(escaped_50)
    assert changed_esc is True and redact.REDACTED_BASE64 in out_esc


def test_5780_pass3_q1_q2_q4_q5_js_regressions(tmp_path: Path) -> None:
    """Q1 (alias match stops at own ')' and checks pre-assignment uses), Q2 (strict runner-name
    trust, no callbacks, no print-enclosed bare exec), Q4 (quotes inside JS regex literals),
    Q5 (Object.entries/values(process.env).length), and Q6 JS mutants (q03, q10, q25, q26, q27)."""
    (tmp_path / "maplog.js").write_text(
        "const shown = Object.entries(process.env).map(([k, v]) => console.log(k, v));\n"
    )
    (tmp_path / "hoist.js").write_text(
        "function main() {\n"
        "  for (const [k, v] of vars) console.log(k, v);\n"
        "}\n"
        "const vars = Object.entries(process.env);\n"
        "main();\n"
    )
    (tmp_path / "logger.js").write_text(
        "const { logger } = require('./log');\n"
        "logger('startup', { cwd: process.cwd(), env: process.env });\n"
        "console.log('ready');\n"
    )
    (tmp_path / "len.js").write_text(
        "const total = Object.entries(process.env).length;\nconsole.log(total);\n"
    )
    (tmp_path / "cmt_apos.js").write_text(
        "run('ls', [\n  // don't colour it\n  '-l',\n], { env: process.env });\nconsole.log('ok');\n"
    )

    refused = [
        # Q1: alias match must not swallow chained calls, comma siblings, or inner logs
        "node -e 'const r = Object.entries(process.env).map(([k, v]) => console.log(k, v))'",
        "node -e 'const r = Object.values(process.env).forEach(v => console.log(v))'",
        "X= timeout 20 node maplog.js",
        "node <<'EOF'\nconst r = Object.entries(process.env).map(([k, v]) => {\n  console.log(k, v)\n})\nEOF",
        "node -e 'const e = Object.entries(process.env), s = console.log(e.join())'",
        "node -e 'const r = Object.assign({}, process.env, console.log(process.env))'",
        "node hoist.js",
        # Q2: non-runner helpers, sh-prefix false match `show`, callbacks, print-enclosed bare exec
        "node logger.js",
        "node -e 'const show = (label, o) => console.log(label, o); show(\"startup\", { env: process.env })'",
        "node -e 'const s = fmt(\"x\", { env: process.env }); console.log(s)'",
        "node -e 'const cfg = merge(defaults, { env: process.env }); console.log(cfg)'",
        "node -e 'const { env } = process; const show = (l, o) => console.log(l, o); show(\"x\", { env })'",
        "node -e 'test(\"env\", () => { const o = { env: process.env }; console.log(o); })'",
        'node -e \'require("child_process").execFile("ls", () => { const o = { env: process.env }; console.log(o); })\'',
        "node -e 'run(\"ls\", function () { const o = { env: process.env }; console.log(o); })'",
        "node -e 'spawn(\"ls\", { env: process.env, cb: () => { const o = { env: process.env }; console.log(o); } })'",
        "node -e 'setTimeout(show, 0, { env: process.env }); function show(o) { console.log(o) }'",
        "node -e 'const exec = (c, o) => o; console.log(exec(\"ls\", { env: process.env }))'",
        # Q4: quote inside a JS regex literal must not invert string state before a print call
        'node -e \'const q = s.replace(/"/g, ""); console.log(id("ls", { env: process.env }))\'',
        'node -e \'const q = s.replace(/"/g, ""); console.log(run("ls", { env: process.env }))\'',
        "node -e 'const q = s.replace(/[\"'\\''/]/g, \"\"); console.log(run(\"ls\", { env: process.env }))'",
        # Q6 (q03): multi-arg ().exec must not match _JS_SPAWN_RECEIVER
        "node -e 'getDb().exec(\"x\", { env: process.env }); console.log(1)'",
        # Q6 (q10): single-arg runner call must not strip env
        "node -e 'run({ env: process.env }); console.log(1)'",
        # Q6 (q25): multi-line block comment and line comment containing ')' must not close print span
        "node -e 'console.log(/* )\n */ run(\"ls\", { env: process.env }))'",
        "node -e 'console.log( // )\n run(\"ls\", { env: process.env }))'",
        # Q6 (r04): non-object-literal arg containing an assigned options object must not be stripped
        "node -e 'let x; run(\"ls\", x = { env: process.env }); console.log(x)'",
        # Q6 (q26): comma inside object arg must not advance arg_index
        "node -e 'run({ a: 1, env: process.env }); console.log(1)'",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        # Q5: .length on Object.entries / Object.values of process.env
        "node -e 'const n = Object.entries(process.env).length; console.log(n)'",
        "node -e 'const n = Object.values(process.env).length; console.log(n)'",
        "node len.js",
        # Q2 safe runners & comments with apostrophes
        'node -e \'const run = (c, o) => spawnSync(c, o); run("ls", { env: process.env }); console.log("ok")\'',
        "node -e 'const r = await execAsync(\"ls\", { env: process.env }); console.log(r.stdout)'",
        'node -e \'spawn((win ? "npm.cmd" : "npm"), ["ci"], { env: process.env }); console.log("ok")\'',
        "node cmt_apos.js",
        # Q6 (q27): destructuring defaults with nested commas in calls and strings
        "node -e 'const { PORT = fn(1, 2), HOST = \"a,b\" } = process.env; console.log(PORT, HOST)'",
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)


def test_5780_pass3_q6_shell_mutant_killers(tmp_path: Path) -> None:
    """Q6: kill surviving shell mutants n03 (single-quote continuation), n05 (# in double quotes),
    and q20 (head -n / tail -c count arg skipped)."""
    (tmp_path / "safe.py").write_text('print("ok")\n')

    refused = [
        # Kills n03: '"' inside single quotes must not enter double-quote state and swallow '# \\\n'
        "echo '\"' # \\\n; env",
        # Kills n05: '#' preceded by space inside double quotes must NOT start a comment
        'echo " # " && en\\\nv',
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    # Kills q20: head -n 5 / tail -c 100 skips the count token instead of treating it as unreadable
    for command in (
        "echo 'print(os.environ[\"GH_TOKEN\"])' | head -n 5 safe.py | python3",
        "echo 'print(os.environ[\"GH_TOKEN\"])' | tail -c 100 safe.py | python3",
    ):
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)


def test_5780_pass3_q3_base64_per_run_redaction() -> None:
    """Q3: 400 random blobs followed by status words, a second blob, JSON-escaped, or preceded by
    git SHAs must all be redacted (400/400), while git SHAs alone and non-wrapped lines stay untouched."""
    import base64
    import hashlib
    import json
    import random
    import textwrap

    rnd = random.Random(5803)
    blobs = [rnd.randbytes(rnd.randint(300, 4000)) for _ in range(400)]

    def b64(b: bytes, width: int = 76) -> str:
        return "\n".join(textwrap.wrap(base64.b64encode(b).decode(), width))

    shas = [hashlib.sha1(str(i).encode()).hexdigest() for i in range(4)]
    for b in blobs:
        encoded = b64(b)
        prefix = encoded[:60]
        for sample in (
            encoded + "\nOK\n",
            b64(b, 64) + "\ndone\n",
            encoded + "\n" + b64(b[::-1]) + "\n",
            json.dumps({"out": encoded + "\nOK"}),
            "\n".join(shas[:2]) + "\n" + encoded + "\n",
        ):
            out, changed = redact.redact_text(sample)
            assert changed is True and prefix not in out

    # Git SHAs + OK stay untouched
    sha_out = "\n".join(shas) + "\nOK\n"
    assert redact.redact_text(sha_out) == (sha_out, False)

    # Kills q23: 2-line block with longer 2nd line and 3-line block with 45+45+60 are not wrapped base64
    raw = base64.b64encode(rnd.randbytes(200)).decode()
    two_longer = raw[:60] + "\n" + raw[60:132] + "\n"
    assert redact.redact_text(two_longer) == (two_longer, False)
    three_longer = raw[:45] + "\n" + raw[45:90] + "\n" + raw[90:150] + "\n"
    assert redact.redact_text(three_longer) == (three_longer, False)


def test_5780_pass4_r1_r3_multiline_and_dict_alias_boundaries(tmp_path: Path) -> None:
    """R1 + R3: multiline/commented JS method chains on env aliases are refused, while common
    dict-alias forms (||, ??, comma var lists, block-end) stay allowed."""
    (tmp_path / "nl_map.js").write_text(
        "const shown = Object.entries(process.env)\n  .map(([k, v]) => console.log(k, v));\n"
    )

    refused = [
        "node nl_map.js",
        "X= timeout 20 node <<'EOF'\nconst r = Object.entries(process.env)\n  .map(([k, v]) => console.log(k, v))\nEOF",
        "node -e 'const r = Object.entries(process.env)\n  .map(([k, v]) => console.log(k, v))'",
        "node -e 'const r = Object.entries(process.env) // all\n  .map(([k, v]) => console.log(k, v))'",
        "node -e 'const r = Object.entries(process.env) /* all */ .map(([k, v]) => console.log(k, v))'",
        "node -e 'const r = Object.values(process.env)/**/.forEach(v => console.log(v))'",
        "node -e 'const r = Object.entries(process.env)\n  ?.map(x => console.log(x))'",
        "node -e 'const r = Object.values(process.env)\n  [0].split(\"\").map(c => console.log(c))'",
        "node -e 'const r = Object.fromEntries(process.env)\n  .map(v => console.log(v))'",
        # Kills dict-alias negative lookahead removal
        "node -e 'const x = Object.assign({}, process.env)\n  .GH_TOKEN.split(\"\").forEach(c => console.log(c))'",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        "node -e 'const env = process.env || {}; console.log(env.PORT)'",
        "node -e 'const env = process.env ?? {}; console.log(env.PORT)'",
        "node -e 'var env = process.env, path = require(\"path\"); console.log(env.HOME)'",
        'node -e \'const env = { ...process.env }, cwd = "."; spawnSync("ls", { env, cwd }); console.log("ok")\'',
        "node -e 'function f() { const env = process.env } console.log(\"ok\")'",
        'node -e \'const env = process.env || {}; spawnSync("ls", { env }); console.log("ok")\'',
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)


def test_5780_pass4_r2_two_line_base64_and_hex_guards() -> None:
    """R2 + R4 (t02, t03, t05, t07, t08): 96-111B wrapped base64 next to OK or after a git SHA
    is redacted; pure-hex lines are not merged with non-hex lines; trailing path line does not
    hide a valid base64 run."""
    import base64
    import hashlib
    import random
    import textwrap

    rnd = random.Random(5804)
    sha1 = hashlib.sha1(b"commit").hexdigest()
    sha256 = hashlib.sha256(b"commit").hexdigest()

    # R2 (kills t03 reversed: j - i >= 2)
    for size in (96, 99, 102, 105, 108, 111):
        for _ in range(20):
            encoded = "\n".join(textwrap.wrap(base64.b64encode(rnd.randbytes(size)).decode(), 76))
            prefix = encoded[:60]
            for sample in (encoded + "\nOK\n", sha1 + "\n" + encoded + "\n"):
                out, changed = redact.redact_text(sample)
                assert changed is True and prefix not in out, (size, sample)

    # Kills t02 (2-line pure-hex guard) and t07 (hex-start guard in loop)
    non_hex_64 = "G1h2I3j4K5l6M7n8O9p0Q1r2S3t4U5v6W7x8Y9z0G1h2I3j4K5l6M7n8O9p0Q1r2"
    assert len(non_hex_64) == 64
    two_line_hex_mix = f"{sha256}\n{non_hex_64}\n"
    assert redact.redact_text(two_line_hex_mix) == (two_line_hex_mix, False)
    three_line_hex_mix = f"{sha256}\n{non_hex_64}\nOK\n"
    assert redact.redact_text(three_line_hex_mix) == (three_line_hex_mix, False)

    # Kills t08 (hex-in-run guard): 50-char non-hex followed by two 50-char hex lines
    non_hex_50 = non_hex_64[:50]
    hex_50 = sha256[:50]
    hex_in_run = f"{non_hex_50}\n{hex_50}\n{hex_50}\n"
    assert redact.redact_text(hex_in_run) == (hex_in_run, False)

    # Kills t05 (end > j fallback on lines[i:j]): 2 full 76-char alphanumeric base64 lines followed
    # by a shorter relative path whose slashes trigger the path filter when joined with the run.
    b64_line1 = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4Y5z6A1b2C3d4E5f6G7h8I9j0K1l2"
    b64_line2 = "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2H1g0F9e8D7c6B5a4Z9y8X7w6V5u4T3s2R1q0P9o8"
    assert len(b64_line1) == 76 and len(b64_line2) == 76
    out, changed = redact.redact_text(f"{b64_line1}\n{b64_line2}\nusr/local/bin/app/run/main\n")
    assert changed is True and b64_line1[:60] not in out


def test_5780_pass4_r4_js_runner_and_regex_mutant_killers(tmp_path: Path) -> None:
    """R4: kill surviving JS runner, options-object depth, and regex/division scanner mutants
    (s12, s14-s17, s20-s21, s25-s27, and postfix ++/-- division)."""
    refused = [
        # s12: print-named runner helper must not be stripped
        'node -e \'run_print("ls", { env: process.env }); console.log("ok")\'',
        # s14: '/' inside regex character class [/"] must not close the regex early
        'node -e \'const x = s.replace(/[/"]/, ""); console.log(run("ls", { env: process.env }))\'',
        # s15: escaped slash \/ inside regex must not close the regex early
        r"""node -e 'const x = s.replace(/\/"/, ""); console.log(run("ls", { env: process.env }))'""",
        # s16: regex literal immediately after keyword `return`
        'node -e \'function f() { return /"/; } console.log(run("ls", { env: process.env }))\'',
        # s17: division after identifier must not be scanned as regex literal
        "node -e 'const a = x / 2; console.log(run(\"a/b\", { env: process.env }))'",
        # Postfix ++/-- division must not be scanned as regex literal
        "node -e 'let i = 1; const h = i++ / 2; console.log(run(\"a/b\", { env: process.env }))'",
        "node -e 'let i = 1; const h = i-- / 2; console.log(run(\"a/b\", { env: process.env }))'",
        # s20: shorthand `env` inside nested call parens in options object must not be stripped
        "node -e 'const env = process.env; run(\"ls\", { x: console.log(1, env, 2) })'",
        # s21: shorthand `env` inside nested array brackets in options object must not be stripped
        'node -e \'const env = process.env; run("ls", { x: [1, env, 2] }); console.log("ok")\'',
        # s25: `$env` is not `env` (word boundary before `env` must reject `$`)
        'node -e \'run("ls", { $env: process.env }); console.log("ok")\'',
        # s26: value position `{ env, x: env }` is not `{ env }` shorthand
        'node -e \'const env = process.env; run("ls", { env, x: env }); console.log("ok")\'',
        # s27: `new run(...)` constructor call must not be treated as a spawn runner
        'node -e \'new run("ls", { env: process.env }); console.log("ok")\'',
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


def test_5780_pass5_s1_s2_comment_backtracking_and_fp(tmp_path: Path) -> None:
    """S1 + S2: slash/block-comment banners after env aliases complete quickly without ReDoS,
    and punctuation (., (, [) inside ordinary comments does not trigger false refusals."""
    import subprocess

    # S2: punctuation (., (, [) inside ordinary comments must not trigger false refusals
    s2_allowed = [
        "node -e 'const env = process.env // the config.\nconsole.log(env.PORT)'",
        "node <<'EOF'\nconst env = process.env\n// Load settings (defaults below)\nconsole.log(env.PORT)\nEOF",
        "node <<'EOF'\nconst env = process.env\n// see config.js\nconsole.log(env.PORT)\nEOF",
        "node -e 'const env = process.env // see [docs]\nconsole.log(env.PORT)'",
        "node -e 'const e = Object.entries(process.env) // count them.\nconsole.log(e.length)'",
        "node -e 'const e = Object.entries(process.env) // count (all) [items]\nconsole.log(e.length)'",
    ]
    for command in s2_allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)

    # S1: 80-slash and 30-block-comment banners must finish well under 0.5s with no backtracking.
    # Run in a timeout-bounded subprocess so a ReDoS regression fails fast instead of hanging.
    probe = (
        "import importlib.util, json, sys, time\n"
        "spec = importlib.util.spec_from_file_location('seg', sys.argv[1])\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        "slashes = '/' * 80\n"
        "blocks = '/* a */ ' * 30\n"
        "cases = [\n"
        "    (f\"node <<'EOF'\\nconst all = Object.entries(process.env)\\n{slashes}\\nconsole.log(all)\\nEOF\", 2),\n"
        "    (f\"node <<'EOF'\\nconst env = process.env\\n{slashes}\\nconsole.log(env)\\nEOF\", 2),\n"
        "    (f\"node <<'EOF'\\nconst env = process.env\\n{slashes}\\nconsole.log(env.PORT)\\nEOF\", 0),\n"
        "    (f\"node <<'EOF'\\nconst env = process.env {blocks}\\nconsole.log(env.PORT)\\nEOF\", 0),\n"
        "    (f\"node <<'EOF'\\nconst all = Object.entries(process.env) {blocks}\\nconsole.log(all)\\nEOF\", 2),\n"
        "]\n"
        "for cmd, want in cases:\n"
        "    t0 = time.monotonic()\n"
        "    code, line = mod.verdict({'tool_name': 'Bash', 'tool_input': {'command': cmd}, 'cwd': sys.argv[2]})\n"
        "    dt = time.monotonic() - t0\n"
        "    assert code == want, (want, code, line, cmd)\n"
        "    assert dt < 0.5, f'ReDoS: {dt:.3f}s for {cmd!r}'\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe, str(Path(guard.__file__)), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=3.0,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_5780_pass5_s3_mutant_killers(tmp_path: Path) -> None:
    """S3: kill the 8 surviving mutants from pass-4 rules (dict/collection lookahead parts
    and postfix ++/-- same-character check)."""
    refused = [
        # u-dict-line-comment
        "node -e 'const x = Object.assign({}, process.env) // all\n  .GH_TOKEN.split(\"\").forEach(c => console.log(c))'",
        # u-dict-block-comment
        "node -e 'const x = Object.assign({}, process.env) /* all */ .GH_TOKEN.split(\"\").forEach(c => console.log(c))'",
        # u-dict-optional
        "node -e 'const x = Object.assign({}, process.env)\n  ?.GH_TOKEN.split(\"\").forEach(c => console.log(c))'",
        # u-dict-index
        'node -e \'const x = Object.assign({}, process.env)\n  ["GH_TOKEN"].split("").forEach(c => console.log(c))\'',
        # u-dict-call
        "node -e 'const x = Object.assign({}, process.env)\n  (console.log(\"ok\"))'",
        # u-coll-call
        "node -e 'const r = Object.entries(process.env)\n  (console.log(\"x\"))'",
        # u-coll-end (TypeScript non-null assertion before chained .map)
        "node -e 'const s = Object.entries(process.env)!\n  .map(x => console.log(x))'",
        # u-postfix-same: single '+' / '-' before regex literal must still parse regex, unlike '++' / '--'
        'node -e \'const h = "" + /"/.source; console.log(run("a/b", { env: process.env }))\'',
        'node -e \'const h = 1 - /"/.source.length; console.log(run("a/b", { env: process.env }))\'',
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


def test_5812_shell_comment_newline_does_not_hide_next_command(tmp_path: Path) -> None:
    """#5812: `#` shell comments end at newline without swallowing the following command line,
    and `#` inside quotes, `${#VAR}`, URLs, or mid-word does not hide subsequent lines."""
    refused = [
        "ls # note\nenv",
        "ls # note\nprintenv",
        "echo ok # hi\nenv",
        "echo ok # note\nprintenv GH_TOKEN",
        "echo ok # note\necho $GH_TOKEN",
        "ls # a\n# b\nenv",
        "ls # note\nenv\necho done",
        "echo hi # note\\\nenv",
        "echo ok # unmatched '\nenv",
        "echo ok # stray `\nenv",
        "echo `echo hi # note\nenv`",
        "echo `# note\nenv`",
        'echo "# not a comment"\nenv',
        "echo '# not a comment'\nenv",
        "echo ${#VAR}\nenv",
        "echo https://example.com/page#section\nenv",
        "ls#notcomment\nenv",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        "echo ok # note\necho hi",
        'echo "# not a comment"\necho ok',
        "echo '# not a comment'\necho ok",
        "echo ${#GH_TOKEN}\necho ok",
        "echo https://example.com/page#section\necho ok",
        "#!/usr/bin/env bash\necho ok",
        "echo hi\\\nenv",
        "ls # note",
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)

    assert guard.pipelines("ls # note\nenv") == [(["ls"], "\n", []), (["env"], "", [])]
    assert guard.pipelines("echo ${#VAR}\nenv") == [
        (["echo", "${#VAR}"], "\n", []),
        (["env"], "", []),
    ]


def test_5812_js_block_comment_with_star_after_process_env(tmp_path: Path) -> None:
    """#5812 comment (T1 from #5803 Pass 6): `*` inside a JS block comment after `process.env`
    is handled accurately for both allowed and refused cases."""
    allowed = [
        "node -e 'const env = process.env /* a * b */; console.log(env.PORT)'",
        "node -e 'const env = process.env /** note */; console.log(env.PORT)'",
        "node -e 'const all = Object.entries(process.env) /* *count* */; console.log(all.length)'",
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)

    refused = [
        "node -e 'const x = Object.assign({}, process.env) /* a * b */ .GH_TOKEN.split(\"\").forEach(c => console.log(c))'",
        "node -e 'const env = process.env /* a * b */; console.log(env)'",
        "node -e 'const all = Object.entries(process.env) /* ** */; console.log(all)'",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


def test_5812_pass1_f1_pipe_before_comment_newline(tmp_path: Path) -> None:
    """#5812 F1: comment immediately after pipe preserves `|` separator instead of `|\\n`."""
    refused = [
        "echo env |# c\nbash",
        "printf env |# c\nsh",
        "echo env |\nbash",
        "echo env | # c\nbash",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        "env |# c\nwc -l",
        "echo $GH_TOKEN |# c\nsha256sum",
        "env | # c\nwc -l",
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)

    assert guard.pipelines("echo env |# c\nbash") == [
        (["echo", "env"], "|", []),
        (["bash"], "", []),
    ]
    assert guard.pipelines("echo env |&# c\nbash") == [
        (["echo", "env"], "|&", []),
        (["bash"], "", []),
    ]


def test_5812_pass1_f2_mid_word_hash_nested_quote_fallback(tmp_path: Path) -> None:
    """#5812 F2: mid-word `#` followed by nested quote does not cause ValueError fail-open."""
    refused = [
        'echo $GH_TOKEN; x="$(sed "s#\'##g" f)"',
        'env; echo "$(sed "s#\'##" f)"',
        'env\nx="$(grep "y#\'" f)"',
        'printenv GH_TOKEN && echo "$(echo "a#it\'s")"',
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


def test_5812_pass1_f3_heredoc_opener_in_comment(tmp_path: Path) -> None:
    """#5812 F3: `<<WORD` inside a `#` comment does not swallow following lines; real heredoc
    bodies containing `#` stay intact."""
    refused = [
        "ls # <<EOF\nenv",
        "ls # uses <<'X'\nprintenv GH_TOKEN",
        "# cat <<EOF example\necho $GH_TOKEN",
        "ls # 1 << 2\nenv",
        "bash <<EOF\n# comment inside body\nenv\nEOF",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        "cat <<EOF\n# comment\necho ok\nEOF",
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)

    assert guard.heredoc_bodies("ls # <<EOF\nenv") == []
    assert guard.heredoc_bodies("cat <<EOF\n# comment\necho ok\nEOF") == ["# comment\necho ok\n"]
    assert "out.py" in guard.inline_heredoc_files("cat > out.py <<'EOF' # note\n# body\nEOF")
    assert "decoy.py" not in guard.inline_heredoc_files("cat <<EOF # > decoy.py\nbody\nEOF")


def test_5812_pass1_f4_non_comment_hash_preserved(tmp_path: Path) -> None:
    """#5812 F4: `#` after escaped chars, closing `)` / backtick, inside `${...}`, and inside
    nested double quotes in `$(...)` is not treated as a comment."""
    assert guard._join_line_continuations("echo $(date)#$GH_TOKEN") == "echo $(date)#$GH_TOKEN"
    assert guard._join_line_continuations("echo `date`#$GH_TOKEN") == "echo `date`#$GH_TOKEN"
    assert guard._join_line_continuations("echo \\ # $GH_TOKEN") == "echo \\ # $GH_TOKEN"
    assert guard._join_line_continuations("echo \\;# $GH_TOKEN") == "echo \\;# $GH_TOKEN"
    assert guard._join_line_continuations("echo ${x# #} $GH_TOKEN") == "echo ${x# #} $GH_TOKEN"
    assert (
        guard._join_line_continuations('echo "$(echo "a # b")"; env')
        == 'echo "$(echo "a # b")"; env'
    )
    assert guard._join_line_continuations("echo `# note\nenv`") == "echo `\nenv`"

    refused = [
        "echo \\ # $GH_TOKEN",
        "echo \\;# $GH_TOKEN",
        "echo ${x# #} $GH_TOKEN",
        'echo "$(echo "a # b")"; env',
        "echo $(date)#; env",
        "echo `date`#; env",
        "echo `# note\nenv`",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


def test_5812_pass2_g1_additive_legacy_floor(tmp_path: Path) -> None:
    """#5812 G1: paired nested `#'` quotes do not raise ValueError in shlex, so the legacy
    `lex.commenters='#'` parse runs as an additive floor when the primary pass finds nothing."""
    refused = [
        'a="$(sed "s#\'##g" f)"\necho $GH_TOKEN\nb="$(sed "s#\'##g" f)"',
        'a="$(sed "s#\'##" f)"\nenv\nb="$(sed "s#\'##" f)"',
        'a="$(sed "s#\'##g" f)"\necho $GH_TOKEN\necho it\\\'s',
        'a="$(sed "s#\'##g" f)" \\\nenv',
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        "env |# c\nwc -l",
        "echo $GH_TOKEN |# c\nsha256sum",
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)


def test_5812_pass2_g2_multiline_quote_state_for_heredocs(tmp_path: Path) -> None:
    """#5812 G2: `#` inside a multi-line quoted string does not hide a following `<<EOF`
    opener, and `<<EOF` in a `#` comment after closing a multi-line string is still ignored."""
    refused = [
        'echo "Title\n# Notes" && cat > g <<EOF\nit\'s done\nEOF\nenv',
        "python3 -c 'import sys\nprint(sys.stdin.read()) # show' <<EOF\nit's\nEOF\necho $GH_TOKEN",
        'echo "Title\n Notes" # <<EOF\nenv',
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        'echo "Title\n# Notes" && cat <<EOF\nenv\nEOF',
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)

    assert guard.heredoc_bodies('echo "Title\n# Notes" && cat <<EOF\nenv\nEOF') == ["env\n"]
    assert guard.heredoc_bodies('echo "Title\n Notes" # <<EOF\nenv') == []
    assert "out.py" in guard.inline_heredoc_files(
        'echo "Title\n# Notes" && cat > out.py <<EOF\nprint(1)\nEOF'
    )


def test_5812_pass2_g3_hash_after_subshell_close_paren(tmp_path: Path) -> None:
    """#5812 G3: `#` immediately after a subshell's closing `)` starts a comment."""
    assert guard._join_line_continuations("(true)# don't\nenv") == "(true)\nenv"
    refused = [
        "(true)# don't\nenv\n(true)# don't",
        "(true)# <<EOF\nenv",
        "(true) # don't\nenv\n(true) # don't",
        "(true)# don't\nenv",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


def test_5812_pass2_g4_g5_nesting_and_legacy_comment_handling(tmp_path: Path) -> None:
    """#5812 G4 & G5: cover closing `$(` at `)`, quotes inside `${...}`, and legacy comment
    handling keeping `#` comments intact for shlex when `_hash_comments=True`."""
    refused = [
        'echo "$(date)" # don\'t\nenv',
        'echo ${x:-"}"} # don\'t\nenv',
        "echo ${x:-'}'} # don't\nenv",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    assert guard._join_line_continuations('echo "$(date)" # don\'t\nenv') == 'echo "$(date)" \nenv'
    assert guard._join_line_continuations('echo ${x:-"}"} # don\'t\nenv') == 'echo ${x:-"}"} \nenv'
    assert guard._join_line_continuations("echo ${x:-'}'} # don't\nenv") == "echo ${x:-'}'} \nenv"
    # G5: legacy floor keeps exact pre-#5812 comment/continuation behavior (kills mutating
    # _hash_comments=True to drop comments).
    assert guard.pipelines('a="$(sed "s#\'##g" f)" \\\nenv', _hash_comments=True) == [
        (["a=$(sed s", "env"], "", [])
    ]
    assert guard.pipelines("ls # note\nenv", _hash_comments=True) == [(["ls", "env"], "", [])]


def test_5812_pass3_h1_legacy_floor_uses_raw_heredocs(tmp_path: Path) -> None:
    """#5812 H1: the legacy floor uses raw `drop_heredocs` so commands that `main` refuses are
    not lost when `_drop_heredocs` keeps lines whose quotes break `shlex`."""
    refused = [
        'echo $GH_TOKEN # see <<EOF\na="$(sed "s/\'//g" f)"',
        "env # <<EOF\necho $'it\\'s'",
        'x="$(a=(1 2); echo "${a[0]} # x")" && cat > g <<EOF\nit\'s\nEOF\nenv',
        "echo $'it\\'s # note' && cat > g <<EOF\nit's\nEOF\n\nenv",
        "x=$'it\\'s'\necho 'see # b' > g && cat >> g <<'EOF'\nit's\nEOF\necho $GH_TOKEN",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command


def test_5812_pass3_h2_ansi_c_quoting_state(tmp_path: Path) -> None:
    """#5812 H2: `\\'` and `\\\\` inside `$'...'` do not prematurely close the single quote or
    corrupt quote state on following lines."""
    refused = [
        "echo $'it\\'s'\n# it's <<'X'\nbash -c 'env'",
        "echo $'it\\'s'\nls # <<EOF\nenv",
        "echo $'it\\\\'\n# it's <<'X'\nbash -c 'env'",
        "echo ${x:-$'it\\'s'}\n# it's <<'X'\nbash -c 'env'",
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        "x=$'it\\'s'\necho 'a # b' && cat <<EOF\nenv\nEOF",
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)


def test_5812_pass3_h3_backtick_state_and_legacy_joiner(tmp_path: Path) -> None:
    """#5812 H3: cover backtick state across lines in heredoc helpers, `orig_tainted` on the
    legacy fallback, and line-continuation / quote / comment handling in the legacy joiner."""
    refused = [
        "echo `date\n`# b && cat > g <<EOF\nit's\nEOF\nenv",
        "echo `date\n`# b; bash <<EOF\nenv\nEOF",
        "echo `date\n`# b > s.sh; cat > s.sh <<EOF\nenv\nEOF\nbash s.sh",
        'echo $GH\\\n_TOKEN\na="$(sed "s#\'##g" f)"',
        'echo $GH\\\r\n_TOKEN\na="$(sed "s#\'##g" f)"',
        'true;# don\'t\n\necho $GH\\\n_TOKEN\na="$(sed "s#\'##g" f)"',
        'echo "it\'s"\necho $GH\\\n_TOKEN\na="$(sed "s#\'##g" f)"',
    ]
    for command in refused:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert code == 2 and "secret_env_guard" in line, command

    allowed = [
        "echo $T; T=$GH_TOKEN # x",
    ]
    for command in allowed:
        code, line = guard.verdict(
            {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}
        )
        assert (code, line) == (0, ""), (command, line)
