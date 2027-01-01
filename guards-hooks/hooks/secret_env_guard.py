#!/usr/bin/env python3
"""A Claude Code PreToolUse hook on Bash: refuse a command that prints the whole environment or a
secret variable's value (#2359).

A session's tool output lands in a transcript the agent server stores and shows in its UI, so a
secret printed there leaves the VM. A cloud environment carries secrets by design (the Codex login
`cloud_verifier.py seed` stores as ``CODEX_AUTH_JSON``, a Claude Code token, tokens a project adds).
``secret_output_redact.py`` provides a PostToolUse redaction layer via ``updatedToolOutput``, but
telemetry still captures the original output, so this PreToolUse check remains the primary control.
It reads the tool call's JSON on stdin and refuses (exit 2, the reason on stderr, as Claude Code's
PreToolUse contract takes it) a command one of whose segments:

- prints the whole environment: ``env``, ``printenv``, ``set``, ``export``/``export -p``,
  ``declare -p``/``-x``, ``typeset``, ``compgen -e`` is not one (it lists names only), or reads
  ``/proc/<pid>/environ``; or an interpreter one-liner (``python -c``, ``node -e``, ...) that
  prints ``os.environ`` or ``process.env`` whole;
- prints a variable whose name looks like a secret (``*_TOKEN``, ``*_KEY``, ``*_SECRET``,
  ``*AUTH*``, ``*PASSWORD*``, ``*CREDENTIAL*``): ``printenv NAME``, ``echo "$NAME"``, ``printf``,
  ``declare -p NAME``, or an interpreter one-liner that prints it.

Output that goes into a hasher or a counter (``| wc -c``, ``| sha256sum``, ``| grep -q``), a
variable's length (``${#NAME}``), a test (``[ -n "$NAME" ]``), ``env FOO=1 cmd``, ``printenv HOME``
and every command that merely has the variable in its environment pass. The refusal says why and
how to check a variable without printing it. Anything it can't read or parse is allowed (exit 0),
so a bug here never blocks work. Stdlib only, no subprocess: it runs on every Bash call.
"""

from __future__ import annotations

import ast
import json
import re
import shlex
import stat
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from poll_loop_guard import (
        HEREDOC,
        SEPARATORS,
        SHELL_DEPTH,
        SHELLS,
        drop_heredocs,
        shell_string,
        strip_leading,
    )
except (
    ImportError
) as missing:  # the shell parser is the guards skill's: fail open without it, saying so
    if __name__ != "__main__":
        raise
    print(missing, file=sys.stderr)
    sys.exit(0)

# a name holds a secret when one of its `_`-parts is, or ends in, one of these words (so GH_TOKEN,
# GITHUBTOKEN, CODEX_AUTH_JSON, ANDROID_KEYSTORE_B64 and AWS_SECRET_ACCESS_KEY do; TOKENIZER,
# AUTHOR and SSH_AUTH_SOCK do not)
SECRET_ENDINGS = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "CREDENTIALS",
    "APIKEY",
    "KEYSTORE",
)
SECRET_PARTS = {"KEY", "AUTH", "AUTHORIZATION", "OAUTH"}
NOT_SECRET = {"SSH_AUTH_SOCK"}
# a command that reduces its input to a length or a digest, or only tests it: no value comes out
REDUCERS = {"wc", "sha1sum", "sha224sum", "sha256sum", "sha384sum", "sha512sum", "shasum", "md5sum"}
REDUCERS |= {"cksum", "b3sum"}
QUIET_GREP = {"-q", "-c", "--quiet", "--silent", "--count", "-l", "-L"}
PRINTERS = {"echo", "printf", "print"}
# programs that print what they read; a command that only names /proc/<pid>/environ (echo, git,
# ls, a quiet grep) shows none of it
READERS = {"cat", "tac", "less", "more", "head", "tail", "strings", "xxd", "od", "hexdump", "tr"}
READERS |= {"cut", "paste", "sort", "uniq", "nl", "base64", "xargs", "awk", "gawk", "sed", "rev"}
READERS |= {"cp", "dd", "tee", "grep", "egrep", "fgrep", "rg", "ag", "ack", "column", "fold"}
# programs that run the rest of the line as a command, which strip_leading does not know
EXTRA_WRAPPERS = {"nice", "ionice", "stdbuf", "busybox", "setsid", "builtin", "chrt", "taskset"}
EXTRA_WRAPPER_VALUED = {
    "nice": {"-n", "--adjustment"},
    "ionice": {"-c", "-n", "-p", "-P", "-u"},
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "taskset": {"-c", "--cpu-list"},
    "chrt": {"-p"},
}
STRIP_LEADING_WRAPPERS = {"env", "time", "sudo", "xargs", "timeout"}
INTERPRETERS = re.compile(r"^(python[\d.]*|node|nodejs|deno|bun|perl|ruby|php|lua)$")
CODE_FLAGS = {"-c", "-e", "-p", "-r", "--eval", "--print"}
# `-E` is inline code in Perl (`perl -E '...'`), but ignore-env (no argument) in Python
PERL_CODE_FLAGS = {"-E"}
IMPLICIT_PRINT_FLAGS = {"-p", "--print"}
IMPLICIT_PRINT_INTERPS = {"node", "nodejs", "perl", "ruby"}
# flags that consume the next argument as a module/option value rather than a script path
# (`-I` is a valued include-path flag in perl/ruby, NOT Python where `-I` is isolated mode)
INTERP_VALUED_FLAGS = {
    "-W",
    "-X",
    "--require",
    "--import",
    "--loader",
    "--conditions",
    "--env-file",
    "--check-hash-based-pycs",
}
INTERP_I_VALUED_INTERPS = {"perl", "ruby"}
# `-r` loads a module in node/ruby (not inline code, unlike `php -r`)
MODULE_R_INTERPS = {"node", "nodejs", "ruby"}
# uv run flags that take a following argument before the command to execute
UV_RUN_VALUED_FLAGS = {
    "-p",
    "--python",
    "--with",
    "--with-editable",
    "--with-requirements",
    "--directory",
    "--project",
    "--env-file",
    "--extra",
    "--group",
    "--only-group",
    "--no-group",
    "--index",
    "--default-index",
    "--index-url",
    "--extra-index-url",
    "-C",
    "--config-setting",
    "--script",
}
# maximum script file size (bytes) read when an interpreter runs `<file>`
MAX_SCRIPT_BYTES = 65536
SHELL_CALLS = frozenset(
    {"system", "popen", "getoutput", "getstatusoutput", "create_subprocess_shell"}
)
ARGV_CALLS = frozenset(
    {"run", "Popen", "call", "check_call", "check_output", "create_subprocess_exec", "spawn"}
)
# quoted string literal (single, double, or JS template backticks) for non-Python fallback
_QSTR = r"""(?:'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`)"""
_FALLBACK_SHELL_CALL = re.compile(
    rf"\b(?P<fn>execSync|exec|system|popen|getoutput|getstatusoutput|shell_exec|passthru)"
    rf"\s*\(\s*(?P<cmd>{_QSTR})"
)
_FALLBACK_SUBPROC_SHELL = re.compile(
    rf"\b(?:run|Popen|call|check_call|check_output)\s*\(\s*(?P<cmd>{_QSTR})[^)]{{0,500}}\bshell\s*=\s*True\b"
)
_FALLBACK_SHELL_LIST = re.compile(
    rf"[\[(]\s*(?P<sh>{_QSTR})\s*,\s*(?:{_QSTR}\s*,\s*){{0,32}}(?P<flag>{_QSTR})\s*,\s*(?P<cmd>{_QSTR})"
)
_FALLBACK_SPAWN_SHELL = re.compile(
    rf"\b(?:spawn\w*|execFile\w*|system)\s*\(\s*(?P<sh>{_QSTR})\s*,\s*(?:\[\s*)?"
    rf"(?:{_QSTR}\s*,\s*){{0,32}}(?P<flag>{_QSTR})\s*,\s*(?P<cmd>{_QSTR})"
)
_FALLBACK_SPAWN_DIRECT = re.compile(
    rf"\b(?:spawn\w*|execFile\w*)\s*\(\s*(?P<prog>{_QSTR})(?:\s*,\s*\[(?P<args>[^\]]{{0,500}})\])?"
)
_FALLBACK_DIRECT_PROGS = frozenset(
    {"env", "printenv", "cat", "head", "tail", "strings", "grep", "awk", "gawk"}
)
_REGEX_DOT = re.compile(r"/[a-z]*\.\s*$")
ENV_RUN = re.compile(r"/proc/[^\s'\"]*\benviron\b")  # also /proc/self/task/1/environ
# code that starts a command that dumps, or opens the file
# (`set`, `export` and `env` count only as the whole string or list, with nothing but options and
# NAME=value words after `env` (no command to run), before `-p`/`-0`, a pipe, a redirect (`2>&1`
# too) or `;`: `set -e; make` and `['env', 'FOO=1', 'ls']` run something else, #2429)
ENV_OPT = r"(?:-u\s+\w+|-[^\s'\"]+|\w+=[^\s'\"]*)"
ENV_ITEM = r"(?:-u['\"]\s*,\s*['\"]\w+|-[^\s'\",]+|\w+=[^'\",]*)"
CODE_EXEC = re.compile(
    r"(?:popen|system|check_output|check_call|\brun|\bcall|exec\w*|spawn\w*)\(\s*[\[(]?\s*['\"]"
    r"(?:printenv\b"
    rf"|env(?:\s+{ENV_OPT})*\s*['\"]\s*(?:[\])]|,(?!\s*[\['\"]))"
    rf"|env['\"]\s*(?:,\s*['\"]{ENV_ITEM}['\"]\s*)*[\])]"
    r"|(?:env|set|export)(?:\s*['\"]\s*(?:[\])]|,(?!\s*[\['\"]))|\s+-[0p]\b|\s*(?:\d*[<>]|[;&|\n])))"
)
_JS_REGEX_EXEC = re.compile(r"/[^/\n]+/[a-z]*\.\s*exec\s*\(")
# `from os import environ`: the bare name then is the whole environment (#2429)
CODE_IMPORT_ENVIRON = re.compile(r"\bfrom\s+os\s+import\b[^\n;]*\benvironb?\b[^\n;]*")
CODE_BARE_ENVIRON = re.compile(
    r"(?<![\w.$])environb?\b(?!\s*(?:\[|\.get\b|\.setdefault\b|\.pop\b))"
)
CODE_STRING = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"")
# the first quoted name a lookup call takes: os.environ.get('NAME'), os.getenv("NAME"), ENV.fetch
CODE_GET = re.compile(
    r"(?:environ\.get|environ\.setdefault|getenv|env\.get|ENV\.fetch|ENV\.dig)\(\s*['\"]([A-Za-z0-9_]+)['\"]"
)
AWK_NAMED = re.compile(r"\bENVIRON\s*\[\s*[\"']([A-Za-z0-9_]+)[\"']")
AWK_ENV = re.compile(r"\bENVIRON\b(?!\s*\[\s*[\"'])")
# the whole environment inside code: os.environ / process.env / ENV / %ENV not indexed or looked up
CODE_WHOLE = re.compile(
    r"\bos\.environb?\b(?!\s*(?:\[|\.get\b|\.setdefault\b|\.pop\b))"
    r"|\bprocess\.env\b(?![\w.\[])"
    r"""|\bprocess\s*\[\s*['"]env['"]\s*\]"""
    r"|\b(?:Deno\.env\.toObject|environ\.items|getenv\(\s*\))"
    r"|(?<![\w$])%ENV\b|\bENV\.(?:to_h|each|inspect|to_a|map)\b|\bENV(?![\w\[.])|\$_ENV\b|\$_SERVER\b|\bgetenv\(\)"
)
CODE_NAMED = re.compile(
    r"(?:environb?|getenv|process\.env|ENV|env\.get)\W{1,4}(?:b(?=['\"]))?\W?([A-Za-z0-9_]+)"
)
CODE_PRINTS = re.compile(
    r"print|console\.|echo|puts|write|say\b|dump|stringify|log\b|inspect|\bpp?\b"
)
# $NAME and ${NAME}, with ${NAME:-x}, ${NAME#x} and the like (which can print the value); not
# ${#NAME} (a length) nor ${NAME:+x} / ${NAME+x} (which print x, never the value)
VAR_USE = re.compile(
    r"\$([A-Za-z_][A-Za-z0-9_]*)|\$\{!?([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_]|:?\+)"
)

# curl options that print the request, headers included (a short flag among others: `-sv`)
CURL_VERBOSE = re.compile(r"--verbose|--trace[\w-]*|-[A-Za-z]*v[A-Za-z]*")
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
ASSIGN_VALUE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\+?=(.*)", re.DOTALL)

HOW = (
    "Check a variable without printing it: `printenv NAME | wc -c` (its length), `printenv NAME |"
    ' sha256sum | cut -c1-8` (a short hash), `[ -n "${NAME-}" ] && echo set`, or list the names'
    " only with `compgen -e`. A transcript is stored by the agent server and shown in its UI, so a"
    " value printed there is no longer secret."
)


def secret(name: str) -> bool:
    if name in NOT_SECRET:
        return False
    if name != name.upper():  # environment names are upper case; `$key` is a loop variable
        return False
    parts = name.split("_")
    if "PUBLIC" in parts:  # PUBLIC_KEY holds no secret
        return False
    return any(p.endswith(SECRET_ENDINGS) or p in SECRET_PARTS for p in name.split("_"))


def pipelines(command: str) -> list[tuple[list[str], str, list[str]]]:
    """Each simple command's words, the separator that follows it ("" at the end) and the files it
    reads with ``<``, split as ``poll_loop_guard.segments`` splits them (a backtick substitution
    is a ``( … )`` group, a ``<(`` or ``$(`` token a separator). Raises ValueError on a quote it
    can't close."""
    text = re.sub(r"`([^`]*)`", r" ( \1 ) ", drop_heredocs(command))
    lex = shlex.shlex(text, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = "#"
    parts: list[list[str]] = [[]]
    reads: list[list[str]] = [[]]
    seps: list[str] = []
    target = ""  # "<" or ">" while the next word is a redirection's file
    for token in lex:
        punct = bool(token) and set(token) <= set("();<>|&\n")  # an operator, never a quoted word
        if token in SEPARATORS or (
            punct and (set(token) <= set(";&|\n") or set(token) & set("()"))
        ):
            seps.append(token)
            parts.append([])
            reads.append([])
            target = ""
        elif token and set(token) <= set("<>&") and set(token) & set("<>"):
            if parts[-1] and parts[-1][-1].isdigit():
                parts[-1].pop()
            if token.endswith("<<<"):
                target = "h"  # a here-string: the next word is the command's input
            else:
                target = "<" if token.endswith("<") and "<<" not in token else ">"
        elif target:
            if target == "<":
                reads[-1].append(token)
            elif target == "h":
                reads[-1].append("<<<" + token)
            target = ""
        else:
            parts[-1].append(token)
    seps.append("")
    return [(p, s, r) for p, s, r in zip(parts, seps, reads) if p or r]


def reduces(words: list[str]) -> bool:
    """Whether a command turns its input into a length, a digest or an exit status."""
    rest, _, _ = strip_leading(words, None)
    if not rest:
        return False
    prog, args = Path(rest[0]).name, rest[1:]
    if prog in REDUCERS:
        return True
    if prog in ("grep", "egrep", "fgrep", "rg"):
        return any(a in QUIET_GREP or re.fullmatch(r"-[a-zA-Z]*[qc][a-zA-Z]*", a) for a in args)
    if prog == "openssl":
        return args[:1] == ["dgst"]
    return False


def names_used(words: list[str], tainted: frozenset = frozenset()) -> list[str]:
    """The secret-shaped variables a command line reads with ``$NAME`` or ``${NAME}``, never
    ``${#NAME}`` (a length). ``tainted``: names assigned from a secret earlier in the command."""
    found: list[str] = []
    for word in words:
        for m in VAR_USE.finditer(word):
            name = m.group(1) or m.group(2)
            if name and (secret(name) or name in tainted):
                found.append(name)
    return found


def _unquote(token: str) -> str:
    """Unwrap a matched quoted string literal from non-Python source."""
    inner = token[1:-1]
    return re.sub(
        r"\\([\\\"'`nt])",
        lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)),
        inner,
    )


def _call_attr(func: ast.AST) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _kw_arg(call: ast.Call, names: tuple[str, ...]) -> ast.AST | None:
    for kw in call.keywords:
        if kw.arg in names:
            return kw.value
    return None


def _kw_truthy(call: ast.Call, name: str) -> bool:
    node = _kw_arg(call, (name,))
    return isinstance(node, ast.Constant) and bool(node.value)


def _eval_str(node: ast.AST, bindings: dict[str, object], depth: int = 0) -> str | None:
    if depth > 64:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        val = bindings.get(node.id)
        return val if isinstance(val, str) else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _eval_str(node.left, bindings, depth + 1)
        right = _eval_str(node.right, bindings, depth + 1)
        if left is not None and right is not None:
            return left + right
        return None
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        has_const = False
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
                has_const = True
            else:
                parts.append("x")
        return "".join(parts) if has_const else None
    return None


def _eval_argv(node: ast.AST, bindings: dict[str, object]) -> list[str] | None:
    if isinstance(node, (ast.List, ast.Tuple)):
        items: list[str] = []
        for elt in node.elts:
            s = _eval_str(elt, bindings)
            if s is None:
                return None
            items.append(s)
        return items or None
    if isinstance(node, ast.Name):
        val = bindings.get(node.id)
        return list(val) if isinstance(val, list) else None
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "split"
    ):
        if (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "shlex"
            and node.args
            and (s := _eval_str(node.args[0], bindings)) is not None
        ):
            try:
                return shlex.split(s) or None
            except ValueError:
                return None
        if not node.args and (s := _eval_str(node.func.value, bindings)) is not None:
            return s.split() or None
    return None


def _argv_to_command(argv: list[str]) -> str | None:
    if not argv:
        return None
    if (inner := shell_string(argv)) is not None:
        return inner
    return shlex.join(argv)


def _python_embedded_commands(code: str) -> list[str] | None:
    """Return shell commands executed by Python ``code`` via AST, or None when ``code`` isn't
    valid Python (so the caller falls back to regex extraction for other languages)."""
    try:
        tree = ast.parse(textwrap.dedent(code))
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return None
    bindings: dict[str, object] = {}
    for _ in range(2):
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
            ):
                name = node.targets[0].id
                if (s := _eval_str(node.value, bindings)) is not None:
                    bindings[name] = s
                elif (argv := _eval_argv(node.value, bindings)) is not None:
                    bindings[name] = argv
    out: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        attr = _call_attr(node.func)
        if not attr:
            continue
        first = node.args[0] if node.args else _kw_arg(node, ("args", "cmd", "command"))
        shell_true = _kw_truthy(node, "shell")
        if attr in SHELL_CALLS or (attr in ARGV_CALLS and shell_true):
            if first is not None:
                if (s := _eval_str(first, bindings)) is not None:
                    out.append(s)
                elif (argv := _eval_argv(first, bindings)) is not None:
                    out.append(argv[0])
        elif attr in ARGV_CALLS:
            if attr == "create_subprocess_exec":
                items = [_eval_str(a, bindings) for a in node.args]
                if (
                    items
                    and all(x is not None for x in items)
                    and (cmd := _argv_to_command([x for x in items if x is not None])) is not None
                ):
                    out.append(cmd)
            elif first is not None:
                if (argv := _eval_argv(first, bindings)) is not None:
                    if (cmd := _argv_to_command(argv)) is not None:
                        out.append(cmd)
                elif (s := _eval_str(first, bindings)) is not None and not any(
                    c.isspace() for c in s
                ):
                    out.append(shlex.join([s]))
        elif attr.startswith(("exec", "spawn")):
            found_argv = False
            for arg in node.args:
                if (argv := _eval_argv(arg, bindings)) is not None:
                    if (cmd := _argv_to_command(argv)) is not None:
                        out.append(cmd)
                    found_argv = True
                    break
            if not found_argv:
                strs = [s for a in node.args if (s := _eval_str(a, bindings)) is not None]
                if (
                    len(strs) >= 2
                    and Path(strs[0]).name == Path(strs[1]).name
                    and (cmd := _argv_to_command(strs[1:])) is not None
                ):
                    out.append(cmd)
    return out


def _fallback_embedded_commands(code: str) -> list[str]:
    """Best-effort extraction of embedded shell/env commands for non-Python interpreters
    (Node, Ruby, Perl, PHP) or unparseable snippets."""
    out: list[str] = []
    for m in _FALLBACK_SHELL_CALL.finditer(code):
        if m.group("fn") == "exec":
            before = code[max(0, m.start() - 200) : m.start()]
            if _REGEX_DOT.search(before):
                continue
        out.append(_unquote(m.group("cmd")))
    for m in _FALLBACK_SUBPROC_SHELL.finditer(code):
        out.append(_unquote(m.group("cmd")))
    for pattern in (_FALLBACK_SHELL_LIST, _FALLBACK_SPAWN_SHELL):
        for m in pattern.finditer(code):
            sh = Path(_unquote(m.group("sh"))).name
            flag = _unquote(m.group("flag"))
            if sh in SHELLS and re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", flag):
                out.append(_unquote(m.group("cmd")))
    for m in _FALLBACK_SPAWN_DIRECT.finditer(code):
        prog = _unquote(m.group("prog"))
        if Path(prog).name not in _FALLBACK_DIRECT_PROGS:
            continue
        raw_args = m.group("args") or ""
        argv = [prog] + [_unquote(tok) for tok in re.findall(_QSTR, raw_args)]
        out.append(shlex.join(argv))
    return out


def embedded_commands(prog: str, code: str) -> list[str]:
    """Shell commands launched from inside interpreter ``code``."""
    if prog.startswith("python"):
        parsed = _python_embedded_commands(code)
        if parsed is not None:
            return parsed
    return _fallback_embedded_commands(code)


def read_script(path_str: str, cwd: str | None) -> str:
    """Read a small regular script file (<= MAX_SCRIPT_BYTES), else empty string (fail-open)."""
    try:
        p = Path(path_str)
        if not p.is_absolute():
            p = (Path(cwd) if cwd else Path.cwd()) / p
        st = p.stat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_SCRIPT_BYTES:
            return ""
        with p.open("rb") as fh:
            data = fh.read(MAX_SCRIPT_BYTES + 1)
        if len(data) > MAX_SCRIPT_BYTES:
            return ""
        return data.decode("utf-8", errors="ignore")
    except OSError:
        return ""


_UNPARSED = object()
_PY_HASH_MODULES = frozenset({"hashlib", "hmac", "zlib", "binascii"})
_PY_HASH_METHODS = frozenset(
    {
        "md5",
        "sha1",
        "sha224",
        "sha256",
        "sha384",
        "sha512",
        "sha3_224",
        "sha3_256",
        "sha3_384",
        "sha3_512",
        "blake2b",
        "blake2s",
        "shake_128",
        "shake_256",
        "new",
        "crc32",
        "adler32",
    }
)
_PY_SINK_NAMES = frozenset({"print", "pprint", "pp", "ic", "exit"})
_PY_SINK_ATTRS = frozenset(
    {
        "print",
        "pprint",
        "pp",
        "write",
        "writelines",
        "write_text",
        "write_bytes",
        "dump",
        "info",
        "warning",
        "warn",
        "error",
        "debug",
        "critical",
        "log",
        "echo",
        "displayhook",
        "exit",
    }
)
_PY_MUTATING_METHODS = frozenset({"append", "extend", "insert", "update", "setdefault", "add"})
_PY_ENV_LOOKUP_ATTRS = frozenset({"get", "setdefault", "pop"})
_PY_KEYS_ONLY_BUILTINS = frozenset({"sorted", "list", "set", "tuple"})

# Non-Python (JS/Node, Ruby, Perl, PHP) safe in-place reductions and alias detection
_NP_SAFE_PATTERNS = (
    re.compile(r"\bObject\.keys\(\s*process\.env\s*\)"),
    re.compile(r"\bfor\s*\(\s*(?:(?:const|let|var)\s+)?[A-Za-z_$][\w$]*\s+in\s+process\.env\s*\)"),
    re.compile(r"\bENV\.keys\b"),
    re.compile(r"\bkeys\s+%ENV\b"),
    re.compile(r"\barray_keys\(\s*\$_(?:ENV|SERVER)\s*\)"),
    re.compile(r"""['"][^'"\n]*['"]\s+in\s+process\.env\b"""),
    re.compile(r"\bprocess\.env\.hasOwnProperty\(\s*[^)\n]{0,200}\)"),
    re.compile(r"\bObject\.prototype\.hasOwnProperty\.call\(\s*process\.env\s*,[^)\n]{0,200}\)"),
    re.compile(
        r"""\bBoolean\(\s*process\.env(?:\.[A-Za-z0-9_]+|\[\s*['"][A-Za-z0-9_]+['"]\s*\])\s*\)"""
    ),
    re.compile(r"""!!\s*process\.env(?:\.[A-Za-z0-9_]+|\[\s*['"][A-Za-z0-9_]+['"]\s*\])"""),
    re.compile(
        r"""(?:\(\s*)?process\.env(?:\.[A-Za-z0-9_]+|\[\s*['"][A-Za-z0-9_]+['"]\s*\])"""
        r"""(?:\s*\|\|\s*['"]['"]\s*\))?\??\.length\b"""
    ),
    re.compile(
        r"""\.update\(\s*process\.env(?:\.[A-Za-z0-9_]+|\[\s*['"][A-Za-z0-9_]+['"]\s*\])"""
        r"""(?:\s*\|\|\s*['"]['"]\s*)?\)"""
    ),
)
# Child-process calls whose options object may legitimately pass `env: process.env` / `env: alias`
_JS_SPAWN_CALL = re.compile(r"\b(?:spawn|spawnSync|exec|execSync|execFile|execFileSync|fork)\s*\(")
_JS_ENV_ALIAS = re.compile(
    r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:process\.env\b(?![.\[])|\{\s*\.\.\.\s*process\.env\b[^}\n]{0,200}\}|"
    r"Object\.(?:assign|entries|values|fromEntries)\([^;\n]{0,200}\bprocess\.env\b[^;\n]{0,200}\))"
)
_JS_DESTRUCTURED_ENV_ALIAS = re.compile(
    r"\b(?:const|let|var)\s*\{[^}\n]{0,120}\benv(?:\s*:\s*([A-Za-z_$][\w$]*))?[^}\n]{0,120}\}\s*=\s*process\b"
)
_PY_ENV_ALIAS = re.compile(
    r"\b([A-Za-z_]\w*)\s*=\s*(?:dict\(\s*(?:os\.)?environb?(?:\s*,[^)\n]{0,200})?\)|"
    r"(?:os\.)?environb?(?:\.copy\(\))?)(?![\w.\[])"
)
_JS_DYNAMIC_ENV_INDEX = re.compile(r"""\bprocess\.env\s*\[\s*(?!['"])""")
_JS_PROCESS_INDEX_ENV = re.compile(r"""\bprocess\s*\[\s*['"]env['"]\s*\]""")
_PERL_DYNAMIC_ENV_INDEX = re.compile(r"""\$ENV\s*\{\s*(?!['"][A-Za-z0-9_]+['"]\s*\})""")
_RUBY_DYNAMIC_ENV_INDEX = re.compile(r"""\bENV\s*\[\s*(?!['"][A-Za-z0-9_]+['"]\s*\])""")


def _strip_js_spawn_env(code: str, value_pat: str) -> str:
    """Strip ``env: <value_pat>`` ONLY when it appears inside a child_process spawn/exec call's
    arguments, never inside general object literals or logging calls (F2)."""
    env_re = re.compile(rf"\benv\s*:\s*(?:{value_pat})")
    out: list[str] = []
    pos = 0
    for m in _JS_SPAWN_CALL.finditer(code):
        if m.start() < pos:
            continue
        # Find the matching closing paren of the spawn/exec call
        depth = 1
        i = m.end()
        in_str: str | None = None
        escaped = False
        while i < len(code) and depth > 0:
            ch = code[i]
            if in_str is not None:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == in_str:
                    in_str = None
            elif ch in ("'", '"', "`"):
                in_str = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            i += 1
        out.append(code[pos : m.end()])
        inner = code[m.end() : i]
        out.append(env_re.sub("_env: {}", inner))
        pos = i
    out.append(code[pos:])
    return "".join(out)


def _target_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        out: list[str] = []
        for elt in node.elts:
            out.extend(_target_names(elt))
        return out
    if isinstance(node, ast.Starred):
        return _target_names(node.value)
    return []


def _base_name(node: ast.AST) -> str | None:
    """Return the root identifier for a Name, Subscript, or Attribute chain."""
    cur = node
    while isinstance(cur, (ast.Subscript, ast.Attribute)):
        cur = cur.value
    return cur.id if isinstance(cur, ast.Name) else None


def _const_key(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return node.value
        if isinstance(node.value, bytes):
            return node.value.decode("ascii", errors="ignore")
    return None


def _merge_branch_states(
    branches: list[tuple[dict[str, str], set[str]]],
) -> tuple[dict[str, str], set[str]]:
    """Sound may-taint join across control-flow branches: a name is tainted if tainted in ANY
    branch, and only untainted if untainted in ALL branches."""
    merged_tainted: dict[str, str] = {}
    merged_env_objs: set[str] = set()
    for b_tainted, b_env_objs in branches:
        for name, kind in b_tainted.items():
            if name not in merged_tainted or merged_tainted[name] != "secret":
                merged_tainted[name] = kind
        merged_env_objs |= b_env_objs
    return merged_tainted, merged_env_objs


class _PyEnvAnalyzer:
    """Default-deny AST analyzer for Python whole-env and secret-value output (#5780).

    Tracks references to ``os.environ``/``os.environb`` (and aliases, copies, comprehensions,
    generators, containers, attributes, functions, and loop variables derived from them) and
    refuses when tainted values reach an output or serialization sink, unless only variable names
    are extracted (``.keys()``, ``sorted(os.environ)``, ``for k in os.environ``) or values are
    strictly reduced to length, hash, or presence checks.
    """

    def __init__(self, prog: str) -> None:
        self.prog = prog
        self.os_aliases: set[str] = {"os"}
        self.env_imports: set[str] = set()
        self.getenv_imports: set[str] = set()
        self.hash_modules: set[str] = set(_PY_HASH_MODULES)
        self.hash_funcs: set[str] = set()
        self.hash_vars: set[str] = set()
        self.sink_names: set[str] = set(_PY_SINK_NAMES)
        self.func_return_taint: dict[str, str] = {}
        self.func_sink_params: dict[str, set[int | str]] = {}
        self.reason: str | None = None
        self._active_return_taint: list[str] | None = None

    def _is_os_module_expr(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name) and node.id in self.os_aliases:
            return True
        if isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Name)
                and node.func.id == "__import__"
                and node.args
                and _const_key(node.args[0]) == "os"
            ):
                return True
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "import_module"
                and node.args
                and _const_key(node.args[0]) == "os"
            ):
                return True
        return False

    def _is_env_obj(self, node: ast.AST, env_objs: set[str]) -> bool:
        if isinstance(node, ast.Attribute):
            return self._is_os_module_expr(node.value) and node.attr in ("environ", "environb")
        if isinstance(node, ast.Name):
            return node.id in self.env_imports or node.id in env_objs
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and self._is_os_module_expr(node.args[0])
            and _const_key(node.args[1]) in ("environ", "environb")
        )

    def _is_env_keys_iter(self, node: ast.AST, env_objs: set[str]) -> bool:
        """Whether iterating ``node`` yields only environment variable names (keys)."""
        while (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("sorted", "list", "tuple", "set", "iter", "reversed")
            and len(node.args) == 1
        ):
            node = node.args[0]
        return self._is_env_obj(node, env_objs)

    def _is_env_copy_expr(self, node: ast.AST, env_objs: set[str]) -> bool:
        if self._is_env_obj(node, env_objs):
            return True
        if isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "copy"
                and self._is_env_obj(node.func.value, env_objs)
            ):
                return True
            if (
                isinstance(node.func, ast.Name)
                and node.func.id == "dict"
                and node.args
                and self._is_env_obj(node.args[0], env_objs)
            ):
                return True
        if isinstance(node, ast.Dict):
            return any(
                k is None and self._is_env_obj(v, env_objs) for k, v in zip(node.keys, node.values)
            )
        return False

    def _is_env_items_call(self, node: ast.AST, env_objs: set[str]) -> bool:
        while (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("sorted", "list", "tuple", "iter", "reversed")
            and len(node.args) == 1
        ):
            node = node.args[0]
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "items"
            and self._is_env_obj(node.func.value, env_objs)
        )

    def _is_hash_expr(self, node: ast.AST, depth: int = 0) -> bool:
        if depth > 32:
            return False
        if isinstance(node, ast.Name) and node.id in self.hash_vars:
            return True
        if isinstance(node, ast.Subscript):
            return self._is_hash_expr(node.value, depth + 1)
        if not isinstance(node, ast.Call):
            return False
        if isinstance(node.func, ast.Name) and node.func.id in self.hash_funcs:
            return True
        if isinstance(node.func, ast.Attribute):
            if (
                isinstance(node.func.value, ast.Name)
                and node.func.value.id in self.hash_modules
                and node.func.attr in _PY_HASH_METHODS
            ):
                return True
            if node.func.attr in ("hexdigest", "digest", "copy") and self._is_hash_expr(
                node.func.value, depth + 1
            ):
                return True
        return False

    def _is_safe_reduction_call(
        self,
        call: ast.Call,
        tainted: dict[str, str],
        env_objs: set[str],
        depth: int,
    ) -> bool:
        if self._is_hash_expr(call):
            return True
        if isinstance(call.func, ast.Name):
            if call.func.id in ("len", "bool", "isinstance", "type", "any", "all"):
                return True
            if (
                call.func.id in _PY_KEYS_ONLY_BUILTINS
                and len(call.args) == 1
                and self._is_env_obj(call.args[0], env_objs)
            ):
                key_kw = _kw_arg(call, ("key",))
                if key_kw is None or self._expr_taint(key_kw, tainted, env_objs, depth + 1) is None:
                    return True
        if isinstance(call.func, ast.Attribute):
            if call.func.attr == "keys" and self._is_env_obj(call.func.value, env_objs):
                return True
            if (
                call.func.attr == "join"
                and len(call.args) == 1
                and self._is_env_keys_iter(call.args[0], env_objs)
            ):
                return True
        return False

    def _is_sink_ref(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return node.id in self.sink_names
        if isinstance(node, ast.Attribute):
            return node.attr in _PY_SINK_ATTRS
        return False

    def _is_sink_call(self, call: ast.Call) -> bool:
        return self._is_sink_ref(call.func)

    def _record_taint(self, kind: str) -> None:
        if self.reason is not None:
            return
        if kind == "secret":
            self.reason = f"`{self.prog}` code prints a variable that looks like a secret"
        else:
            self.reason = f"`{self.prog}` code prints values from the whole environment"

    def _record_return_taint(self, kind: str) -> None:
        if self._active_return_taint is not None:
            self._active_return_taint.append(kind)

    def _expr_taint(
        self,
        node: ast.AST,
        tainted: dict[str, str],
        env_objs: set[str],
        depth: int = 0,
    ) -> str | None:
        if depth > 64:
            return None
        if isinstance(node, ast.Constant):
            return None
        if isinstance(node, ast.Name):
            if node.id in tainted:
                return tainted[node.id]
            if node.id in self.env_imports or node.id in env_objs:
                return "whole"
            return None
        if isinstance(node, ast.Compare):
            # Comparisons (in, not in, is None, ==, <, etc.) return a bool, never the env value.
            # Still inspect subexpressions for side-effect sink calls.
            self._check_expr_sinks(node.left, tainted, env_objs, depth + 1)
            for comp in node.comparators:
                self._check_expr_sinks(comp, tainted, env_objs, depth + 1)
            return None
        if isinstance(node, ast.UnaryOp):
            self._check_expr_sinks(node.operand, tainted, env_objs, depth + 1)
            if isinstance(node.op, ast.Not):
                return None
            return self._expr_taint(node.operand, tainted, env_objs, depth + 1)
        if isinstance(node, ast.Subscript):
            if self._is_hash_expr(node.value):
                return None
            if self._is_env_obj(node.value, env_objs):
                key = _const_key(node.slice)
                if key is not None:
                    return "secret" if secret(key) else None
                return "whole"
            return self._expr_taint(node.value, tainted, env_objs, depth + 1) or self._expr_taint(
                node.slice, tainted, env_objs, depth + 1
            )
        if isinstance(node, ast.Attribute):
            if self._is_env_obj(node, env_objs):
                return "whole"
            if isinstance(node.value, ast.Name):
                attr_key = f"{node.value.id}.{node.attr}"
                if attr_key in tainted:
                    return tainted[attr_key]
            if isinstance(node.value, ast.Call) and self._is_safe_reduction_call(
                node.value, tainted, env_objs, depth + 1
            ):
                return None
            return self._expr_taint(node.value, tainted, env_objs, depth + 1)
        if isinstance(node, ast.Call):
            if self._is_env_obj(node, env_objs):
                return "whole"
            if self._is_safe_reduction_call(node, tainted, env_objs, depth + 1):
                return None
            # eval('os.environ') / eval(expr)
            if isinstance(node.func, ast.Name) and node.func.id == "eval" and node.args:
                inner_str = _const_key(node.args[0])
                if inner_str is not None:
                    try:
                        inner_expr = ast.parse(inner_str, mode="eval").body
                    except (SyntaxError, ValueError, MemoryError, RecursionError):
                        return "whole" if CODE_WHOLE.search(inner_str) else None
                    return self._expr_taint(inner_expr, tainted, env_objs, depth + 1)
            # Single-key env lookup: os.environ.get('HOME'), os.getenv('HOME')
            is_env_get = (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in _PY_ENV_LOOKUP_ATTRS
                and self._is_env_obj(node.func.value, env_objs)
            )
            is_getenv = (
                isinstance(node.func, ast.Attribute)
                and self._is_os_module_expr(node.func.value)
                and node.func.attr == "getenv"
            ) or (isinstance(node.func, ast.Name) and node.func.id in self.getenv_imports)
            if is_env_get or is_getenv:
                if not node.args:
                    return "whole"
                key = _const_key(node.args[0])
                if key is not None:
                    if secret(key):
                        return "secret"
                    for extra in node.args[1:]:
                        if t := self._expr_taint(extra, tainted, env_objs, depth + 1):
                            return t
                    for kw in node.keywords:
                        if t := self._expr_taint(kw.value, tainted, env_objs, depth + 1):
                            return t
                    return None
                return "whole"
            # Calls to functions known to return/yield tainted env values
            if isinstance(node.func, ast.Name) and node.func.id in self.func_return_taint:
                return self.func_return_taint[node.func.id]
            # Subprocess calls and wrappers taking env=e do not taint their return value
            attr = _call_attr(node.func)
            is_subproc = attr in ARGV_CALLS or attr in SHELL_CALLS
            if not is_subproc and (t := self._expr_taint(node.func, tainted, env_objs, depth + 1)):
                return t
            for arg in node.args:
                if t := self._expr_taint(arg, tainted, env_objs, depth + 1):
                    return t
            for kw in node.keywords:
                if kw.arg == "env" and attr not in ("dict", "SimpleNamespace", "Namespace"):
                    continue
                if t := self._expr_taint(kw.value, tainted, env_objs, depth + 1):
                    return t
            return None
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            comp_tainted = dict(tainted)
            comp_env_objs = set(env_objs)
            for gen in node.generators:
                self._check_expr_sinks(gen.iter, comp_tainted, comp_env_objs, depth + 1)
                if (
                    self._is_env_items_call(gen.iter, comp_env_objs)
                    and isinstance(gen.target, (ast.Tuple, ast.List))
                    and len(gen.target.elts) == 2
                ):
                    for name in _target_names(gen.target.elts[0]):
                        comp_tainted.pop(name, None)
                        comp_env_objs.discard(name)
                    for name in _target_names(gen.target.elts[1]):
                        comp_tainted[name] = "whole"
                        comp_env_objs.discard(name)
                elif self._is_env_keys_iter(gen.iter, comp_env_objs):
                    # Iterating os.environ directly yields only variable names (keys)
                    for name in _target_names(gen.target):
                        comp_tainted.pop(name, None)
                        comp_env_objs.discard(name)
                else:
                    it_taint = self._expr_taint(gen.iter, comp_tainted, comp_env_objs, depth + 1)
                    for name in _target_names(gen.target):
                        comp_env_objs.discard(name)
                        if it_taint:
                            comp_tainted[name] = it_taint
                        else:
                            comp_tainted.pop(name, None)
                for cond in gen.ifs:
                    self._check_expr_sinks(cond, comp_tainted, comp_env_objs, depth + 1)
            if isinstance(node, ast.DictComp):
                self._check_expr_sinks(node.key, comp_tainted, comp_env_objs, depth + 1)
                self._check_expr_sinks(node.value, comp_tainted, comp_env_objs, depth + 1)
                return self._expr_taint(
                    node.key, comp_tainted, comp_env_objs, depth + 1
                ) or self._expr_taint(node.value, comp_tainted, comp_env_objs, depth + 1)
            self._check_expr_sinks(node.elt, comp_tainted, comp_env_objs, depth + 1)
            return self._expr_taint(node.elt, comp_tainted, comp_env_objs, depth + 1)
        if isinstance(node, ast.IfExp):
            self._check_expr_sinks(node.test, tainted, env_objs, depth + 1)
            return self._expr_taint(node.body, tainted, env_objs, depth + 1) or self._expr_taint(
                node.orelse, tainted, env_objs, depth + 1
            )
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if k is not None and (t := self._expr_taint(k, tainted, env_objs, depth + 1)):
                    return t
                if t := self._expr_taint(v, tainted, env_objs, depth + 1):
                    return t
            return None
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            for elt in node.elts:
                if t := self._expr_taint(elt, tainted, env_objs, depth + 1):
                    return t
            return None
        if isinstance(node, ast.JoinedStr):
            for v in node.values:
                if t := self._expr_taint(v, tainted, env_objs, depth + 1):
                    return t
            return None
        if isinstance(node, ast.FormattedValue):
            return self._expr_taint(node.value, tainted, env_objs, depth + 1)
        if isinstance(node, ast.BinOp):
            return self._expr_taint(node.left, tainted, env_objs, depth + 1) or self._expr_taint(
                node.right, tainted, env_objs, depth + 1
            )
        if isinstance(node, ast.BoolOp):
            for v in node.values:
                if t := self._expr_taint(v, tainted, env_objs, depth + 1):
                    return t
            return None
        if isinstance(node, (ast.Starred, ast.Await, ast.Yield, ast.YieldFrom)):
            if node.value is not None:
                return self._expr_taint(node.value, tainted, env_objs, depth + 1)
            return None
        if isinstance(node, ast.NamedExpr):
            t = self._expr_taint(node.value, tainted, env_objs, depth + 1)
            if isinstance(node.target, ast.Name):
                if t:
                    tainted[node.target.id] = t
                else:
                    tainted.pop(node.target.id, None)
            return t
        return None

    def _check_expr_sinks(
        self,
        node: ast.AST,
        tainted: dict[str, str],
        env_objs: set[str],
        depth: int = 0,
    ) -> None:
        if self.reason is not None or depth > 64:
            return
        if isinstance(node, (ast.Yield, ast.YieldFrom)) and node.value is not None:
            self._check_expr_sinks(node.value, tainted, env_objs, depth + 1)
            if t := self._expr_taint(node.value, tainted, env_objs, depth + 1):
                self._record_return_taint(t)
            return
        if isinstance(node, ast.Call):
            # exec('print(os.environ)')
            if isinstance(node.func, ast.Name) and node.func.id == "exec" and node.args:
                inner_str = _const_key(node.args[0])
                if inner_str is not None:
                    res = _python_check_env(self.prog, inner_str)
                    if isinstance(res, str):
                        self.reason = res
                        return
                    if res is _UNPARSED and (
                        why := _non_python_check_env(self.prog, inner_str, False)
                    ):
                        self.reason = why
                        return
            # map(print, os.environ.items())
            if (
                isinstance(node.func, ast.Name)
                and node.func.id in ("map", "starmap")
                and len(node.args) >= 2
                and self._is_sink_ref(node.args[0])
            ):
                for arg in node.args[1:]:
                    if t := self._expr_taint(arg, tainted, env_objs, depth + 1):
                        self._record_taint(t)
                        return
            # Mutating container methods: out.append(v), d.update(os.environ), etc.
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in _PY_MUTATING_METHODS
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id not in self.hash_vars
            ):
                for arg in node.args:
                    if t := self._expr_taint(arg, tainted, env_objs, depth + 1):
                        tainted[node.func.value.id] = t
                        break
                else:
                    for kw in node.keywords:
                        if t := self._expr_taint(kw.value, tainted, env_objs, depth + 1):
                            tainted[node.func.value.id] = t
                            break
            # Subprocess calls with tainted command/argv (env= kwarg is exempt)
            attr = _call_attr(node.func)
            if attr in ARGV_CALLS or attr in SHELL_CALLS:
                for arg in node.args:
                    if t := self._expr_taint(arg, tainted, env_objs, depth + 1):
                        self._record_taint(t)
                        return
                for kw in node.keywords:
                    if kw.arg == "env":
                        continue
                    if t := self._expr_taint(kw.value, tainted, env_objs, depth + 1):
                        self._record_taint(t)
                        return
            # User-defined function whose parameter reaches a sink
            if isinstance(node.func, ast.Name) and node.func.id in self.func_sink_params:
                sink_params = self.func_sink_params[node.func.id]
                for idx, arg in enumerate(node.args):
                    if idx in sink_params and (
                        t := self._expr_taint(arg, tainted, env_objs, depth + 1)
                    ):
                        self._record_taint(t)
                        return
                for kw in node.keywords:
                    if kw.arg in sink_params and (
                        t := self._expr_taint(kw.value, tainted, env_objs, depth + 1)
                    ):
                        self._record_taint(t)
                        return
            if self._is_sink_call(node):
                for arg in node.args:
                    if t := self._expr_taint(arg, tainted, env_objs, depth + 1):
                        self._record_taint(t)
                        return
                for kw in node.keywords:
                    if t := self._expr_taint(kw.value, tainted, env_objs, depth + 1):
                        self._record_taint(t)
                        return
            self._check_expr_sinks(node.func, tainted, env_objs, depth + 1)
            for arg in node.args:
                self._check_expr_sinks(arg, tainted, env_objs, depth + 1)
            for kw in node.keywords:
                self._check_expr_sinks(kw.value, tainted, env_objs, depth + 1)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            # _expr_taint already checks sinks inside comprehensions with their local scope
            self._expr_taint(node, tainted, env_objs, depth + 1)
            return
        if isinstance(node, ast.NamedExpr):
            self._expr_taint(node, tainted, env_objs, depth + 1)
            self._check_expr_sinks(node.value, tainted, env_objs, depth + 1)
            return
        for child in ast.iter_child_nodes(node):
            self._check_expr_sinks(child, tainted, env_objs, depth + 1)

    def _assign_target(
        self,
        target: ast.AST,
        value: ast.AST,
        is_copy: bool,
        t: str | None,
        tainted: dict[str, str],
        env_objs: set[str],
        depth: int,
    ) -> None:
        if isinstance(target, ast.Subscript):
            # d[k] = v: taint base container `d` if RHS or slice is tainted; do NOT untaint `d`
            # when assigning an untainted value (e.g. `e['A'] = '1'`)
            eff = t or self._expr_taint(target.slice, tainted, env_objs, depth + 1)
            if eff and (base := _base_name(target.value)):
                tainted[base] = eff
            return
        if isinstance(target, ast.Attribute):
            # c.e = v: track attribute taint `c.e`
            if isinstance(target.value, ast.Name):
                attr_key = f"{target.value.id}.{target.attr}"
                if t:
                    tainted[attr_key] = t
                else:
                    tainted.pop(attr_key, None)
            elif t and (base := _base_name(target.value)):
                tainted[base] = t
            return
        is_sink_alias = self._is_sink_ref(value)
        is_hash_var = self._is_hash_expr(value)
        for name in _target_names(target):
            if is_sink_alias:
                self.sink_names.add(name)
            if is_hash_var:
                self.hash_vars.add(name)
            if isinstance(value, ast.Lambda):
                if lt := self._expr_taint(value.body, tainted, env_objs, depth + 1):
                    self.func_return_taint[name] = lt
                else:
                    self.func_return_taint.pop(name, None)
            if is_copy:
                env_objs.add(name)
                tainted[name] = "whole"
            elif t:
                env_objs.discard(name)
                tainted[name] = t
            else:
                env_objs.discard(name)
                tainted.pop(name, None)

    def _analyze_function(
        self,
        stmt: ast.FunctionDef | ast.AsyncFunctionDef,
        tainted: dict[str, str],
        env_objs: set[str],
        depth: int,
    ) -> None:
        body_tainted = dict(tainted)
        body_env_objs = set(env_objs)
        pos_args = list(stmt.args.posonlyargs) + list(stmt.args.args)
        # Bind tainted default arguments to their parameter names
        n_defaults = len(stmt.args.defaults)
        if n_defaults:
            for arg_node, default_node in zip(pos_args[-n_defaults:], stmt.args.defaults):
                self._check_expr_sinks(default_node, tainted, env_objs, depth + 1)
                if self._is_env_copy_expr(default_node, env_objs):
                    body_env_objs.add(arg_node.arg)
                    body_tainted[arg_node.arg] = "whole"
                elif dt := self._expr_taint(default_node, tainted, env_objs, depth + 1):
                    body_tainted[arg_node.arg] = dt
        for arg_node, default_node in zip(stmt.args.kwonlyargs, stmt.args.kw_defaults):
            if default_node is None:
                continue
            self._check_expr_sinks(default_node, tainted, env_objs, depth + 1)
            if self._is_env_copy_expr(default_node, env_objs):
                body_env_objs.add(arg_node.arg)
                body_tainted[arg_node.arg] = "whole"
            elif dt := self._expr_taint(default_node, tainted, env_objs, depth + 1):
                body_tainted[arg_node.arg] = dt

        prev_ret = self._active_return_taint
        ret_taints: list[str] = []
        self._active_return_taint = ret_taints
        try:
            self._walk_stmts(stmt.body, body_tainted, body_env_objs, depth + 1)
        finally:
            self._active_return_taint = prev_ret
        if ret_taints:
            self.func_return_taint[stmt.name] = (
                "secret" if "secret" in ret_taints else ret_taints[0]
            )

        # Probe whether any parameter flows directly to a sink inside the function body
        if self.reason is None:
            all_params: list[tuple[int | None, str]] = [
                (idx, a.arg) for idx, a in enumerate(pos_args)
            ]
            all_params.extend((None, a.arg) for a in stmt.args.kwonlyargs)
            sink_params: set[int | str] = set()
            for idx, pname in all_params[:12]:
                probe_tainted = dict(body_tainted)
                probe_tainted[pname] = "whole"
                probe_env_objs = set(body_env_objs)
                saved_reason = self.reason
                saved_ret = self._active_return_taint
                self._active_return_taint = None
                try:
                    self._walk_stmts(stmt.body, probe_tainted, probe_env_objs, depth + 1)
                    hit = self.reason is not None
                finally:
                    self.reason = saved_reason
                    self._active_return_taint = saved_ret
                if hit:
                    sink_params.add(pname)
                    if idx is not None:
                        sink_params.add(idx)
            if sink_params:
                self.func_sink_params[stmt.name] = sink_params

    def _walk_stmts(
        self,
        stmts: list[ast.stmt],
        tainted: dict[str, str],
        env_objs: set[str],
        depth: int = 0,
    ) -> None:
        if self.reason is not None or depth > 64:
            return
        match_cls = getattr(ast, "Match", None)
        for stmt in stmts:
            if self.reason is not None:
                return
            if isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    if alias.name == "os":
                        self.os_aliases.add(bound)
                    elif alias.name in _PY_HASH_MODULES:
                        self.hash_modules.add(bound)
            elif isinstance(stmt, ast.ImportFrom):
                mod = stmt.module or ""
                for alias in stmt.names:
                    bound = alias.asname or alias.name
                    if mod == "os":
                        if alias.name == "*":
                            self.env_imports.update({"environ", "environb"})
                            self.getenv_imports.add("getenv")
                        elif alias.name in ("environ", "environb"):
                            self.env_imports.add(bound)
                        elif alias.name == "getenv":
                            self.getenv_imports.add(bound)
                    elif mod in _PY_HASH_MODULES:
                        if alias.name in _PY_HASH_METHODS:
                            self.hash_funcs.add(bound)
                    elif mod == "pprint" and alias.name in ("pprint", "pp"):
                        self.sink_names.add(bound)
            elif isinstance(stmt, ast.Assign):
                self._check_expr_sinks(stmt.value, tainted, env_objs, depth + 1)
                is_copy = self._is_env_copy_expr(stmt.value, env_objs)
                t = (
                    "whole"
                    if is_copy
                    else self._expr_taint(stmt.value, tainted, env_objs, depth + 1)
                )
                for target in stmt.targets:
                    self._assign_target(target, stmt.value, is_copy, t, tainted, env_objs, depth)
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                self._check_expr_sinks(stmt.value, tainted, env_objs, depth + 1)
                is_copy = self._is_env_copy_expr(stmt.value, env_objs)
                t = (
                    "whole"
                    if is_copy
                    else self._expr_taint(stmt.value, tainted, env_objs, depth + 1)
                )
                self._assign_target(stmt.target, stmt.value, is_copy, t, tainted, env_objs, depth)
            elif isinstance(stmt, ast.AugAssign):
                self._check_expr_sinks(stmt.value, tainted, env_objs, depth + 1)
                if t := self._expr_taint(stmt.value, tainted, env_objs, depth + 1):
                    if isinstance(stmt.target, ast.Subscript):
                        if base := _base_name(stmt.target.value):
                            tainted[base] = t
                    elif isinstance(stmt.target, ast.Attribute) and isinstance(
                        stmt.target.value, ast.Name
                    ):
                        tainted[f"{stmt.target.value.id}.{stmt.target.attr}"] = t
                    else:
                        for name in _target_names(stmt.target):
                            tainted[name] = t
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                self._check_expr_sinks(stmt.iter, tainted, env_objs, depth + 1)
                if (
                    self._is_env_items_call(stmt.iter, env_objs)
                    and isinstance(stmt.target, (ast.Tuple, ast.List))
                    and len(stmt.target.elts) == 2
                ):
                    for name in _target_names(stmt.target.elts[0]):
                        tainted.pop(name, None)
                        env_objs.discard(name)
                    for name in _target_names(stmt.target.elts[1]):
                        tainted[name] = "whole"
                        env_objs.discard(name)
                elif self._is_env_keys_iter(stmt.iter, env_objs):
                    # Iterating os.environ directly yields only variable names (keys)
                    for name in _target_names(stmt.target):
                        tainted.pop(name, None)
                        env_objs.discard(name)
                else:
                    it_taint = self._expr_taint(stmt.iter, tainted, env_objs, depth + 1)
                    for name in _target_names(stmt.target):
                        env_objs.discard(name)
                        if it_taint:
                            tainted[name] = it_taint
                        else:
                            tainted.pop(name, None)
                self._walk_stmts(stmt.body, tainted, env_objs, depth + 1)
                self._walk_stmts(stmt.orelse, tainted, env_objs, depth + 1)
            elif isinstance(stmt, ast.Expr):
                self._check_expr_sinks(stmt.value, tainted, env_objs, depth + 1)
            elif isinstance(stmt, ast.Raise):
                if stmt.exc is not None:
                    self._check_expr_sinks(stmt.exc, tainted, env_objs, depth + 1)
                    if t := self._expr_taint(stmt.exc, tainted, env_objs, depth + 1):
                        self._record_taint(t)
            elif isinstance(stmt, ast.Assert):
                self._check_expr_sinks(stmt.test, tainted, env_objs, depth + 1)
                if stmt.msg is not None:
                    self._check_expr_sinks(stmt.msg, tainted, env_objs, depth + 1)
                    if t := self._expr_taint(stmt.msg, tainted, env_objs, depth + 1):
                        self._record_taint(t)
            elif isinstance(stmt, ast.If):
                self._check_expr_sinks(stmt.test, tainted, env_objs, depth + 1)
                body_t, body_e = dict(tainted), set(env_objs)
                self._walk_stmts(stmt.body, body_t, body_e, depth + 1)
                else_t, else_e = dict(tainted), set(env_objs)
                self._walk_stmts(stmt.orelse, else_t, else_e, depth + 1)
                merged_t, merged_e = _merge_branch_states([(body_t, body_e), (else_t, else_e)])
                tainted.clear()
                tainted.update(merged_t)
                env_objs.clear()
                env_objs.update(merged_e)
            elif isinstance(stmt, ast.While):
                self._check_expr_sinks(stmt.test, tainted, env_objs, depth + 1)
                self._walk_stmts(stmt.body, tainted, env_objs, depth + 1)
                self._walk_stmts(stmt.orelse, tainted, env_objs, depth + 1)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    self._check_expr_sinks(item.context_expr, tainted, env_objs, depth + 1)
                    if item.optional_vars is not None and (
                        t := self._expr_taint(item.context_expr, tainted, env_objs, depth + 1)
                    ):
                        for name in _target_names(item.optional_vars):
                            tainted[name] = t
                self._walk_stmts(stmt.body, tainted, env_objs, depth + 1)
            elif isinstance(stmt, ast.Try):
                body_t, body_e = dict(tainted), set(env_objs)
                self._walk_stmts(stmt.body, body_t, body_e, depth + 1)
                branches: list[tuple[dict[str, str], set[str]]] = [(body_t, body_e)]
                for handler in stmt.handlers:
                    h_t, h_e = dict(tainted), set(env_objs)
                    self._walk_stmts(handler.body, h_t, h_e, depth + 1)
                    branches.append((h_t, h_e))
                if stmt.orelse:
                    o_t, o_e = dict(body_t), set(body_e)
                    self._walk_stmts(stmt.orelse, o_t, o_e, depth + 1)
                    branches.append((o_t, o_e))
                merged_t, merged_e = _merge_branch_states(branches)
                tainted.clear()
                tainted.update(merged_t)
                env_objs.clear()
                env_objs.update(merged_e)
                self._walk_stmts(stmt.finalbody, tainted, env_objs, depth + 1)
            elif match_cls is not None and isinstance(stmt, match_cls):
                self._check_expr_sinks(stmt.subject, tainted, env_objs, depth + 1)
                branches = []
                for case in stmt.cases:
                    c_t, c_e = dict(tainted), set(env_objs)
                    if case.guard is not None:
                        self._check_expr_sinks(case.guard, c_t, c_e, depth + 1)
                    self._walk_stmts(case.body, c_t, c_e, depth + 1)
                    branches.append((c_t, c_e))
                if branches:
                    merged_t, merged_e = _merge_branch_states(branches)
                    tainted.clear()
                    tainted.update(merged_t)
                    env_objs.clear()
                    env_objs.update(merged_e)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._analyze_function(stmt, tainted, env_objs, depth)
            elif isinstance(stmt, ast.ClassDef):
                self._walk_stmts(stmt.body, dict(tainted), set(env_objs), depth + 1)
            elif isinstance(stmt, ast.Return) and stmt.value is not None:
                self._check_expr_sinks(stmt.value, tainted, env_objs, depth + 1)
                if t := self._expr_taint(stmt.value, tainted, env_objs, depth + 1):
                    self._record_return_taint(t)

    def check(self, tree: ast.Module) -> str | None:
        self._walk_stmts(tree.body, {}, set())
        return self.reason


def _python_check_env(prog: str, code: str) -> object:
    """Analyze Python ``code`` via AST for whole-env or secret-value output.

    Returns a refusal reason string, ``None`` if clean, or ``_UNPARSED`` if ``code`` is not valid
    Python (so the caller falls back to regex checks).
    """
    try:
        tree = ast.parse(textwrap.dedent(code))
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return _UNPARSED
    return _PyEnvAnalyzer(prog).check(tree)


def _non_python_check_env(prog: str, code: str, implicit_print: bool = False) -> str | None:
    """Default-deny check for non-Python snippets (Node/JS, Ruby, Perl, PHP) or unparseable code.

    Only explicit in-place name-only extractions (``Object.keys(process.env)``, ``ENV.keys``),
    presence checks, length/hash reductions, and ``env:`` options inside child_process spawn/exec
    calls are exempted — never a global ``len``/``.length`` or blanket ``env:`` exemption.
    """
    if not (implicit_print or CODE_PRINTS.search(code)):
        return None
    cleaned = code
    for pat in _NP_SAFE_PATTERNS:
        cleaned = pat.sub(" 0 ", cleaned)
    # Strip `env: process.env` / `env: {...process.env}` ONLY inside child_process spawn/exec calls
    cleaned = _strip_js_spawn_env(
        cleaned,
        r"process\.env\b(?![.\[])|\{\s*\.\.\.\s*process\.env\b[^}\n]{0,200}\}",
    )
    # Track JS aliases of process.env (e.g. `const e = {...process.env}` or `const {env} = process`):
    # allow only if every subsequent use is `Object.keys(e)` or `env: e` inside a spawn/exec call.
    js_aliases: list[tuple[int, int, str]] = [
        (m.start(), m.end(), m.group(1)) for m in _JS_ENV_ALIAS.finditer(cleaned)
    ]
    js_aliases.extend(
        (m.start(), m.end(), m.group(1) or "env")
        for m in _JS_DESTRUCTURED_ENV_ALIAS.finditer(cleaned)
    )
    js_aliases.sort(key=lambda item: item[0], reverse=True)
    for start, end, alias in js_aliases:
        after = cleaned[end:]
        after_safe = re.sub(rf"\bObject\.keys\(\s*{re.escape(alias)}\s*\)", "[]", after)
        after_safe = _strip_js_spawn_env(after_safe, rf"{re.escape(alias)}\b")
        if re.search(rf"\b{re.escape(alias)}\b", after_safe):
            return f"`{prog}` code prints values from the whole environment"
        cleaned = cleaned[:start] + cleaned[end:]
    # Same for unparseable Python fallback (e.g. `env = dict(os.environ); env.pop(...); run(env=env)`)
    if prog.startswith("python"):
        for m in reversed(list(_PY_ENV_ALIAS.finditer(cleaned))):
            alias = m.group(1)
            esc = re.escape(alias)
            after = cleaned[m.end() :]
            after_safe = re.sub(rf"\b{esc}\.pop\([^)\n]{{0,200}}\)", "", after)
            after_safe = re.sub(rf"\b{esc}\.keys\(\s*\)", "[]", after_safe)
            after_safe = re.sub(rf"\bsorted\(\s*{esc}\s*\)", "[]", after_safe)
            after_safe = re.sub(rf"\b{esc}\[[^\]\n]{{0,200}}\]\s*=", "_ =", after_safe)
            after_safe = re.sub(rf"\benv\s*=\s*{esc}\b", "_env=None", after_safe)
            if re.search(rf"\b{esc}\b", after_safe):
                return f"`{prog}` code prints values from the whole environment"
            cleaned = cleaned[: m.start()] + cleaned[m.end() :]
    bare = CODE_STRING.sub("''", cleaned)
    if CODE_IMPORT_ENVIRON.search(bare):
        bare = CODE_BARE_ENVIRON.sub("os.environ", CODE_IMPORT_ENVIRON.sub("", bare))
    if (
        CODE_WHOLE.search(bare)
        or _JS_DYNAMIC_ENV_INDEX.search(cleaned)
        or _JS_PROCESS_INDEX_ENV.search(cleaned)
        or _PERL_DYNAMIC_ENV_INDEX.search(cleaned)
        or _RUBY_DYNAMIC_ENV_INDEX.search(cleaned)
    ):
        return f"`{prog}` code prints values from the whole environment"
    named = CODE_NAMED.findall(cleaned) + CODE_GET.findall(cleaned)
    if any(secret(n) for n in named):
        return f"`{prog}` code prints a variable that looks like a secret"
    return None


def _read_script_or_inline(
    path_str: str, cwd: str | None, inline_files: dict[str, str] | None = None
) -> str:
    """Return script text from ``inline_files`` (written earlier in the same command) or disk."""
    if inline_files:
        if path_str in inline_files:
            return inline_files[path_str]
        base = Path(path_str).name
        if base in inline_files:
            return inline_files[base]
    return read_script(path_str, cwd)


def _stdin_sources(
    stdin: str,
    reads: list[str] | tuple[str, ...] = (),
    piped: list[str] | tuple[str, ...] = (),
    cwd: str | None = None,
    inline_files: dict[str, str] | None = None,
) -> list[tuple[str, bool]]:
    sources: list[tuple[str, bool]] = []
    for text in piped:
        if text:
            sources.append((text, False))
    for r in reads:
        if r.startswith("<<<"):
            sources.append((r[3:], False))
        elif text := _read_script_or_inline(r, cwd, inline_files):
            sources.append((text, False))
    bodies = heredoc_bodies(stdin)
    if bodies:
        sources.extend((b, False) for b in bodies)
    elif not sources and stdin:
        sources.append((stdin, False))
    return sources


def _is_code_flag(prog: str, flag: str) -> tuple[bool, bool]:
    """Return ``(takes_code_arg, implicit_print)`` for an interpreter option flag."""
    if flag in CODE_FLAGS:
        return True, (flag in IMPLICIT_PRINT_FLAGS and prog in IMPLICIT_PRINT_INTERPS)
    if flag in PERL_CODE_FLAGS and prog == "perl":
        return True, False
    # Combined short flags: e.g. python3 -Ic, node -pe / -ep, perl -ne / -pe, ruby -pe
    if re.fullmatch(r"-[a-zA-Z]{2,}", flag):
        letters = flag[1:]
        if prog.startswith("python"):
            # Only `-...c` takes inline code in Python (`-I`, `-E`, `-u`, `-B` are boolean flags)
            return letters.endswith("c"), False
        if prog == "perl":
            if letters[-1] in ("e", "E"):
                return True, ("p" in letters)
            return False, False
        if prog in ("node", "nodejs", "ruby"):
            if letters[-1] in ("e", "p") or ("p" in letters and "e" in letters):
                return True, ("p" in letters)
            return False, False
        if letters[-1] in ("c", "e"):
            return True, False
    return False, False


def _interpreter_sources(
    prog: str,
    args: list[str],
    stdin: str,
    cwd: str | None,
    reads: list[str] | tuple[str, ...] = (),
    piped: list[str] | tuple[str, ...] = (),
    inline_files: dict[str, str] | None = None,
) -> list[tuple[str, bool]]:
    """The ``(code, implicit_print)`` snippets an interpreter invocation executes (inline
    ``-c``/``-e``/``-p``/``--eval=``/``--print=``, stdin/heredoc/pipe, or a small readable
    script file)."""
    i = 0
    while i < len(args):
        a = args[i]
        if a == "-r" and prog in MODULE_R_INTERPS:
            i += 2
            continue
        if a.startswith("--eval="):
            return [(a.split("=", 1)[1], False)]
        if a.startswith("--print="):
            return [(a.split("=", 1)[1], prog in IMPLICIT_PRINT_INTERPS)]
        is_code, implicit_print = _is_code_flag(prog, a)
        if is_code:
            rest = args[i + 1 :]
            if not rest:
                return []
            if len(rest) == 1:
                return [(rest[0], implicit_print)]
            return [(rest[0], implicit_print), (" ".join(rest), implicit_print)]
        if a == "-":
            return _stdin_sources(stdin, reads, piped, cwd, inline_files)
        if a == "-m":
            return []
        if a in INTERP_VALUED_FLAGS or (a == "-I" and prog in INTERP_I_VALUED_INTERPS):
            i += 2
            continue
        if a == "--":
            if i + 1 < len(args):
                nxt = args[i + 1]
                if nxt == "-":
                    return _stdin_sources(stdin, reads, piped, cwd, inline_files)
                text = _read_script_or_inline(nxt, cwd, inline_files)
                return [(text, False)] if text else []
            return []
        if a.startswith("-"):
            i += 1
            continue
        text = _read_script_or_inline(a, cwd, inline_files)
        return [(text, False)] if text else []
    return _stdin_sources(stdin, reads, piped, cwd, inline_files)


def check_code(
    prog: str,
    code: str,
    depth: int,
    tainted: frozenset,
    cwd: str | None,
    implicit_print: bool = False,
) -> str | None:
    """Check one interpreter code snippet for direct env dumps, secret prints, or embedded
    shell/subprocess commands."""
    if ENV_RUN.search(code) or CODE_EXEC.search(_JS_REGEX_EXEC.sub("(", code)):
        return f"`{prog}` code reads or dumps the whole environment"
    if prog.startswith("python"):
        py_result = _python_check_env(prog, code)
        if py_result is _UNPARSED:
            if why := _non_python_check_env(prog, code, implicit_print):
                return why
        elif isinstance(py_result, str):
            return py_result
    else:
        if why := _non_python_check_env(prog, code, implicit_print):
            return why
    if depth < SHELL_DEPTH:
        for embedded in embedded_commands(prog, code):
            try:
                why = judge(embedded, depth + 1, tainted, cwd)
            except ValueError:
                why = None
            if why:
                return why
    return None


def judge_words(
    rest: list[str],
    reduced: bool,
    stdin: str = "",
    tainted: frozenset = frozenset(),
    depth: int = 0,
    cwd: str | None = None,
    reads: list[str] | tuple[str, ...] = (),
    piped: list[str] | tuple[str, ...] = (),
    inline_files: dict[str, str] | None = None,
) -> str | None:
    """The refusal for one command (its leading words stripped), else None. ``reduced``: its output
    goes into a hasher or counter; ``stdin``: the whole command line, the code an interpreter with
    no script reads from a here-document."""
    prog, args = Path(rest[0]).name, rest[1:]
    plain = [a for a in args if not a.startswith("-")]
    flags = "".join(a[1:] for a in args if re.fullmatch(r"-[A-Za-z]+", a))
    # a search's first plain word is its pattern, which names no file it reads
    files = plain[1:] if prog in ("grep", "egrep", "fgrep", "rg", "ag", "ack") else args
    if ENV_RUN.search(" ".join(files)) and prog in READERS and not reduced:
        quiet = prog in ("grep", "egrep", "fgrep", "rg") and any(
            a in QUIET_GREP or re.fullmatch(r"-[a-zA-Z]*[qc][a-zA-Z]*", a) for a in args
        )
        if not quiet:
            return "it reads a process's whole environment (/proc/<pid>/environ)"
    if prog in ("awk", "gawk") and not reduced:
        program = " ".join(args)
        if AWK_ENV.search(program):
            return f"`{prog}` prints the whole environment (ENVIRON)"
        if any(secret(n) for n in AWK_NAMED.findall(program)):
            return f"`{prog}` prints ENVIRON of a variable that looks like a secret"
    if prog == "printenv":
        if reduced:
            return None
        named = [a for a in plain]
        if not named:
            return "`printenv` with no variable named prints the whole environment"
        if bad := [n for n in named if secret(n)]:
            return f"`printenv {bad[0]}` prints a secret's value"
        return None
    if prog in ("set",) and not args:
        return None if reduced else "`set` with no argument prints every variable and function"
    if prog == "export" and (not args or "p" in flags and not plain):
        return None if reduced else "`export -p` prints every exported variable"
    if prog in ("declare", "typeset"):
        dump = not plain and ("p" in flags or "x" in flags or not args)
        if dump:
            return None if reduced else f"`{prog}` with no variable named prints every variable"
        if "p" in flags and (bad := [n for n in plain if secret(n)]) and not reduced:
            return f"`{prog} -p {bad[0]}` prints a secret's value"
    if prog == "env" and not plain and not any("=" in a for a in args):
        return None if reduced else "`env` with no command prints the whole environment"
    if prog in PRINTERS and not reduced and (bad := names_used(args, tainted)):
        return f"`{prog}` prints ${bad[0]}, which looks like a secret"
    if (
        prog == "curl"
        and any(CURL_VERBOSE.fullmatch(a) for a in args)
        and names_used(args, tainted)
    ):
        return "`curl` in verbose or trace mode prints the request headers, a secret included"
    if INTERPRETERS.match(prog) and not reduced:
        for code, implicit_print in _interpreter_sources(
            prog, args, stdin, cwd, reads, piped, inline_files
        ):
            if why := check_code(prog, code, depth, tainted, cwd, implicit_print):
                return why
    return None


def unwrap(rest: list[str]) -> list[str]:
    """``rest`` without leading wrappers ``strip_leading`` does not know (``nice``, ``busybox``,
    ``stdbuf``, ``uv run``, path-qualified ``/usr/bin/timeout`` / ``/usr/bin/env``), with their
    options."""
    while rest:
        head = Path(rest[0]).name
        if head == "uv" and len(rest) >= 2 and rest[1] == "run":
            i = 2
            while i < len(rest):
                tok = rest[i]
                if tok == "--":
                    i += 1
                    break
                if tok in UV_RUN_VALUED_FLAGS:
                    i += 2
                elif tok.startswith("-"):
                    i += 1
                else:
                    break
            inner = rest[i:]
            if not inner:
                return []
            if inner[0].endswith(".py"):
                rest = ["python3", *inner]
            else:
                rest = inner
            continue
        if head in EXTRA_WRAPPERS:
            valued = EXTRA_WRAPPER_VALUED.get(head, ())
            i = 1
            while i < len(rest):
                if rest[i] == "--":
                    i += 1
                    break
                if rest[i] in valued:
                    i += 2
                elif rest[i].startswith("-") or rest[i].isdigit():
                    i += 1
                else:
                    break
            rest = rest[i:]
            continue
        if head in STRIP_LEADING_WRAPPERS or ASSIGN_VALUE.fullmatch(rest[0]):
            candidate = [head, *rest[1:]] if head in STRIP_LEADING_WRAPPERS else rest
            stripped, _, _ = strip_leading(candidate, None)
            if not stripped:
                return ["env"] if head == "env" else []
            rest = stripped
            continue
        break
    return rest


def find_commands(rest: list[str]) -> list[str]:
    """The command lines a ``find`` runs with ``-exec``, ``-execdir``, ``-ok`` or ``-okdir``
    (up to ``;`` or ``+``, without the ``{}`` placeholder)."""
    found: list[str] = []
    i = 0
    while i < len(rest):
        if rest[i] in FIND_EXEC:
            j = i + 1
            while j < len(rest) and rest[j] not in (";", "+", "\\;"):
                j += 1
            if inner := [w for w in rest[i + 1 : j] if w != "{}"]:
                found.append(shlex.join(inner))
            i = j
        i += 1
    return found


def taint(words: list[str], tainted: frozenset) -> frozenset:
    """``tainted`` plus every name ``words`` assign from a secret variable (``x=$GITHUB_TOKEN``,
    also after ``export``, ``declare``, ``local`` or ``readonly``); a name assigned from
    anything else is no longer tainted."""
    out = set(tainted)
    for word in words:
        m = ASSIGN_VALUE.fullmatch(word)
        if m and names_used([m.group(2)], tainted):
            out.add(m.group(1))
        elif m:  # a plain reassignment clears the name
            out.discard(m.group(1))
    return frozenset(out)


def heredoc_bodies(command: str) -> list[str]:
    """The bodies of ``command``'s here-documents (what ``drop_heredocs`` removes)."""
    bodies: list[str] = []
    ending: str | None = None
    for line in command.split("\n"):
        if ending is not None:
            if line.strip() == ending:
                ending = None
            else:
                bodies[-1] += line + "\n"
            continue
        if found := HEREDOC.search(line.replace("<<<", "   ")):
            ending = found.group(2)
            bodies.append("")
    return bodies


_HEREDOC_WRITE_FILE = re.compile(
    r"""(?:>>?\s*|\btee(?:\s+-[a-zA-Z]+)*\s+)(?:'([^'\n]+)'|"([^"\n]+)"|([^\s;&|<>]+))"""
)


def inline_heredoc_files(command: str) -> dict[str, str]:
    """Map filenames written via a heredoc in ``command`` (e.g. ``cat > new.py <<'EOF'``) to
    their heredoc body so a subsequent ``python3 new.py`` in the same command is inspected (F7)."""
    files: dict[str, str] = {}
    ending: str | None = None
    cur_targets: list[str] = []
    cur_lines: list[str] = []
    for line in command.split("\n"):
        if ending is not None:
            if line.strip() == ending:
                body = "".join(cur_lines)
                for target in cur_targets:
                    files[target] = body
                    files[Path(target).name] = body
                ending = None
                cur_targets = []
                cur_lines = []
            else:
                cur_lines.append(line + "\n")
            continue
        cleaned_line = line.replace("<<<", "   ")
        if found := HEREDOC.search(cleaned_line):
            ending = found.group(2)
            cur_lines = []
            # Remove the `<<DELIM` part before scanning for `> file` or `tee file`
            without_hd = cleaned_line[: found.start()] + " " + cleaned_line[found.end() :]
            cur_targets = [
                m.group(1) or m.group(2) or m.group(3)
                for m in _HEREDOC_WRITE_FILE.finditer(without_hd)
            ]
    return files


def _piped_stdin_sources(
    items: list, i: int, cwd: str | None, inline_files: dict[str, str] | None = None
) -> list[str]:
    """Code piped into ``items[i]`` from ``echo '...' | ...`` or ``cat file | ...`` (F7)."""
    if not i or items[i - 1][1] not in ("|", "|&"):
        return []
    before, _, _ = strip_leading(items[i - 1][0], None)
    before = unwrap(before)
    if not before:
        return []
    prog = Path(before[0]).name
    if prog in PRINTERS:
        # Strip leading echo flags (-n, -e, -E)
        args = before[1:]
        while args and re.fullmatch(r"-[neE]+", args[0]):
            args = args[1:]
        return [" ".join(args)] if args else []
    if prog in ("cat", "head", "tail"):
        out: list[str] = []
        for a in before[1:]:
            if a.startswith("-"):
                continue
            if text := _read_script_or_inline(a, cwd, inline_files):
                out.append(text)
        return out
    return []


def _shell_script_arg(rest: list[str]) -> str | None:
    """First script path argument of a shell invocation (e.g. ``bash -e dump.sh``), else None."""
    if not rest or Path(rest[0]).name not in SHELLS or shell_string(rest) is not None:
        return None
    i = 1
    while i < len(rest):
        a = rest[i]
        if a == "--":
            return rest[i + 1] if i + 1 < len(rest) else None
        if a in ("-o", "+o"):
            i += 2
            continue
        if a.startswith(("-", "+")):
            i += 1
            continue
        return a
    return None


def stdin_shell(rest: list[str]) -> bool:
    """Whether ``rest`` is a shell that reads its commands from stdin (no ``-c``, no script)."""
    return (
        Path(rest[0]).name in SHELLS
        and shell_string(rest) is None
        and not [a for a in rest[1:] if not a.startswith("-")]
    )


def judge_stdin_shell(
    items: list,
    i: int,
    reads: list[str],
    command: str,
    depth: int,
    tainted: frozenset,
    cwd: str | None = None,
) -> str | None:
    """The refusal for a shell at ``items[i]`` that runs what is fed to it: a here-string, a
    here-document or the echo before a pipe."""
    if depth >= SHELL_DEPTH:
        return None
    fed = [r[3:] for r in reads if r.startswith("<<<")]
    fed += heredoc_bodies(command)
    if i and items[i - 1][1] in ("|", "|&"):
        before, _, _ = strip_leading(items[i - 1][0], None)
        if before and Path(before[0]).name in PRINTERS | {"cat"}:
            fed.append(" ".join(before[1:]))
    for text in fed:
        if why := judge(text, depth + 1, tainted, cwd):
            return why
    return None


def judge(
    command: str,
    depth: int = 0,
    tainted: frozenset = frozenset(),
    cwd: str | None = None,
) -> str | None:
    """The reason ``command`` is refused, else None. ``tainted``: names assigned from a secret
    variable by an outer command line."""
    items = pipelines(command)
    inline_files = inline_heredoc_files(command)
    cur_path: Path | None = Path(cwd) if cwd else Path.cwd()
    for i, (words, _sep, reads) in enumerate(items):
        # a segment whose output a later segment of its pipeline reduces to a length or a digest
        j, reduced = i, False
        while j < len(items) and items[j][1] in ("|", "|&"):
            j += 1
            reduced = reduced or reduces(items[j][0])
        if not reduced and any(ENV_RUN.search(r) for r in reads):
            return "it reads a process's whole environment (/proc/<pid>/environ)"
        rest, _, cur_path = strip_leading(words, cur_path)
        cur_cwd = str(cur_path) if cur_path is not None else cwd
        prefix = words[: len(words) - len(rest)]
        tainted = taint(prefix, tainted)
        rest = unwrap(rest)
        if rest and Path(rest[0]).name in ("export", "declare", "typeset", "local", "readonly"):
            tainted = taint(rest[1:], tainted)
        if rest and Path(rest[0]).name == "unset":
            tainted = tainted - set(rest[1:])
        if not rest:
            if any(Path(w).name == "env" for w in prefix) and not reduced:
                return "`env` with no command prints the whole environment"
            continue
        if Path(rest[0]).name == "eval":
            if depth < SHELL_DEPTH and (
                why := judge(" ".join(rest[1:]), depth + 1, tainted, cur_cwd)
            ):
                return why
            continue
        if (inner := shell_string(rest)) is not None:
            if depth < SHELL_DEPTH and (why := judge(inner, depth + 1, tainted, cur_cwd)):
                return why
            continue
        if stdin_shell(rest) and not reduced:
            if why := judge_stdin_shell(items, i, reads, command, depth, tainted, cur_cwd):
                return why
            continue
        if (
            (sh_script := _shell_script_arg(rest)) is not None
            and not reduced
            and depth < SHELL_DEPTH
        ):
            if (script_text := _read_script_or_inline(sh_script, cur_cwd, inline_files)) and (
                why := judge(script_text, depth + 1, tainted, cur_cwd)
            ):
                return why
            continue
        if Path(rest[0]).name == "find" and not reduced and depth < SHELL_DEPTH:
            for found in find_commands(rest):
                if why := judge(found, depth + 1, tainted, cur_cwd):
                    return why
        fed = [r[3:] for r in reads if r.startswith("<<<")]
        if fed and not reduced and Path(rest[0]).name in READERS and names_used(fed, tainted):
            return f"`{Path(rest[0]).name}` prints ${names_used(fed, tainted)[0]}, which looks like a secret"
        piped = _piped_stdin_sources(items, i, cur_cwd, inline_files)
        if why := judge_words(
            rest, reduced, command, tainted, depth, cur_cwd, reads, piped, inline_files
        ):
            return why
    return None


def verdict(payload: dict) -> tuple[int, str]:
    """The hook's exit code and its stderr line for one tool call."""
    if payload.get("tool_name") not in (None, "Bash"):
        return 0, ""
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or not command.strip():
        return 0, ""
    raw_cwd = payload.get("cwd")
    cwd = raw_cwd if isinstance(raw_cwd, str) and raw_cwd else None
    why = judge(command, cwd=cwd)
    if why is None:
        return 0, ""
    return 2, f"secret_env_guard: refused, {why}. {HOW}"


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
