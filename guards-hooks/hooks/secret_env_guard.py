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
# Baseline regexes from `main` for `_main_floor_check_code`:
CODE_REDUCED = re.compile(
    r"\blen\(|hashlib|\bsha\d+|\bmd5\b|\bbool\(|\bis\s+(?:not\s+)?None\b|[!=]=\s*None\b"
    r"|(?:['\"]\s*(?:not\s+)?|\bnot\s+)in\s+(?:(?:os\.)?environb?|process\.env)\b|\.length\b|\bhasOwnProperty\b"
)
CODE_ASSIGNED = re.compile(
    r"(?:=|\*\*|\.\.\.)\s*(?:dict\(\s*)?(?:(?:os\.)?environb?|process\.env)(?:\.copy\(\))?"
)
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
    r"|(?<![\w$])%ENV\b|\bENV\.(?:to_h|to_hash|each|inspect|to_a|map|values|values_at|select|filter|reject)\b"
    r"|\bENV(?![\w\[.])|\$_ENV\b|\$_SERVER\b|\bgetenv\(\)"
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
    text = re.sub(r"\\\r?\n", "", drop_heredocs(command))
    text = re.sub(r"`([^`]*)`", r" ( \1 ) ", text)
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
_PY_SINK_NAMES = frozenset({"print", "pprint", "pp", "ic", "exit", "secho", "echo"})
_PY_SINK_ATTRS = frozenset(
    {
        "print",
        "pprint",
        "pp",
        "write",
        "writelines",
        "write_text",
        "write_bytes",
        "writerow",
        "writerows",
        "dump",
        "info",
        "warning",
        "warn",
        "error",
        "debug",
        "critical",
        "log",
        "echo",
        "secho",
        "displayhook",
        "exit",
    }
)
_PY_MUTATING_METHODS = frozenset({"append", "extend", "insert", "update", "setdefault", "add"})
_PY_ENV_LOOKUP_ATTRS = frozenset({"get", "setdefault", "pop"})
_PY_KEYS_ONLY_BUILTINS = frozenset({"sorted", "list", "set", "tuple"})

_JS_ENV_KEY_ACCESS = r"""(?:\.[A-Za-z0-9_]+|\[\s*(?:['"][A-Za-z0-9_]+['"]|[A-Za-z_$][\w$]*)\s*\])"""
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
    re.compile(rf"\bBoolean\(\s*process\.env{_JS_ENV_KEY_ACCESS}\s*\)"),
    re.compile(rf"!!\s*process\.env{_JS_ENV_KEY_ACCESS}"),
    re.compile(
        rf"""(?:\(\s*)?process\.env{_JS_ENV_KEY_ACCESS}"""
        r"""(?:\s*\|\|\s*['"]['"]\s*\))?\??\.length\b"""
    ),
    re.compile(
        rf"""\.update\(\s*process\.env{_JS_ENV_KEY_ACCESS}"""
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
_JS_IMPORT_ENV_ALIAS = re.compile(
    r"""\bimport\s*\{[^}\n]{0,120}\benv(?:\s+as\s+([A-Za-z_$][\w$]*))?[^}\n]{0,120}\}\s*from\s*['"](?:node:)?process['"]"""
)
_PY_ENV_ALIAS = re.compile(
    r"\b([A-Za-z_]\w*)\s*=\s*(?:dict\(\s*(?:os\.)?environb?(?:\s*,[^)\n]{0,200})?\)|"
    r"(?:os\.)?environb?(?:\.copy\(\))?)(?![\w.\[])"
)
_JS_DYNAMIC_ENV_INDEX = re.compile(r"""\bprocess\.env\s*\[\s*(?!['"])""")
_JS_PROCESS_INDEX_ENV = re.compile(r"""\bprocess\s*\[\s*['"]env['"]\s*\]""")
_PERL_DYNAMIC_ENV_INDEX = re.compile(r"""\$ENV\s*\{\s*(?!['"][A-Za-z0-9_]+['"]\s*\})""")
_RUBY_DYNAMIC_ENV_INDEX = re.compile(r"""\bENV\s*\[\s*(?!['"][A-Za-z0-9_]+['"]\s*\])""")
_RUBY_DYNAMIC_ENV_FETCH = re.compile(r"""\bENV\.(?:fetch|dig)\s*\(\s*(?!['"][A-Za-z0-9_]+['"])""")
_PHP_DYNAMIC_GETENV = re.compile(r"\bgetenv\s*\(\s*\$")


def _strip_js_spawn_env(code: str, value_pat: str) -> str:
    """Strip ``env: <value_pat>`` ONLY when it appears at top-level argument depth inside a
    child_process spawn/exec call's options object, never inside nested callbacks (``H05``),
    regex ``/x/.exec(...)`` calls (``H06``), or general logging calls (``F2``)."""
    env_re = re.compile(rf"\benv\s*:\s*(?:{value_pat})")
    out: list[str] = []
    pos = 0
    for m in _JS_SPAWN_CALL.finditer(code):
        if m.start() < pos:
            continue
        # Skip RegExp `/.../.exec(...)` calls
        if m.group(0).startswith("exec"):
            before = code[max(0, m.start() - 200) : m.start()]
            if _REGEX_DOT.search(before):
                continue
        # Scan inside the spawn/exec call, tracking paren depth so we ONLY strip `env: ...`
        # at depth == 1 (the spawn/exec argument list), NOT inside nested `console.log(...)`
        # or arrow-function callback bodies.
        depth = 1
        i = m.end()
        in_str: str | None = None
        escaped = False
        top_chunks: list[tuple[int, int, bool]] = []
        chunk_start = i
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
                if depth == 1:
                    top_chunks.append((chunk_start, i, True))
                    chunk_start = i
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 1:
                    top_chunks.append((chunk_start, i + 1, False))
                    chunk_start = i + 1
                elif depth == 0:
                    top_chunks.append((chunk_start, i + 1, True))
            i += 1
        if depth > 0:
            top_chunks.append((chunk_start, i, depth == 1))
        out.append(code[pos : m.end()])
        for cs, ce, is_top in top_chunks:
            seg = code[cs:ce]
            out.append(env_re.sub("_env: {}", seg) if is_top else seg)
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


_PY_TRY_TYPES = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
# Allowlist of process-spawning callees whose `env=` kwarg legitimately sets a child's
# environment (replacing the old denylist that trusted arbitrary methods/lambdas/renderers, F23).
_PY_POSITIONAL_ENV_SPAWN_CALLEES = frozenset(
    {
        "execve",
        "execvpe",
        "spawnve",
        "spawnvpe",
        "posix_spawn",
        "posix_spawnp",
    }
)
_PY_PROCESS_SPAWN_CALLEES = frozenset(ARGV_CALLS | SHELL_CALLS | _PY_POSITIONAL_ENV_SPAWN_CALLEES)
# Pure builtins and methods that never produce output when evaluated inside a reduction
# (`len(...)`, `any(...)`, `if ...`, comprehension conditions, `assert ...`, F21).
_PY_PURE_REDUCTION_BUILTINS = frozenset(
    {
        "len",
        "bool",
        "isinstance",
        "issubclass",
        "type",
        "any",
        "all",
        "str",
        "bytes",
        "bytearray",
        "int",
        "float",
        "complex",
        "hash",
        "list",
        "tuple",
        "set",
        "frozenset",
        "dict",
        "sorted",
        "reversed",
        "enumerate",
        "zip",
        "min",
        "max",
        "sum",
        "abs",
        "round",
        "ord",
        "chr",
        "id",
        "repr",
        "ascii",
        "bin",
        "hex",
        "oct",
    }
)
_PY_PURE_REDUCTION_ATTRS = frozenset(
    {
        "encode",
        "decode",
        "strip",
        "lstrip",
        "rstrip",
        "lower",
        "upper",
        "startswith",
        "endswith",
        "split",
        "rsplit",
        "splitlines",
        "replace",
        "count",
        "find",
        "rfind",
        "index",
        "rindex",
        "isdigit",
        "isalpha",
        "isalnum",
        "isspace",
        "isupper",
        "islower",
        "isascii",
        "keys",
        "values",
        "items",
        "get",
        "copy",
        "hexdigest",
        "digest",
    }
)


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


def _const_str_seq(node: ast.AST, const_strings: dict[str, str]) -> tuple[str, ...] | None:
    """Return a tuple of constant strings if ``node`` is a literal tuple/list/set of strings."""
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)) and node.elts:
        items: list[str] = []
        for elt in node.elts:
            s = _const_key(elt)
            if s is None and isinstance(elt, ast.Name) and elt.id in const_strings:
                s = const_strings[elt.id]
            if s is None:
                return None
            items.append(s)
        return tuple(items)
    return None


def _declared_nonlocal_or_global(stmts: list[ast.stmt]) -> set[str]:
    """Names declared ``global`` or ``nonlocal`` directly in a function body."""
    names: set[str] = set()
    stack = list(stmts)
    while stack:
        st = stack.pop()
        if isinstance(st, (ast.Global, ast.Nonlocal)):
            names.update(st.names)
        elif not isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for child in ast.iter_child_nodes(st):
                if isinstance(child, ast.stmt):
                    stack.append(child)
    return names


def _declared_global(stmts: list[ast.stmt]) -> set[str]:
    """Names declared ``global`` directly in a function body."""
    names: set[str] = set()
    stack = list(stmts)
    while stack:
        st = stack.pop()
        if isinstance(st, ast.Global):
            names.update(st.names)
        elif not isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for child in ast.iter_child_nodes(st):
                if isinstance(child, ast.stmt):
                    stack.append(child)
    return names


class _PyEnvAnalyzer:
    """Default-deny AST analyzer for Python whole-env and secret-value output (#5780).

    Uses two complementary checks:
    1. **Whole-environment default-deny (refuse-unless-proven-safe):** Once code references
       ``os.environ`` / ``os.environb`` (or aliases/copies of it), every use must be proven safe:
       key-only iteration/extraction, length/bool/presence/hash reduction, single-key non-env-key
       lookup, local env-copy construction passed to ``env=`` on a subprocess/helper, or passing
       to a local top-level helper whose uses of that parameter are themselves proven safe.
       Anything else (unknown sinks, helper methods, class/instance attributes, globals, container
       mutation with raw env values, ``**os.environ``, etc.) is refused.
    2. **Named-secret taint tracking (two-pass):** Tracks values from ``os.environ['SECRET']`` /
       ``os.getenv('SECRET')`` (including forward calls like ``main()`` above ``tok()``) to output
       sinks and printing subprocesses, while allowing non-printing uses like HTTP headers or
       non-verbose ``curl``.
    """

    def __init__(self, prog: str, code: str = "") -> None:
        self.prog = prog
        self.code = code
        self.os_aliases: set[str] = {"os"}
        self.env_imports: set[str] = set()
        self.getenv_imports: set[str] = set()
        self.hash_modules: set[str] = set(_PY_HASH_MODULES)
        self.hash_funcs: set[str] = set()
        self.hash_vars: set[str] = set()
        self.sink_names: set[str] = set(_PY_SINK_NAMES)
        self.const_strings: dict[str, str] = {}
        self.const_str_iters: dict[str, tuple[str, ...]] = {}
        self.top_funcs: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
        self.env_builder_funcs: set[str] = set()
        self.module_env_objs: set[str] = set()
        self.reads_env_names: bool = False
        self._func_env_cache: dict[tuple[str, frozenset[str]], tuple[bool, bool]] = {}
        self._checking_funcs: set[tuple[str, frozenset[str]]] = set()
        self.func_return_taint: dict[str, str] = {}
        self.method_return_taint: set[str] = set()
        self.func_sink_params: dict[str, set[int | str]] = {}
        self.global_tainted: set[str] = set()
        self.attr_tainted: set[str] = set()
        self._current_globals: set[str] = set()
        self._in_class: bool = False
        self.reason: str | None = None
        self._active_return_taint: list[str] | None = None

    def _prescan(self, tree: ast.Module) -> None:
        """Collect imports, module-level string constants, hash vars, and top-level functions."""
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    if alias.name == "os":
                        self.os_aliases.add(bound)
                    elif alias.name in _PY_HASH_MODULES:
                        self.hash_modules.add(bound)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if mod == "os":
                        if alias.name == "*":
                            self.env_imports.update({"environ", "environb"})
                            self.getenv_imports.add("getenv")
                        elif alias.name in ("environ", "environb"):
                            self.env_imports.add(bound)
                        elif alias.name == "getenv":
                            self.getenv_imports.add(bound)
                    elif mod in _PY_HASH_MODULES and alias.name in _PY_HASH_METHODS:
                        self.hash_funcs.add(bound)
                    elif mod == "pprint" and alias.name in ("pprint", "pp"):
                        self.sink_names.add(bound)
        for stmt in tree.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.top_funcs[stmt.name] = stmt
            elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                if isinstance(stmt.targets[0], ast.Name):
                    name = stmt.targets[0].id
                    if (s := _const_key(stmt.value)) is not None:
                        self.const_strings[name] = s
                    elif (seq := _const_str_seq(stmt.value, self.const_strings)) is not None:
                        self.const_str_iters[name] = seq
            elif (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and stmt.value is not None
            ):
                name = stmt.target.id
                if (s := _const_key(stmt.value)) is not None:
                    self.const_strings[name] = s
                elif (seq := _const_str_seq(stmt.value, self.const_strings)) is not None:
                    self.const_str_iters[name] = seq

    def _collect_module_env_objs(self, tree: ast.Module) -> None:
        """Collect all module-level names bound to ``os.environ`` or a copy/alias of it (F20).

        Runs two fixed-point passes over module-level statements (descending into control-flow
        blocks, not into functions or classes) so functions and methods defined anywhere in the
        file—even above the assignment—see module-level env copies.
        """
        found: set[str] = set()

        def _walk_mod_stmts(stmts: list[ast.stmt]) -> None:
            for st in stmts:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if isinstance(st, ast.Assign):
                    for target in st.targets:
                        if isinstance(target, ast.Name) and self._is_env_copy_expr(st.value, found):
                            found.add(target.id)
                        elif (
                            isinstance(target, (ast.Tuple, ast.List))
                            and isinstance(st.value, (ast.Tuple, ast.List))
                            and len(target.elts) == len(st.value.elts)
                        ):
                            for te, ve in zip(target.elts, st.value.elts):
                                if isinstance(te, ast.Name) and self._is_env_copy_expr(ve, found):
                                    found.add(te.id)
                elif (
                    isinstance(st, ast.AnnAssign)
                    and isinstance(st.target, ast.Name)
                    and st.value is not None
                    and self._is_env_copy_expr(st.value, found)
                ):
                    found.add(st.target.id)
                for child in ast.iter_child_nodes(st):
                    if (
                        isinstance(child, ast.NamedExpr)
                        and isinstance(child.target, ast.Name)
                        and self._is_env_copy_expr(child.value, found)
                    ):
                        found.add(child.target.id)
                for field in ("body", "orelse", "finalbody"):
                    sub = getattr(st, field, None)
                    if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                        _walk_mod_stmts(sub)
                if isinstance(st, _PY_TRY_TYPES):
                    for h in st.handlers:
                        _walk_mod_stmts(h.body)
                if hasattr(ast, "Match") and isinstance(st, ast.Match):
                    for c in st.cases:
                        _walk_mod_stmts(c.body)

        for _ in range(2):
            _walk_mod_stmts(tree.body)
        self.module_env_objs = found

    def _detect_reads_env_names(self, tree: ast.Module) -> bool:
        """Return True if ``tree`` reads/iterates environment variable names anywhere (F19)."""
        all_env = set(self.module_env_objs)
        for node in ast.walk(tree):
            if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
                if self._is_env_keys_iter(node.iter, all_env) or self._is_env_enumerate(
                    node.iter, all_env
                ):
                    return True
            elif isinstance(node, ast.Call):
                if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr == "keys"
                    and self._is_env_obj(node.func.value, all_env)
                ):
                    return True
                if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr == "join"
                    and len(node.args) == 1
                    and self._is_env_keys_iter(node.args[0], all_env)
                ):
                    return True
                if (
                    isinstance(node.func, ast.Name)
                    and node.func.id
                    in ("sorted", "list", "set", "tuple", "iter", "reversed", "enumerate")
                    and node.args
                    and (
                        self._is_env_obj(node.args[0], all_env)
                        or self._is_env_keys_iter(node.args[0], all_env)
                    )
                ):
                    return True
        return False

    def _has_output_capability(self, tree: ast.Module) -> bool:
        """Return True if ``tree`` contains any output-capable construct (F24)."""
        if self.code and CODE_PRINTS.search(self.code):
            return True
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise):
                return True
            if isinstance(node, ast.Assert) and node.msg is not None:
                return True
            if isinstance(node, ast.Call):
                if self._is_sink_ref(node.func):
                    return True
                if self._is_printing_subprocess_call(node):
                    return True
                attr = _call_attr(node.func)
                if attr in (
                    "eval",
                    "exec",
                    "open",
                    "dumps",
                    "pformat",
                    "format_map",
                    "render",
                    "send",
                    "post",
                    "put",
                    "patch",
                    "request",
                    "urlopen",
                    "system",
                    "popen",
                ):
                    return True
        return False

    def _subtree_mentions_env(
        self,
        node: ast.AST,
        env_objs: set[str],
        env_key_vars: set[str],
        env_val_vars: set[str],
    ) -> bool:
        """Conservative check used when recursion depth limit is hit (F25)."""
        for sub in ast.walk(node):
            if isinstance(sub, ast.Name) and (sub.id in env_val_vars or sub.id in env_key_vars):
                return True
            if self._is_env_obj(sub, env_objs):
                return True
        return False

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
            if node.func.id == "sorted" and _kw_arg(node, ("key",)) is not None:
                return False
            node = node.args[0]
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "keys"
            and not node.args
            and self._is_env_obj(node.func.value, env_objs)
        ):
            return True
        return self._is_env_obj(node, env_objs)

    def _is_env_enumerate(self, node: ast.AST, env_objs: set[str]) -> bool:
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "enumerate"
            and bool(node.args)
            and self._is_env_keys_iter(node.args[0], env_objs)
        )

    def _is_env_items_call(self, node: ast.AST, env_objs: set[str]) -> bool:
        while (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("sorted", "list", "tuple", "iter", "reversed")
            and len(node.args) == 1
        ):
            if node.func.id == "sorted" and _kw_arg(node, ("key",)) is not None:
                return False
            node = node.args[0]
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "items"
            and self._is_env_obj(node.func.value, env_objs)
        )

    def _is_env_values_call(self, node: ast.AST, env_objs: set[str]) -> bool:
        while (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in ("sorted", "list", "tuple", "iter", "reversed")
            and len(node.args) == 1
        ):
            if node.func.id == "sorted" and _kw_arg(node, ("key",)) is not None:
                return False
            node = node.args[0]
        return (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "values"
            and self._is_env_obj(node.func.value, env_objs)
        )

    def _is_env_dict_comp(self, node: ast.AST, env_objs: set[str]) -> bool:
        """``{k: v for k, v in env.items() ...}``: a filtered copy of the environment."""
        if not isinstance(node, ast.DictComp) or len(node.generators) != 1:
            return False
        gen = node.generators[0]
        if not (
            self._is_env_items_call(gen.iter, env_objs)
            and isinstance(gen.target, (ast.Tuple, ast.List))
            and len(gen.target.elts) == 2
            and isinstance(gen.target.elts[0], ast.Name)
            and isinstance(gen.target.elts[1], ast.Name)
        ):
            return False
        k_name, v_name = gen.target.elts[0].id, gen.target.elts[1].id
        return (
            isinstance(node.key, ast.Name)
            and node.key.id == k_name
            and isinstance(node.value, ast.Name)
            and node.value.id == v_name
        )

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
            if isinstance(node.func, ast.Name) and node.func.id in self.env_builder_funcs:
                return True
            if isinstance(node.func, ast.Name) and node.func.id in self.top_funcs:
                safe, returns_env = self._eval_top_func_call(node, env_objs)
                if safe and returns_env:
                    return True
        if isinstance(node, ast.Dict):
            return any(
                k is None and self._is_env_obj(v, env_objs) for k, v in zip(node.keys, node.values)
            )
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self._is_env_copy_expr(node.left, env_objs) or self._is_env_copy_expr(
                node.right, env_objs
            )
        if isinstance(node, ast.IfExp):
            return self._is_env_copy_expr(node.body, env_objs) or self._is_env_copy_expr(
                node.orelse, env_objs
            )
        return bool(self._is_env_dict_comp(node, env_objs))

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

    def _resolve_key(
        self,
        key_node: ast.AST,
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        env_key_vars: set[str],
    ) -> tuple[str, str | None]:
        """Classify a lookup key as ``("plain"|"secret"|"env_key"|"unknown", const_name)``."""
        if (s := _const_key(key_node)) is not None:
            return ("secret" if secret(s) else "plain"), s
        if isinstance(key_node, ast.Name):
            if key_node.id in env_key_vars:
                return "env_key", None
            if key_node.id in const_strings:
                s = const_strings[key_node.id]
                return ("secret" if secret(s) else "plain"), s
            if key_node.id in const_str_vars:
                seq = const_str_vars[key_node.id]
                if any(secret(item) for item in seq):
                    return "secret", next(item for item in seq if secret(item))
                return "plain", seq[0]
        return "unknown", None

    # ------------------------------------------------------------------
    # Pass 1: Default-deny whole-environment safety verifier
    # ------------------------------------------------------------------

    def _refuse_whole(self) -> None:
        if self.reason is None:
            self.reason = f"`{self.prog}` code prints values from the whole environment"

    def _bind_func_env_params(
        self,
        fn: ast.FunctionDef | ast.AsyncFunctionDef,
        call: ast.Call,
        env_objs: set[str],
    ) -> frozenset[str] | None:
        """Map env-copy arguments in ``call`` to parameter names of ``fn``; return None if an
        env-copy argument lands in ``*args``/``**kwargs`` or cannot be bound cleanly."""
        pos_params = [a.arg for a in fn.args.posonlyargs] + [a.arg for a in fn.args.args]
        kwonly_params = {a.arg for a in fn.args.kwonlyargs}
        bound: set[str] = set()
        for idx, arg in enumerate(call.args):
            if isinstance(arg, ast.Starred):
                if self._is_env_copy_expr(arg.value, env_objs):
                    return None
                continue
            if self._is_env_copy_expr(arg, env_objs):
                if idx < len(pos_params):
                    bound.add(pos_params[idx])
                else:
                    return None
        for kw in call.keywords:
            if kw.arg is None:
                if self._is_env_copy_expr(kw.value, env_objs):
                    return None
                continue
            if self._is_env_copy_expr(kw.value, env_objs):
                if kw.arg in pos_params or kw.arg in kwonly_params:
                    bound.add(kw.arg)
                elif (
                    kw.arg == "env" and fn.args.kwarg is not None and fn.name not in _PY_SINK_NAMES
                ):
                    # Subprocess wrapper forwarding `env=e` via `**kw` (e.g. `job(*args, env=env)`):
                    # safe if `fn` does not expose `kw` to any sink.
                    kw_name = fn.args.kwarg.arg
                    if any(
                        isinstance(n, ast.Call)
                        and self._is_sink_ref(n.func)
                        and any(isinstance(c, ast.Name) and c.id == kw_name for c in ast.walk(n))
                        for n in ast.walk(fn)
                    ):
                        return None
                else:
                    return None
        return frozenset(bound)

    def _check_top_func_whole_env(
        self,
        name: str,
        param_env_objs: frozenset[str],
    ) -> tuple[bool, bool]:
        """Check whether top-level function ``name`` uses ``param_env_objs`` and any internal
        ``os.environ`` references strictly in proven-safe ways.

        Returns ``(is_safe, returns_env_copy)``.
        """
        key = (name, param_env_objs)
        if key in self._func_env_cache:
            return self._func_env_cache[key]
        if key in self._checking_funcs:
            return False, False
        fn = self.top_funcs.get(name)
        if fn is None:
            return False, False
        self._checking_funcs.add(key)
        saved_reason = self.reason
        self.reason = None
        returned_env = [False]
        try:
            # Default arguments must themselves be safe (e.g. `def f(e=os.environ)` is refused)
            for default_node in list(fn.args.defaults) + [
                d for d in fn.args.kw_defaults if d is not None
            ]:
                self._we_expr(
                    default_node,
                    set(self.module_env_objs),
                    set(),
                    set(),
                    dict(self.const_strings),
                    {},
                    in_reduction=False,
                    depth=0,
                )
            if self.reason is None:
                nonlocal_names = _declared_nonlocal_or_global(fn.body)
                param_names = {
                    a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs
                }
                if fn.args.vararg is not None:
                    param_names.add(fn.args.vararg.arg)
                if fn.args.kwarg is not None:
                    param_names.add(fn.args.kwarg.arg)
                init_env = (set(self.module_env_objs) - param_names) | set(param_env_objs)
                self._we_stmts(
                    fn.body,
                    init_env,
                    set(),
                    set(),
                    dict(self.const_strings),
                    {},
                    allow_local_env_bind=True,
                    allow_return_env=returned_env,
                    forbidden_bind=nonlocal_names,
                    depth=0,
                )
            is_safe = self.reason is None
        finally:
            self.reason = saved_reason
            self._checking_funcs.discard(key)
        result = (is_safe, returned_env[0])
        self._func_env_cache[key] = result
        return result

    def _eval_top_func_call(
        self,
        call: ast.Call,
        env_objs: set[str],
    ) -> tuple[bool, bool]:
        if not (isinstance(call.func, ast.Name) and call.func.id in self.top_funcs):
            return False, False
        fn = self.top_funcs[call.func.id]
        bound = self._bind_func_env_params(fn, call, env_objs)
        if bound is None:
            return False, False
        return self._check_top_func_whole_env(call.func.id, bound)

    def _we_expr(
        self,
        node: ast.AST,
        env_objs: set[str],
        env_key_vars: set[str],
        env_val_vars: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        in_reduction: bool,
        depth: int,
    ) -> None:
        if self.reason is not None:
            return
        if depth > 64:
            if not in_reduction and self._subtree_mentions_env(
                node, env_objs, env_key_vars, env_val_vars
            ):
                self._refuse_whole()
            return
        if isinstance(node, ast.Constant):
            return
        if isinstance(node, ast.Name):
            if node.id in env_val_vars:
                if not in_reduction:
                    self._refuse_whole()
                return
            if self._is_env_obj(node, env_objs):
                if not in_reduction:
                    self._refuse_whole()
                return
            return
        if isinstance(node, ast.Compare):
            # Comparisons (in, not in, ==, is None, etc.) yield bool, never the env value.
            self._we_expr(
                node.left,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=True,
                depth=depth + 1,
            )
            for comp in node.comparators:
                self._we_expr(
                    comp,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
            return
        if isinstance(node, ast.UnaryOp):
            red = in_reduction or isinstance(node.op, ast.Not)
            self._we_expr(
                node.operand,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=red,
                depth=depth + 1,
            )
            return
        if isinstance(node, ast.BoolOp):
            for v in node.values:
                self._we_expr(
                    v,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=in_reduction,
                    depth=depth + 1,
                )
            return
        if isinstance(node, ast.IfExp):
            self._we_expr(
                node.test,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=True,
                depth=depth + 1,
            )
            self._we_expr(
                node.body,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
            self._we_expr(
                node.orelse,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
            return
        if isinstance(node, ast.Subscript):
            if self._is_env_obj(node.value, env_objs):
                # Single-key subscript on env_obj: safe unless key came from iterating env keys
                self._we_expr(
                    node.slice,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
                kind, _ = self._resolve_key(node.slice, const_strings, const_str_vars, env_key_vars)
                if (
                    kind == "env_key" or (kind == "unknown" and self.reads_env_names)
                ) and not in_reduction:
                    self._refuse_whole()
                return
            if self._is_hash_expr(node.value):
                self._we_expr(
                    node.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
                return
            self._we_expr(
                node.value,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
            self._we_expr(
                node.slice,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=False,
                depth=depth + 1,
            )
            return
        if isinstance(node, ast.Attribute):
            if self._is_env_obj(node, env_objs):
                if not in_reduction:
                    self._refuse_whole()
                return
            self._we_expr(
                node.value,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
            return
        if isinstance(node, ast.Call):
            self._we_call(
                node,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            self._we_comp(
                node,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
            return
        if isinstance(node, ast.NamedExpr):
            if isinstance(node.target, ast.Name) and self._is_env_copy_expr(node.value, env_objs):
                self._we_env_copy_parts(
                    node.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    depth + 1,
                )
                env_objs.add(node.target.id)
                env_key_vars.discard(node.target.id)
                env_val_vars.discard(node.target.id)
                if not in_reduction:
                    self._refuse_whole()
                return
            self._we_expr(
                node.value,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
            return
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self._we_expr(
                    child,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=in_reduction,
                    depth=depth + 1,
                )

    def _we_call(
        self,
        node: ast.Call,
        env_objs: set[str],
        env_key_vars: set[str],
        env_val_vars: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        in_reduction: bool,
        depth: int,
    ) -> None:
        if self.reason is not None:
            return
        if depth > 64:
            if not in_reduction and self._subtree_mentions_env(
                node, env_objs, env_key_vars, env_val_vars
            ):
                self._refuse_whole()
            return
        # getattr(os, 'environ')
        if self._is_env_obj(node, env_objs):
            if not in_reduction:
                self._refuse_whole()
            return
        # exec('...') / eval('...')
        if (
            isinstance(node.func, ast.Name)
            and node.func.id in ("exec", "eval")
            and node.args
            and (inner_str := _const_key(node.args[0])) is not None
        ):
            res = _python_check_env(self.prog, inner_str)
            if isinstance(res, str):
                self.reason = res
                return
            if res is _UNPARSED and (why := _non_python_check_env(self.prog, inner_str, False)):
                self.reason = why
                return
            if node.func.id == "eval" and not in_reduction:
                try:
                    inner_expr = ast.parse(inner_str, mode="eval").body
                except (SyntaxError, ValueError, MemoryError, RecursionError):
                    if CODE_WHOLE.search(inner_str):
                        self._refuse_whole()
                        return
                else:
                    self._we_expr(
                        inner_expr,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
                    return
        # Safe reductions: len(), bool(), isinstance(), type(), any(), all()
        if isinstance(node.func, ast.Name) and node.func.id in (
            "len",
            "bool",
            "isinstance",
            "type",
            "any",
            "all",
        ):
            for arg in node.args:
                self._we_expr(
                    arg,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
            for kw in node.keywords:
                self._we_expr(
                    kw.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
            return
        # Hash reductions: hashlib.sha256(v.encode()).hexdigest(), h.update(v.encode())
        if self._is_hash_expr(node) or (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "update"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in self.hash_vars
        ):
            if isinstance(node.func, ast.Attribute):
                self._we_expr(
                    node.func.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
            for arg in node.args:
                self._we_expr(
                    arg,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
            for kw in node.keywords:
                self._we_expr(
                    kw.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
            return
        # Keys-only calls: os.environ.keys(), sorted(os.environ), list/set/tuple/enumerate(os.environ),
        # sep.join(sorted(os.environ))
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "keys"
            and not node.args
            and self._is_env_obj(node.func.value, env_objs)
        ):
            return
        if (
            isinstance(node.func, ast.Name)
            and node.func.id in ("sorted", "list", "set", "tuple", "iter", "reversed", "enumerate")
            and node.args
            and self._is_env_keys_iter(node.args[0], env_objs)
        ):
            for extra in node.args[1:]:
                self._we_expr(
                    extra,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
            for kw in node.keywords:
                if (
                    node.func.id == "sorted"
                    and kw.arg == "key"
                    and isinstance(kw.value, ast.Lambda)
                    and kw.value.args.args
                ):
                    lam_keys = set(env_key_vars) | {kw.value.args.args[0].arg}
                    self._we_expr(
                        kw.value.body,
                        env_objs,
                        lam_keys,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
                    continue
                self._we_expr(
                    kw.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
            return
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "join"
            and len(node.args) == 1
            and self._is_env_keys_iter(node.args[0], env_objs)
        ):
            return
        # Single-key lookups: env.get(k, default), env.pop(k, default), env.setdefault(k, default),
        # os.getenv(k, default)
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
                if not in_reduction:
                    self._refuse_whole()
                return
            self._we_expr(
                node.args[0],
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=False,
                depth=depth + 1,
            )
            kind, _ = self._resolve_key(node.args[0], const_strings, const_str_vars, env_key_vars)
            if (
                kind == "env_key" or (kind == "unknown" and self.reads_env_names)
            ) and not in_reduction:
                self._refuse_whole()
                return
            for extra in node.args[1:]:
                self._we_expr(
                    extra,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=in_reduction,
                    depth=depth + 1,
                )
            for kw in node.keywords:
                self._we_expr(
                    kw.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=in_reduction,
                    depth=depth + 1,
                )
            return
        # Safe in-place update on os.environ or a local env copy: e.update({'A': '1'}) (F24)
        if (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "update"
            and self._is_env_obj(node.func.value, env_objs)
        ):
            for arg in node.args:
                self._we_expr(
                    arg,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
            for kw in node.keywords:
                self._we_expr(
                    kw.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
            return
        # Top-level helper call: e.g. verdict(payload, dict(os.environ)), nested_env(os.environ),
        # _clean_git_env()
        if isinstance(node.func, ast.Name) and node.func.id in self.top_funcs:
            has_env_arg = any(
                self._is_env_copy_expr(
                    a.value if isinstance(a, ast.Starred) else a,
                    env_objs,
                )
                for a in node.args
            ) or any(self._is_env_copy_expr(kw.value, env_objs) for kw in node.keywords)
            if has_env_arg or node.func.id in self.env_builder_funcs:
                safe, returns_env = self._eval_top_func_call(node, env_objs)
                if not safe:
                    self._refuse_whole()
                    return
                if returns_env and not in_reduction:
                    self._refuse_whole()
                    return
                # Check non-env args normally
                for arg in node.args:
                    if not self._is_env_copy_expr(
                        arg.value if isinstance(arg, ast.Starred) else arg, env_objs
                    ):
                        self._we_expr(
                            arg,
                            env_objs,
                            env_key_vars,
                            env_val_vars,
                            const_strings,
                            const_str_vars,
                            in_reduction=False,
                            depth=depth + 1,
                        )
                for kw in node.keywords:
                    if not self._is_env_copy_expr(kw.value, env_objs):
                        self._we_expr(
                            kw.value,
                            env_objs,
                            env_key_vars,
                            env_val_vars,
                            const_strings,
                            const_str_vars,
                            in_reduction=False,
                            depth=depth + 1,
                        )
                return
        # General call: check func, args, and kwargs.
        # Only `env=<env_copy>` on allowlisted process-spawning callees (and positional env on
        # `os.execve`/`os.execvpe`/`os.spawnve`/`os.spawnvpe`/`os.posix_spawn*`) is proven safe
        # (F23, F24). Inside a reduction, only known-pure builtins/methods preserve `in_reduction`
        # so side-effecting calls like `print(...)` inside `any(...)`/`len(...)`/`if` are refused
        # (F21).
        attr = _call_attr(node.func)
        is_pure_in_red = (
            isinstance(node.func, ast.Name) and node.func.id in _PY_PURE_REDUCTION_BUILTINS
        ) or (isinstance(node.func, ast.Attribute) and node.func.attr in _PY_PURE_REDUCTION_ATTRS)
        arg_in_reduction = in_reduction and is_pure_in_red
        self._we_expr(
            node.func,
            env_objs,
            env_key_vars,
            env_val_vars,
            const_strings,
            const_str_vars,
            in_reduction=in_reduction,
            depth=depth + 1,
        )
        is_pos_env_spawn = attr in _PY_POSITIONAL_ENV_SPAWN_CALLEES
        for idx, arg in enumerate(node.args):
            if (
                is_pos_env_spawn
                and idx >= 2
                and not isinstance(arg, ast.Starred)
                and self._is_env_copy_expr(arg, env_objs)
            ):
                self._we_env_copy_parts(
                    arg,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    depth + 1,
                )
                continue
            self._we_expr(
                arg,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=arg_in_reduction,
                depth=depth + 1,
            )
        for kw in node.keywords:
            if (
                kw.arg == "env"
                and (
                    attr in _PY_PROCESS_SPAWN_CALLEES
                    or attr.startswith(("run_", "exec_", "spawn_"))
                )
                and self._is_env_copy_expr(kw.value, env_objs)
            ):
                # Still check non-env parts of `{**os.environ, 'A': x}` or `dict(os.environ, A=x)`
                self._we_env_copy_parts(
                    kw.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    depth + 1,
                )
                continue
            self._we_expr(
                kw.value,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=arg_in_reduction,
                depth=depth + 1,
            )

    def _we_env_copy_parts(
        self,
        node: ast.AST,
        env_objs: set[str],
        env_key_vars: set[str],
        env_val_vars: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        depth: int,
    ) -> None:
        """Validate the non-env subexpressions inside a proven-safe env-copy expression."""
        if self.reason is not None:
            return
        if depth > 64:
            if self._subtree_mentions_env(node, env_objs, env_key_vars, env_val_vars):
                self._refuse_whole()
            return
        if self._is_env_obj(node, env_objs):
            return
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            for side in (node.left, node.right):
                if self._is_env_copy_expr(side, env_objs):
                    self._we_env_copy_parts(
                        side,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        depth + 1,
                    )
                else:
                    self._we_expr(
                        side,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
            return
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if k is None and self._is_env_obj(v, env_objs):
                    continue
                if k is not None:
                    self._we_expr(
                        k,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
                self._we_expr(
                    v,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
        elif isinstance(node, ast.IfExp):
            self._we_expr(
                node.test,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=True,
                depth=depth + 1,
            )
            for branch in (node.body, node.orelse):
                if self._is_env_copy_expr(branch, env_objs):
                    self._we_env_copy_parts(
                        branch,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        depth + 1,
                    )
                else:
                    self._we_expr(
                        branch,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
        elif isinstance(node, ast.DictComp) and self._is_env_dict_comp(node, env_objs):
            gen = node.generators[0]
            k_name = gen.target.elts[0].id  # type: ignore[union-attr]
            v_name = gen.target.elts[1].id  # type: ignore[union-attr]
            comp_keys = set(env_key_vars) | {k_name}
            comp_vals = set(env_val_vars) | {v_name}
            for cond in gen.ifs:
                self._we_expr(
                    cond,
                    env_objs,
                    comp_keys,
                    comp_vals,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
        elif isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Name)
                and node.func.id == "dict"
                and node.args
                and self._is_env_obj(node.args[0], env_objs)
            ):
                for extra in node.args[1:]:
                    self._we_expr(
                        extra,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
                for kw in node.keywords:
                    self._we_expr(
                        kw.value,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
            elif isinstance(node.func, ast.Name) and node.func.id in self.top_funcs:
                safe, _ = self._eval_top_func_call(node, env_objs)
                if not safe:
                    self._refuse_whole()

    def _we_comp(
        self,
        node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp,
        env_objs: set[str],
        env_key_vars: set[str],
        env_val_vars: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        in_reduction: bool,
        depth: int,
    ) -> None:
        c_env = set(env_objs)
        c_keys = set(env_key_vars)
        c_vals = set(env_val_vars)
        c_consts = dict(const_strings)
        c_seqs = dict(const_str_vars)
        for gen in node.generators:
            if (
                self._is_env_items_call(gen.iter, c_env)
                and isinstance(gen.target, (ast.Tuple, ast.List))
                and len(gen.target.elts) == 2
            ):
                for n in _target_names(gen.target.elts[0]):
                    c_keys.add(n)
                    c_vals.discard(n)
                    c_env.discard(n)
                for n in _target_names(gen.target.elts[1]):
                    c_vals.add(n)
                    c_keys.discard(n)
                    c_env.discard(n)
            elif self._is_env_values_call(gen.iter, c_env):
                for n in _target_names(gen.target):
                    c_vals.add(n)
                    c_keys.discard(n)
                    c_env.discard(n)
            elif (
                self._is_env_enumerate(gen.iter, c_env)
                and isinstance(gen.target, (ast.Tuple, ast.List))
                and len(gen.target.elts) == 2
            ):
                for n in _target_names(gen.target.elts[0]):
                    c_keys.discard(n)
                    c_vals.discard(n)
                    c_env.discard(n)
                for n in _target_names(gen.target.elts[1]):
                    c_keys.add(n)
                    c_vals.discard(n)
                    c_env.discard(n)
            elif self._is_env_keys_iter(gen.iter, c_env):
                for n in _target_names(gen.target):
                    c_keys.add(n)
                    c_vals.discard(n)
                    c_env.discard(n)
            else:
                self._we_expr(
                    gen.iter,
                    c_env,
                    c_keys,
                    c_vals,
                    c_consts,
                    c_seqs,
                    in_reduction=False,
                    depth=depth + 1,
                )
                seq = _const_str_seq(gen.iter, c_consts)
                if seq is None and isinstance(gen.iter, ast.Name):
                    seq = self.const_str_iters.get(gen.iter.id)
                for n in _target_names(gen.target):
                    c_keys.discard(n)
                    c_vals.discard(n)
                    c_env.discard(n)
                    if seq is not None:
                        c_seqs[n] = seq
                    else:
                        c_seqs.pop(n, None)
            for cond in gen.ifs:
                self._we_expr(
                    cond,
                    c_env,
                    c_keys,
                    c_vals,
                    c_consts,
                    c_seqs,
                    in_reduction=True,
                    depth=depth + 1,
                )
        if isinstance(node, ast.DictComp):
            self._we_expr(
                node.key,
                c_env,
                c_keys,
                c_vals,
                c_consts,
                c_seqs,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
            self._we_expr(
                node.value,
                c_env,
                c_keys,
                c_vals,
                c_consts,
                c_seqs,
                in_reduction=in_reduction,
                depth=depth + 1,
            )
        else:
            self._we_expr(
                node.elt,
                c_env,
                c_keys,
                c_vals,
                c_consts,
                c_seqs,
                in_reduction=in_reduction,
                depth=depth + 1,
            )

    def _we_assign(
        self,
        targets: list[ast.expr],
        value: ast.expr,
        env_objs: set[str],
        env_key_vars: set[str],
        env_val_vars: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        allow_local_env_bind: bool,
        forbidden_bind: set[str],
        depth: int,
    ) -> None:
        # Track hash objects (`h = hashlib.sha256()`) for `h.update(v.encode())`
        if self._is_hash_expr(value):
            for t in targets:
                for n in _target_names(t):
                    self.hash_vars.add(n)
        # Tuple/list unpacking of local env copies (`cmd, env = ['true'], dict(os.environ)`, F24)
        if (
            allow_local_env_bind
            and len(targets) == 1
            and isinstance(targets[0], (ast.Tuple, ast.List))
            and isinstance(value, (ast.Tuple, ast.List))
            and len(targets[0].elts) == len(value.elts)
        ):
            for t_elt, v_elt in zip(targets[0].elts, value.elts):
                self._we_assign(
                    [t_elt],
                    v_elt,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    allow_local_env_bind,
                    forbidden_bind,
                    depth + 1,
                )
            return
        # Local env-copy binding (`e = dict(os.environ)` / `e = os.environ.copy()` / etc.)
        if (
            allow_local_env_bind
            and len(targets) == 1
            and isinstance(targets[0], ast.Name)
            and targets[0].id not in forbidden_bind
            and self._is_env_copy_expr(value, env_objs)
        ):
            self._we_env_copy_parts(
                value,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                depth + 1,
            )
            name = targets[0].id
            env_objs.add(name)
            env_key_vars.discard(name)
            env_val_vars.discard(name)
            const_strings.pop(name, None)
            const_str_vars.pop(name, None)
            return
        # Safe in-place subscript mutation on a local env copy: `e['A'] = '1'`
        if (
            len(targets) == 1
            and isinstance(targets[0], ast.Subscript)
            and isinstance(targets[0].value, ast.Name)
            and targets[0].value.id in env_objs
        ):
            self._we_expr(
                targets[0].slice,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=False,
                depth=depth + 1,
            )
            self._we_expr(
                value,
                env_objs,
                env_key_vars,
                env_val_vars,
                const_strings,
                const_str_vars,
                in_reduction=False,
                depth=depth + 1,
            )
            return
        # Otherwise RHS must be safe on its own
        self._we_expr(
            value,
            env_objs,
            env_key_vars,
            env_val_vars,
            const_strings,
            const_str_vars,
            in_reduction=False,
            depth=depth + 1,
        )
        s = _const_key(value)
        for target in targets:
            if isinstance(target, ast.Name):
                name = target.id
                env_objs.discard(name)
                env_key_vars.discard(name)
                env_val_vars.discard(name)
                const_str_vars.pop(name, None)
                if s is not None:
                    const_strings[name] = s
                else:
                    const_strings.pop(name, None)

    def _we_stmts(
        self,
        stmts: list[ast.stmt],
        env_objs: set[str],
        env_key_vars: set[str],
        env_val_vars: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        allow_local_env_bind: bool,
        allow_return_env: list[bool] | None,
        forbidden_bind: set[str],
        depth: int,
    ) -> None:
        if self.reason is not None:
            return
        if depth > 64:
            if any(
                self._subtree_mentions_env(s, env_objs, env_key_vars, env_val_vars) for s in stmts
            ):
                self._refuse_whole()
            return
        match_cls = getattr(ast, "Match", None)
        for stmt in stmts:
            if self.reason is not None:
                return
            if isinstance(stmt, ast.Assign):
                self._we_assign(
                    stmt.targets,
                    stmt.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    allow_local_env_bind,
                    forbidden_bind,
                    depth,
                )
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                self._we_assign(
                    [stmt.target],
                    stmt.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    allow_local_env_bind,
                    forbidden_bind,
                    depth,
                )
            elif isinstance(stmt, ast.AugAssign):
                self._we_expr(
                    stmt.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
            elif isinstance(stmt, ast.Delete):
                for t in stmt.targets:
                    if isinstance(t, ast.Subscript) and self._is_env_obj(t.value, env_objs):
                        self._we_expr(
                            t.slice,
                            env_objs,
                            env_key_vars,
                            env_val_vars,
                            const_strings,
                            const_str_vars,
                            in_reduction=False,
                            depth=depth + 1,
                        )
            elif isinstance(stmt, ast.Expr):
                # Discarded `env.pop(k, None)` in statement position deletes a key without using
                # its value (e.g. cleaning `GIT_*` vars before `subprocess.run`).
                if (
                    isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Attribute)
                    and stmt.value.func.attr == "pop"
                    and self._is_env_obj(stmt.value.func.value, env_objs)
                ):
                    for arg in stmt.value.args:
                        self._we_expr(
                            arg,
                            env_objs,
                            env_key_vars,
                            env_val_vars,
                            const_strings,
                            const_str_vars,
                            in_reduction=False,
                            depth=depth + 1,
                        )
                    continue
                self._we_expr(
                    stmt.value,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
            elif isinstance(stmt, ast.Return) and stmt.value is not None:
                if allow_return_env is not None and self._is_env_copy_expr(stmt.value, env_objs):
                    self._we_env_copy_parts(
                        stmt.value,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        depth + 1,
                    )
                    allow_return_env[0] = True
                else:
                    self._we_expr(
                        stmt.value,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
            elif isinstance(stmt, ast.Raise):
                if stmt.exc is not None:
                    self._we_expr(
                        stmt.exc,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
            elif isinstance(stmt, ast.Assert):
                self._we_expr(
                    stmt.test,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
                if stmt.msg is not None:
                    self._we_expr(
                        stmt.msg,
                        env_objs,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                b_env = set(env_objs)
                b_keys = set(env_key_vars)
                b_vals = set(env_val_vars)
                b_consts = dict(const_strings)
                b_seqs = dict(const_str_vars)
                if (
                    self._is_env_items_call(stmt.iter, b_env)
                    and isinstance(stmt.target, (ast.Tuple, ast.List))
                    and len(stmt.target.elts) == 2
                ):
                    for n in _target_names(stmt.target.elts[0]):
                        b_keys.add(n)
                        b_vals.discard(n)
                        b_env.discard(n)
                    for n in _target_names(stmt.target.elts[1]):
                        b_vals.add(n)
                        b_keys.discard(n)
                        b_env.discard(n)
                elif self._is_env_values_call(stmt.iter, b_env):
                    for n in _target_names(stmt.target):
                        b_vals.add(n)
                        b_keys.discard(n)
                        b_env.discard(n)
                elif (
                    self._is_env_enumerate(stmt.iter, b_env)
                    and isinstance(stmt.target, (ast.Tuple, ast.List))
                    and len(stmt.target.elts) == 2
                ):
                    for n in _target_names(stmt.target.elts[0]):
                        b_keys.discard(n)
                        b_vals.discard(n)
                        b_env.discard(n)
                    for n in _target_names(stmt.target.elts[1]):
                        b_keys.add(n)
                        b_vals.discard(n)
                        b_env.discard(n)
                elif self._is_env_keys_iter(stmt.iter, b_env):
                    for n in _target_names(stmt.target):
                        b_keys.add(n)
                        b_vals.discard(n)
                        b_env.discard(n)
                else:
                    self._we_expr(
                        stmt.iter,
                        b_env,
                        b_keys,
                        b_vals,
                        b_consts,
                        b_seqs,
                        in_reduction=False,
                        depth=depth + 1,
                    )
                    seq = _const_str_seq(stmt.iter, b_consts)
                    if seq is None and isinstance(stmt.iter, ast.Name):
                        seq = self.const_str_iters.get(stmt.iter.id)
                    for n in _target_names(stmt.target):
                        b_keys.discard(n)
                        b_vals.discard(n)
                        b_env.discard(n)
                        if seq is not None:
                            b_seqs[n] = seq
                        else:
                            b_seqs.pop(n, None)
                self._we_stmts(
                    stmt.body,
                    b_env,
                    b_keys,
                    b_vals,
                    b_consts,
                    b_seqs,
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
                o_env = set(env_objs)
                self._we_stmts(
                    stmt.orelse,
                    o_env,
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
                env_objs |= b_env | o_env
            elif isinstance(stmt, ast.If):
                self._we_expr(
                    stmt.test,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
                b_env, e_env = set(env_objs), set(env_objs)
                self._we_stmts(
                    stmt.body,
                    b_env,
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
                self._we_stmts(
                    stmt.orelse,
                    e_env,
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
                env_objs |= b_env | e_env
            elif isinstance(stmt, ast.While):
                self._we_expr(
                    stmt.test,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=True,
                    depth=depth + 1,
                )
                b_env, o_env = set(env_objs), set(env_objs)
                self._we_stmts(
                    stmt.body,
                    b_env,
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
                self._we_stmts(
                    stmt.orelse,
                    o_env,
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
                env_objs |= b_env | o_env
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                w_env = set(env_objs)
                for item in stmt.items:
                    self._we_expr(
                        item.context_expr,
                        w_env,
                        env_key_vars,
                        env_val_vars,
                        const_strings,
                        const_str_vars,
                        in_reduction=False,
                        depth=depth + 1,
                    )
                self._we_stmts(
                    stmt.body,
                    w_env,
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
                env_objs |= w_env
            elif isinstance(stmt, _PY_TRY_TYPES):
                b_env = set(env_objs)
                self._we_stmts(
                    stmt.body,
                    b_env,
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
                merged_env = set(b_env)
                for handler in stmt.handlers:
                    h_env = set(env_objs)
                    self._we_stmts(
                        handler.body,
                        h_env,
                        set(env_key_vars),
                        set(env_val_vars),
                        dict(const_strings),
                        dict(const_str_vars),
                        allow_local_env_bind,
                        allow_return_env,
                        forbidden_bind,
                        depth + 1,
                    )
                    merged_env |= h_env
                if stmt.orelse:
                    o_env = set(b_env)
                    self._we_stmts(
                        stmt.orelse,
                        o_env,
                        set(env_key_vars),
                        set(env_val_vars),
                        dict(const_strings),
                        dict(const_str_vars),
                        allow_local_env_bind,
                        allow_return_env,
                        forbidden_bind,
                        depth + 1,
                    )
                    merged_env |= o_env
                env_objs |= merged_env
                self._we_stmts(
                    stmt.finalbody,
                    env_objs,
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind,
                    allow_return_env,
                    forbidden_bind,
                    depth + 1,
                )
            elif match_cls is not None and isinstance(stmt, match_cls):
                self._we_expr(
                    stmt.subject,
                    env_objs,
                    env_key_vars,
                    env_val_vars,
                    const_strings,
                    const_str_vars,
                    in_reduction=False,
                    depth=depth + 1,
                )
                for case in stmt.cases:
                    if case.guard is not None:
                        self._we_expr(
                            case.guard,
                            env_objs,
                            env_key_vars,
                            env_val_vars,
                            const_strings,
                            const_str_vars,
                            in_reduction=True,
                            depth=depth + 1,
                        )
                    c_env = set(env_objs)
                    self._we_stmts(
                        case.body,
                        c_env,
                        set(env_key_vars),
                        set(env_val_vars),
                        dict(const_strings),
                        dict(const_str_vars),
                        allow_local_env_bind,
                        allow_return_env,
                        forbidden_bind,
                        depth + 1,
                    )
                    env_objs |= c_env
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Top-level functions are checked in _check_whole_env (with return-env support).
                # Nested functions / methods do NOT get allow_return_env.
                if depth > 0 or stmt.name not in self.top_funcs:
                    for d in list(stmt.args.defaults) + [
                        d for d in stmt.args.kw_defaults if d is not None
                    ]:
                        self._we_expr(
                            d,
                            env_objs,
                            env_key_vars,
                            env_val_vars,
                            const_strings,
                            const_str_vars,
                            in_reduction=False,
                            depth=depth + 1,
                        )
                    nonlocal_names = _declared_nonlocal_or_global(stmt.body)
                    self._we_stmts(
                        stmt.body,
                        set(env_objs),
                        set(env_key_vars),
                        set(env_val_vars),
                        dict(const_strings),
                        dict(const_str_vars),
                        allow_local_env_bind=True,
                        allow_return_env=None,
                        forbidden_bind=nonlocal_names,
                        depth=depth + 1,
                    )
            elif isinstance(stmt, ast.ClassDef):
                # Class body assignments create class attributes (e.g. `class C: env = dict(os.environ)`),
                # so local env-copy binding is disabled inside class bodies.
                self._we_stmts(
                    stmt.body,
                    set(env_objs),
                    set(env_key_vars),
                    set(env_val_vars),
                    dict(const_strings),
                    dict(const_str_vars),
                    allow_local_env_bind=False,
                    allow_return_env=None,
                    forbidden_bind=set(),
                    depth=depth + 1,
                )

    def _check_whole_env(self, tree: ast.Module) -> None:
        # Step 0: Pre-collect module-level env copies (F20) and detect env-name reads (F19).
        self._collect_module_env_objs(tree)
        self.reads_env_names = self._detect_reads_env_names(tree)
        # If the module has no output-capable construct at all, it cannot print env values (F24).
        if not self._has_output_capability(tree):
            return
        # Step 1: Identify top-level pure env-builder helpers (e.g. `_clean_git_env()`).
        for name in self.top_funcs:
            safe, returns_env = self._check_top_func_whole_env(name, frozenset())
            if safe and returns_env:
                self.env_builder_funcs.add(name)
        # Re-collect module-level env copies now that env_builder_funcs is populated.
        self._collect_module_env_objs(tree)
        self.reads_env_names = self.reads_env_names or self._detect_reads_env_names(tree)
        # Step 2: Re-check all top-level functions now that env_builder_funcs is populated.
        self._func_env_cache.clear()
        for name in self.top_funcs:
            safe, _ = self._check_top_func_whole_env(name, frozenset())
            if not safe:
                self._refuse_whole()
                return
        # Step 3: Check module-level statements (and classes/nested functions).
        self._we_stmts(
            tree.body,
            set(self.module_env_objs),
            set(),
            set(),
            dict(self.const_strings),
            {},
            allow_local_env_bind=True,
            allow_return_env=None,
            forbidden_bind=set(),
            depth=0,
        )

    # ------------------------------------------------------------------
    # Pass 2: Two-pass named-secret taint tracking
    # ------------------------------------------------------------------

    def _is_sink_ref(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return node.id in self.sink_names
        if isinstance(node, ast.Attribute):
            return node.attr in _PY_SINK_ATTRS
        return False

    def _is_printing_subprocess_call(self, call: ast.Call) -> bool:
        """Whether a subprocess call prints its arguments (shell command, echo/printf, or
        verbose curl), vs passing a token safely as an HTTP header (e.g. ``curl -s -H ...``)."""
        attr = _call_attr(call.func)
        if attr in SHELL_CALLS or _kw_truthy(call, "shell"):
            return True
        if attr not in ARGV_CALLS:
            return False
        first = call.args[0] if call.args else _kw_arg(call, ("args", "cmd", "command"))
        if first is None:
            return False
        if isinstance(first, (ast.List, ast.Tuple)) and first.elts:
            prog_str = _const_key(first.elts[0])
            if prog_str is not None:
                prog = Path(prog_str).name
                if prog in PRINTERS or prog in SHELLS:
                    return True
                if prog == "curl":
                    return any(
                        (a := _const_key(elt)) is not None and CURL_VERBOSE.fullmatch(a)
                        for elt in first.elts[1:]
                    )
                return False
        return False

    def _record_secret(self) -> None:
        if self.reason is None:
            self.reason = f"`{self.prog}` code prints a variable that looks like a secret"

    def _secret_expr_taint(
        self,
        node: ast.AST,
        tainted: set[str],
        env_objs: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        depth: int = 0,
    ) -> bool:
        if depth > 64:
            return any(isinstance(sub, ast.Name) and sub.id in tainted for sub in ast.walk(node))
        if isinstance(node, ast.Constant):
            return False
        if isinstance(node, ast.Name):
            return node.id in tainted
        if isinstance(node, ast.Compare):
            self._secret_check_expr(
                node.left, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
            for comp in node.comparators:
                self._secret_check_expr(
                    comp, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
            return False
        if isinstance(node, ast.UnaryOp):
            self._secret_check_expr(
                node.operand, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
            if isinstance(node.op, ast.Not):
                return False
            return self._secret_expr_taint(
                node.operand, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
        if isinstance(node, ast.Subscript):
            if self._is_hash_expr(node.value):
                return False
            if self._is_env_obj(node.value, env_objs):
                kind, _ = self._resolve_key(node.slice, const_strings, const_str_vars, set())
                return kind == "secret"
            return self._secret_expr_taint(
                node.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
            ) or self._secret_expr_taint(
                node.slice, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and f"{node.value.id}.{node.attr}" in tainted:
                return True
            if node.attr in self.attr_tainted:
                return True
            if isinstance(node.value, ast.Call) and self._is_hash_expr(node.value):
                return False
            return self._secret_expr_taint(
                node.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
        if isinstance(node, ast.Call):
            if self._is_hash_expr(node):
                return False
            if isinstance(node.func, ast.Name) and node.func.id in (
                "len",
                "bool",
                "isinstance",
                "type",
                "any",
                "all",
            ):
                return False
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
                if node.args:
                    kind, _ = self._resolve_key(node.args[0], const_strings, const_str_vars, set())
                    if kind == "secret":
                        return True
                    return any(
                        self._secret_expr_taint(
                            a, tainted, env_objs, const_strings, const_str_vars, depth + 1
                        )
                        for a in node.args[1:]
                    ) or any(
                        self._secret_expr_taint(
                            kw.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                        )
                        for kw in node.keywords
                    )
                return False
            if (
                isinstance(node.func, ast.Name)
                and self.func_return_taint.get(node.func.id) == "secret"
            ):
                return True
            if isinstance(node.func, ast.Attribute) and node.func.attr in self.method_return_taint:
                return True
            attr = _call_attr(node.func)
            is_subproc = attr in ARGV_CALLS or attr in SHELL_CALLS
            if not is_subproc and self._secret_expr_taint(
                node.func, tainted, env_objs, const_strings, const_str_vars, depth + 1
            ):
                return True
            if is_subproc or attr == "urlopen":
                return False
            return any(
                self._secret_expr_taint(
                    a, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                for a in node.args
            ) or any(
                self._secret_expr_taint(
                    kw.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                for kw in node.keywords
                if kw.arg != "env"
            )
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            c_tainted = set(tainted)
            c_seqs = dict(const_str_vars)
            for gen in node.generators:
                self._secret_check_expr(
                    gen.iter, c_tainted, env_objs, const_strings, c_seqs, depth + 1
                )
                it_taint = self._secret_expr_taint(
                    gen.iter, c_tainted, env_objs, const_strings, c_seqs, depth + 1
                )
                seq = _const_str_seq(gen.iter, const_strings)
                if seq is None and isinstance(gen.iter, ast.Name):
                    seq = self.const_str_iters.get(gen.iter.id)
                for n in _target_names(gen.target):
                    if it_taint:
                        c_tainted.add(n)
                    else:
                        c_tainted.discard(n)
                    if seq is not None:
                        c_seqs[n] = seq
                    else:
                        c_seqs.pop(n, None)
                for cond in gen.ifs:
                    self._secret_check_expr(
                        cond, c_tainted, env_objs, const_strings, c_seqs, depth + 1
                    )
            if isinstance(node, ast.DictComp):
                self._secret_check_expr(
                    node.key, c_tainted, env_objs, const_strings, c_seqs, depth + 1
                )
                self._secret_check_expr(
                    node.value, c_tainted, env_objs, const_strings, c_seqs, depth + 1
                )
                return self._secret_expr_taint(
                    node.key, c_tainted, env_objs, const_strings, c_seqs, depth + 1
                ) or self._secret_expr_taint(
                    node.value, c_tainted, env_objs, const_strings, c_seqs, depth + 1
                )
            self._secret_check_expr(node.elt, c_tainted, env_objs, const_strings, c_seqs, depth + 1)
            return self._secret_expr_taint(
                node.elt, c_tainted, env_objs, const_strings, c_seqs, depth + 1
            )
        if isinstance(node, ast.IfExp):
            self._secret_check_expr(
                node.test, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
            return self._secret_expr_taint(
                node.body, tainted, env_objs, const_strings, const_str_vars, depth + 1
            ) or self._secret_expr_taint(
                node.orelse, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
        if isinstance(node, ast.NamedExpr):
            t = self._secret_expr_taint(
                node.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
            if isinstance(node.target, ast.Name):
                if t:
                    tainted.add(node.target.id)
                else:
                    tainted.discard(node.target.id)
            return t
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr) and self._secret_expr_taint(
                child, tainted, env_objs, const_strings, const_str_vars, depth + 1
            ):
                return True
        return False

    def _secret_check_expr(
        self,
        node: ast.AST,
        tainted: set[str],
        env_objs: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        depth: int = 0,
    ) -> None:
        if self.reason is not None or depth > 64:
            return
        if isinstance(node, (ast.Yield, ast.YieldFrom)) and node.value is not None:
            self._secret_check_expr(
                node.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
            if (
                self._secret_expr_taint(
                    node.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                and self._active_return_taint is not None
            ):
                self._active_return_taint.append("secret")
            return
        if isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Name)
                and node.func.id in ("map", "starmap")
                and len(node.args) >= 2
                and self._is_sink_ref(node.args[0])
            ) and any(
                self._secret_expr_taint(
                    a, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                for a in node.args[1:]
            ):
                self._record_secret()
                return
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in _PY_MUTATING_METHODS
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id not in self.hash_vars
            ) and (
                any(
                    self._secret_expr_taint(
                        a, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    )
                    for a in node.args
                )
                or any(
                    self._secret_expr_taint(
                        kw.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    )
                    for kw in node.keywords
                )
            ):
                tainted.add(node.func.value.id)
            if self._is_printing_subprocess_call(node) and (
                any(
                    self._secret_expr_taint(
                        a, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    )
                    for a in node.args
                )
                or any(
                    self._secret_expr_taint(
                        kw.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    )
                    for kw in node.keywords
                    if kw.arg != "env"
                )
            ):
                self._record_secret()
                return
            if isinstance(node.func, ast.Name) and node.func.id in self.func_sink_params:
                sink_params = self.func_sink_params[node.func.id]
                for idx, arg in enumerate(node.args):
                    if idx in sink_params and self._secret_expr_taint(
                        arg, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    ):
                        self._record_secret()
                        return
                for kw in node.keywords:
                    if kw.arg in sink_params and self._secret_expr_taint(
                        kw.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    ):
                        self._record_secret()
                        return
            if self._is_sink_ref(node.func) and (
                any(
                    self._secret_expr_taint(
                        a, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    )
                    for a in node.args
                )
                or any(
                    self._secret_expr_taint(
                        kw.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    )
                    for kw in node.keywords
                )
            ):
                self._record_secret()
                return
            self._secret_check_expr(
                node.func, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
            for arg in node.args:
                self._secret_check_expr(
                    arg, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
            for kw in node.keywords:
                self._secret_check_expr(
                    kw.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            self._secret_expr_taint(node, tainted, env_objs, const_strings, const_str_vars, depth)
            return
        for child in ast.iter_child_nodes(node):
            self._secret_check_expr(
                child, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )

    def _secret_walk_stmts(
        self,
        stmts: list[ast.stmt],
        tainted: set[str],
        env_objs: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        depth: int = 0,
    ) -> None:
        if self.reason is not None or depth > 64:
            return
        match_cls = getattr(ast, "Match", None)
        for stmt in stmts:
            if self.reason is not None:
                return
            if isinstance(stmt, ast.Assign):
                self._secret_check_expr(
                    stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                is_copy = self._is_env_copy_expr(stmt.value, env_objs)
                t = self._secret_expr_taint(
                    stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                is_sink_alias = self._is_sink_ref(stmt.value)
                is_hash = self._is_hash_expr(stmt.value)
                s = _const_key(stmt.value)
                for target in stmt.targets:
                    if isinstance(target, ast.Subscript):
                        eff = t or self._secret_expr_taint(
                            target.slice,
                            tainted,
                            env_objs,
                            const_strings,
                            const_str_vars,
                            depth + 1,
                        )
                        if eff and (base := _base_name(target.value)):
                            tainted.add(base)
                    elif isinstance(target, ast.Attribute):
                        if isinstance(target.value, ast.Name):
                            ak = f"{target.value.id}.{target.attr}"
                            if t:
                                tainted.add(ak)
                                self.attr_tainted.add(target.attr)
                            else:
                                tainted.discard(ak)
                        elif t:
                            self.attr_tainted.add(target.attr)
                    else:
                        for name in _target_names(target):
                            if is_sink_alias:
                                self.sink_names.add(name)
                            if is_hash:
                                self.hash_vars.add(name)
                            if isinstance(stmt.value, ast.Lambda) and self._secret_expr_taint(
                                stmt.value.body,
                                tainted,
                                env_objs,
                                const_strings,
                                const_str_vars,
                                depth + 1,
                            ):
                                self.func_return_taint[name] = "secret"
                            if is_copy:
                                env_objs.add(name)
                            else:
                                env_objs.discard(name)
                            if t:
                                tainted.add(name)
                                if depth == 0 or name in self._current_globals:
                                    self.global_tainted.add(name)
                            elif not (depth == 0 and name in self.global_tainted):
                                tainted.discard(name)
                            if s is not None:
                                const_strings[name] = s
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                self._secret_check_expr(
                    stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                t = self._secret_expr_taint(
                    stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                if isinstance(stmt.target, ast.Attribute) and t:
                    self.attr_tainted.add(stmt.target.attr)
                for name in _target_names(stmt.target):
                    if t:
                        tainted.add(name)
                        if depth == 0 or name in self._current_globals:
                            self.global_tainted.add(name)
                    elif not (depth == 0 and name in self.global_tainted):
                        tainted.discard(name)
            elif isinstance(stmt, ast.AugAssign):
                self._secret_check_expr(
                    stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                if self._secret_expr_taint(
                    stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                ):
                    if isinstance(stmt.target, ast.Subscript):
                        if base := _base_name(stmt.target.value):
                            tainted.add(base)
                    elif isinstance(stmt.target, ast.Attribute):
                        self.attr_tainted.add(stmt.target.attr)
                        if isinstance(stmt.target.value, ast.Name):
                            tainted.add(f"{stmt.target.value.id}.{stmt.target.attr}")
                    else:
                        for name in _target_names(stmt.target):
                            tainted.add(name)
                            if depth == 0 or name in self._current_globals:
                                self.global_tainted.add(name)
            elif isinstance(stmt, ast.Expr):
                self._secret_check_expr(
                    stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
            elif isinstance(stmt, ast.Raise) and stmt.exc is not None:
                self._secret_check_expr(
                    stmt.exc, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                if self._secret_expr_taint(
                    stmt.exc, tainted, env_objs, const_strings, const_str_vars, depth + 1
                ):
                    self._record_secret()
            elif isinstance(stmt, ast.Assert):
                self._secret_check_expr(
                    stmt.test, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                if stmt.msg is not None:
                    self._secret_check_expr(
                        stmt.msg, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    )
                    if self._secret_expr_taint(
                        stmt.msg, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    ):
                        self._record_secret()
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                self._secret_check_expr(
                    stmt.iter, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                it_taint = self._secret_expr_taint(
                    stmt.iter, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                b_seqs = dict(const_str_vars)
                seq = _const_str_seq(stmt.iter, const_strings)
                if seq is None and isinstance(stmt.iter, ast.Name):
                    seq = self.const_str_iters.get(stmt.iter.id)
                for n in _target_names(stmt.target):
                    if it_taint:
                        tainted.add(n)
                    else:
                        tainted.discard(n)
                    if seq is not None:
                        b_seqs[n] = seq
                    else:
                        b_seqs.pop(n, None)
                self._secret_walk_stmts(
                    stmt.body, tainted, env_objs, const_strings, b_seqs, depth + 1
                )
                self._secret_walk_stmts(
                    stmt.orelse, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
            elif isinstance(stmt, ast.If):
                self._secret_check_expr(
                    stmt.test, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                bt, be = set(tainted), set(env_objs)
                et, ee = set(tainted), set(env_objs)
                self._secret_walk_stmts(
                    stmt.body, bt, be, dict(const_strings), dict(const_str_vars), depth + 1
                )
                self._secret_walk_stmts(
                    stmt.orelse, et, ee, dict(const_strings), dict(const_str_vars), depth + 1
                )
                tainted |= bt | et
                env_objs |= be | ee
            elif isinstance(stmt, ast.While):
                self._secret_check_expr(
                    stmt.test, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                self._secret_walk_stmts(
                    stmt.body, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                self._secret_walk_stmts(
                    stmt.orelse, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    self._secret_check_expr(
                        item.context_expr,
                        tainted,
                        env_objs,
                        const_strings,
                        const_str_vars,
                        depth + 1,
                    )
                    if item.optional_vars is not None and self._secret_expr_taint(
                        item.context_expr,
                        tainted,
                        env_objs,
                        const_strings,
                        const_str_vars,
                        depth + 1,
                    ):
                        for n in _target_names(item.optional_vars):
                            tainted.add(n)
                self._secret_walk_stmts(
                    stmt.body, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
            elif isinstance(stmt, _PY_TRY_TYPES):
                bt, be = set(tainted), set(env_objs)
                self._secret_walk_stmts(
                    stmt.body, bt, be, dict(const_strings), dict(const_str_vars), depth + 1
                )
                merged_t, merged_e = set(bt), set(be)
                for handler in stmt.handlers:
                    ht, he = set(tainted), set(env_objs)
                    self._secret_walk_stmts(
                        handler.body, ht, he, dict(const_strings), dict(const_str_vars), depth + 1
                    )
                    merged_t |= ht
                    merged_e |= he
                if stmt.orelse:
                    ot, oe = set(bt), set(be)
                    self._secret_walk_stmts(
                        stmt.orelse, ot, oe, dict(const_strings), dict(const_str_vars), depth + 1
                    )
                    merged_t |= ot
                    merged_e |= oe
                tainted |= merged_t
                env_objs |= merged_e
                self._secret_walk_stmts(
                    stmt.finalbody, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
            elif match_cls is not None and isinstance(stmt, match_cls):
                self._secret_check_expr(
                    stmt.subject, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                for case in stmt.cases:
                    if case.guard is not None:
                        self._secret_check_expr(
                            case.guard,
                            tainted,
                            env_objs,
                            const_strings,
                            const_str_vars,
                            depth + 1,
                        )
                    ct, ce = set(tainted), set(env_objs)
                    self._secret_walk_stmts(
                        case.body, ct, ce, dict(const_strings), dict(const_str_vars), depth + 1
                    )
                    tainted |= ct
                    env_objs |= ce
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._secret_analyze_func(
                    stmt, tainted, env_objs, const_strings, const_str_vars, depth
                )
            elif isinstance(stmt, ast.ClassDef):
                prev_in_class = self._in_class
                self._in_class = True
                try:
                    self._secret_walk_stmts(
                        stmt.body,
                        set(tainted),
                        set(env_objs),
                        dict(const_strings),
                        dict(const_str_vars),
                        depth + 1,
                    )
                finally:
                    self._in_class = prev_in_class
            elif isinstance(stmt, ast.Return) and stmt.value is not None:
                self._secret_check_expr(
                    stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                if (
                    self._secret_expr_taint(
                        stmt.value, tainted, env_objs, const_strings, const_str_vars, depth + 1
                    )
                    and self._active_return_taint is not None
                ):
                    self._active_return_taint.append("secret")

    def _secret_analyze_func(
        self,
        stmt: ast.FunctionDef | ast.AsyncFunctionDef,
        tainted: set[str],
        env_objs: set[str],
        const_strings: dict[str, str],
        const_str_vars: dict[str, tuple[str, ...]],
        depth: int,
    ) -> None:
        pos_args = list(stmt.args.posonlyargs) + list(stmt.args.args)
        param_names = {a.arg for a in pos_args + list(stmt.args.kwonlyargs)}
        if stmt.args.vararg is not None:
            param_names.add(stmt.args.vararg.arg)
        if stmt.args.kwarg is not None:
            param_names.add(stmt.args.kwarg.arg)
        bt = (set(tainted) | self.global_tainted) - param_names
        be = set(env_objs)
        n_defaults = len(stmt.args.defaults)
        if n_defaults:
            for arg_node, default_node in zip(pos_args[-n_defaults:], stmt.args.defaults):
                self._secret_check_expr(
                    default_node, tainted, env_objs, const_strings, const_str_vars, depth + 1
                )
                if self._secret_expr_taint(
                    default_node, tainted, env_objs, const_strings, const_str_vars, depth + 1
                ):
                    bt.add(arg_node.arg)
        for arg_node, default_node in zip(stmt.args.kwonlyargs, stmt.args.kw_defaults):
            if default_node is None:
                continue
            self._secret_check_expr(
                default_node, tainted, env_objs, const_strings, const_str_vars, depth + 1
            )
            if self._secret_expr_taint(
                default_node, tainted, env_objs, const_strings, const_str_vars, depth + 1
            ):
                bt.add(arg_node.arg)
        prev_ret = self._active_return_taint
        prev_globals = self._current_globals
        ret_taints: list[str] = []
        self._active_return_taint = ret_taints
        self._current_globals = _declared_global(stmt.body)
        try:
            self._secret_walk_stmts(
                stmt.body, bt, be, dict(const_strings), dict(const_str_vars), depth + 1
            )
        finally:
            self._active_return_taint = prev_ret
            self._current_globals = prev_globals
        if ret_taints:
            self.func_return_taint[stmt.name] = "secret"
            if self._in_class:
                self.method_return_taint.add(stmt.name)
        if self.reason is None:
            all_params: list[tuple[int | None, str]] = [
                (idx, a.arg) for idx, a in enumerate(pos_args)
            ]
            all_params.extend((None, a.arg) for a in stmt.args.kwonlyargs)
            sink_params: set[int | str] = set()
            for idx, pname in all_params[:12]:
                pt = set(bt) | {pname}
                saved_reason = self.reason
                saved_ret = self._active_return_taint
                saved_ret_taint = dict(self.func_return_taint)
                saved_method_ret = set(self.method_return_taint)
                saved_sink_params = dict(self.func_sink_params)
                saved_global_taint = set(self.global_tainted)
                saved_attr_taint = set(self.attr_tainted)
                self._active_return_taint = None
                try:
                    self._secret_walk_stmts(
                        stmt.body,
                        pt,
                        set(be),
                        dict(const_strings),
                        dict(const_str_vars),
                        depth + 1,
                    )
                    hit = self.reason is not None
                finally:
                    self.reason = saved_reason
                    self._active_return_taint = saved_ret
                    self.func_return_taint = saved_ret_taint
                    self.method_return_taint = saved_method_ret
                    self.func_sink_params = saved_sink_params
                    self.global_tainted = saved_global_taint
                    self.attr_tainted = saved_attr_taint
                if hit:
                    sink_params.add(pname)
                    if idx is not None:
                        sink_params.add(idx)
            if sink_params:
                self.func_sink_params[stmt.name] = sink_params

    def check(self, tree: ast.Module) -> str | None:
        self._prescan(tree)
        self._check_whole_env(tree)
        if self.reason is not None:
            return self.reason
        # Fixed-point named-secret taint passes (up to 6) so multi-hop helper chains, forward
        # references, globals, and class attributes/methods all propagate (F22).
        for _ in range(6):
            before = (
                len(self.func_return_taint),
                len(self.method_return_taint),
                len(self.func_sink_params),
                len(self.global_tainted),
                len(self.attr_tainted),
            )
            self._secret_walk_stmts(
                tree.body,
                set(self.global_tainted),
                set(self.module_env_objs),
                dict(self.const_strings),
                {},
            )
            if self.reason is not None:
                return self.reason
            after = (
                len(self.func_return_taint),
                len(self.method_return_taint),
                len(self.func_sink_params),
                len(self.global_tainted),
                len(self.attr_tainted),
            )
            if after == before:
                break
        return None


_PEP758_EXCEPT = re.compile(
    r"^([ \t]*except\*?[ \t]+)([^:(\n]+,[^:(\n]+?)([ \t]*(?:as[ \t]+\w+)?[ \t]*:)",
    re.MULTILINE,
)


def _main_floor_check_code(prog: str, code: str) -> str | None:
    """Baseline rule from ``main``: refuse when code prints and references the whole environment
    or a named secret without a reduction. Kept as an additive floor behind ``_PyEnvAnalyzer``
    so nothing ``main`` refused can regress."""
    if CODE_PRINTS.search(code) and not CODE_REDUCED.search(code):
        bare = CODE_ASSIGNED.sub("=", CODE_STRING.sub("''", code))
        if CODE_IMPORT_ENVIRON.search(bare):
            bare = CODE_BARE_ENVIRON.sub("os.environ", CODE_IMPORT_ENVIRON.sub("", bare))
        if CODE_WHOLE.search(bare):
            return f"`{prog}` code prints the whole environment"
        named = CODE_NAMED.findall(code) + CODE_GET.findall(code)
        if any(secret(n) for n in named):
            return f"`{prog}` code prints a variable that looks like a secret"
    return None


def _python_has_only_safe_env_uses_for_floor(
    analyzer: _PyEnvAnalyzer, tree: ast.Module, floor_reason: str
) -> bool:
    """Whether ``_PyEnvAnalyzer`` proved an explicit spec-allowed pattern that ``main``'s coarse
    regex floor would falsely refuse:
    - names-only reads (``for k in os.environ: print(k)``, ``sorted(os.environ)``, ``.keys()``,
      ``' '.join(os.environ)``, ``[k for k, v in os.environ.items() if v]``) with NO value dump;
    - presence checks (``k in os.environ``, ``'set' if os.environ.get(SECRET) else 'unset'``);
    - process-spawning ``execve``/``execvpe``/``spawnve``/``spawnvpe``/``posix_spawn*`` calls;
    - named secrets used strictly in non-printing HTTP/subprocess headers (F12).
    """
    if "whole environment" in floor_reason:
        # Names-only exception: reads env names, never looks up values by unknown/env key,
        # and passed _PyEnvAnalyzer's default-deny whole-env check.
        if analyzer.reads_env_names:
            return True
        all_env = set(analyzer.module_env_objs)
        for node in ast.walk(tree):
            # Process-spawning exception (e.g. `print('starting'); os.execvpe(..., os.environ)`).
            if isinstance(node, ast.Call) and _call_attr(node.func) in _PY_PROCESS_SPAWN_CALLEES:
                return True
            # Presence check exception (e.g. `k in os.environ`, `k not in os.environ`).
            if (
                isinstance(node, ast.Compare)
                and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)
                and any(analyzer._is_env_obj(comp, all_env) for comp in node.comparators)
            ):
                return True
            # Names-only comprehension/loop over `.items()` where `_PyEnvAnalyzer` already proved
            # every value reference stayed inside a reduction (e.g. `[k for k, v in os.environ.items() if v]`).
            if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and (
                analyzer._is_env_items_call(node.iter, all_env)
            ):
                return True
        return False
    # Named-secret exception: allow only if the file uses a non-printing HTTP/subprocess call
    # (e.g. `curl -s -H ...` or `urlopen(...)`, F12) or a truthiness/presence check
    # (`'set' if os.environ.get(...) else 'unset'`) and `_PyEnvAnalyzer` proved no secret reaches
    # any sink.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            attr = _call_attr(node.func)
            if attr in ARGV_CALLS or attr == "urlopen":
                return True
        if isinstance(node, (ast.IfExp, ast.If)) and any(
            isinstance(sub, (ast.Subscript, ast.Call))
            and (
                (isinstance(sub, ast.Subscript) and analyzer._is_env_obj(sub.value, set()))
                or (
                    isinstance(sub, ast.Call)
                    and _call_attr(sub.func) in (_PY_ENV_LOOKUP_ATTRS | {"getenv"})
                )
            )
            for sub in ast.walk(node.test)
        ):
            return True
    return False


def _python_check_env(prog: str, code: str) -> object:
    """Analyze Python ``code`` via AST for whole-env or secret-value output, with ``main``'s
    baseline rule layered as an additive floor.

    Returns a refusal reason string, ``None`` if clean, or ``_UNPARSED`` if ``code`` is not valid
    Python (so the caller falls back to regex checks).
    """
    dedented = textwrap.dedent(code)
    try:
        tree = ast.parse(dedented)
    except SyntaxError:
        normalized = _PEP758_EXCEPT.sub(r"\1(\2)\3", dedented)
        if normalized == dedented:
            return _UNPARSED
        try:
            tree = ast.parse(normalized)
        except (SyntaxError, ValueError, MemoryError, RecursionError):
            return _UNPARSED
    except (ValueError, MemoryError, RecursionError):
        return _UNPARSED
    analyzer = _PyEnvAnalyzer(prog, code)
    res = analyzer.check(tree)
    if res is not None:
        return res
    floor = _main_floor_check_code(prog, code)
    if floor is not None and not _python_has_only_safe_env_uses_for_floor(analyzer, tree, floor):
        return floor
    return None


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
    js_aliases.extend(
        (m.start(), m.end(), m.group(1) or "env") for m in _JS_IMPORT_ENV_ALIAS.finditer(cleaned)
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
        or _RUBY_DYNAMIC_ENV_FETCH.search(cleaned)
        or _PHP_DYNAMIC_GETENV.search(cleaned)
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


def _attached_code(prog: str, arg: str) -> tuple[str, bool] | None:
    """Extract inline code attached directly to a short code flag (e.g. ``python3 -c'...'``
    or ``perl -e'print %ENV'``) when ``arg`` is not a plain flag cluster."""
    if len(arg) <= 2 or not arg.startswith("-") or arg.startswith("--"):
        return None
    if re.fullmatch(r"-[a-zA-Z]{2,}", arg):
        return None
    prefix = arg[:2]
    if prog.startswith("python") and prefix == "-c":
        return arg[2:], False
    if prog == "perl" and prefix in ("-e", "-E"):
        return arg[2:], False
    if prog in ("node", "nodejs", "ruby") and prefix in ("-e", "-p"):
        return arg[2:], prefix == "-p"
    if prog == "php" and prefix == "-r":
        return arg[2:], False
    return None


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
        if (attached := _attached_code(prog, a)) is not None:
            return [attached]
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
                elif tok.startswith("-") and tok != "-":
                    i += 1
                else:
                    break
            inner = rest[i:]
            if not inner:
                return []
            if inner[0] == "-" or inner[0].endswith(".py"):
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
        if ASSIGN_VALUE.fullmatch(rest[0]):
            rest = rest[1:]
            continue
        if head in STRIP_LEADING_WRAPPERS:
            candidate = [head, *rest[1:]]
            stripped, _, _ = strip_leading(candidate, None)
            if not stripped:
                return ["env"] if any(Path(w).name == "env" for w in candidate) else []
            if stripped == candidate:
                break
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
_INLINE_PRINT_TO_FILE = re.compile(
    rf"""\b(?:printf|echo(?:\s+-[neE]+)*)\s+(?P<str>{_QSTR})\s*>>?\s*(?:'([^'\n]+)'|"([^"\n]+)"|([^\s;&|<>]+))"""
)


def inline_heredoc_files(command: str) -> dict[str, str]:
    """Map filenames written inline in ``command`` via heredoc (``cat > new.py <<'EOF'``) or
    ``printf``/``echo`` redirection (``printf '...' > new.py``) to their content so a subsequent
    ``python3 new.py`` in the same command is inspected (F7, F15)."""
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
        else:
            for m in _INLINE_PRINT_TO_FILE.finditer(cleaned_line):
                body = _unquote(m.group("str"))
                target = m.group(2) or m.group(3) or m.group(4)
                if target:
                    files[target] = body
                    files[Path(target).name] = body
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
