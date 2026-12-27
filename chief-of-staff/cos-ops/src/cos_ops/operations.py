"""Typed, path-jailed, shell-less control-plane operations for Chief of Staff.

Security invariants:
- Zero shell or child-process execution (never imports or invokes any process launcher).
- Every filesystem read/write is jailed under ``cos_home`` via resolved path containment.
- ``cos_start_gate_check`` unconditionally denies ``role == "verifier"`` and ``role == "worker"``.
- ``cos_board_update`` and ``cos_on_duty_set`` lock and check sha256 ``expected_etag`` atomically.
- Registry tools only access allowlisted ``*.registry`` files in their one line format,
  taking ``<registry>.lock`` via ``fcntl.flock``.
- Optional ``cos_tracker_read`` / ``cos_tracker_issue`` only call allowlisted read and
  issue create/comment/label REST endpoints with POST redirects refused.
- GitHub's token comes from the environment or gh's hosts file, read outside the jail like
  Omnigent's ``auth_tokens.json``; a tracker write with none refuses before any request.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from cos_ops import _standalone

# Import sibling chief-of-staff scripts when running inside the plugin tree;
# fall back to the vendored copies (byte-for-byte synced) + zero-subprocess
# start_gate_refusals when installed as an isolated wheel.
_SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "skills" / "chief-of-staff" / "scripts"
_VENDORED_DIR = Path(__file__).resolve().parent / "_vendored"
if _SCRIPTS_DIR.is_dir():
    if str(_SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS_DIR))
    import cos_values as _cos_values
    import decisions as _decisions
    import rules as _rules
    import start_gate as _start_gate

    _VALUES_KEYS = _cos_values.KEYS
    _LOAD_VALUES = _cos_values.load
    _START_GATE_REFUSALS = _start_gate.refusals
    _APPEND_DECISION = _decisions.append
    _DIGEST_DECISIONS = _decisions.digest
    _MARK_SENT_DECISIONS = _decisions.mark_sent
    _LIST_RULES = _rules.list_rules
    _ACTIVE_RULES = _rules.active_rules
    _RULES_SCOPE_RE = _rules.SCOPE_RE
else:
    if str(_VENDORED_DIR) not in sys.path:
        sys.path.insert(0, str(_VENDORED_DIR))
    import cos_values as _cos_values  # type: ignore[no-redef]
    import decisions as _decisions  # type: ignore[no-redef]
    import rules as _rules  # type: ignore[no-redef]

    _VALUES_KEYS = _cos_values.KEYS
    _LOAD_VALUES = _cos_values.load
    _START_GATE_REFUSALS = _standalone.start_gate_refusals
    _APPEND_DECISION = _decisions.append
    _DIGEST_DECISIONS = _decisions.digest
    _MARK_SENT_DECISIONS = _decisions.mark_sent
    _LIST_RULES = _rules.list_rules
    _ACTIVE_RULES = _rules.active_rules
    _RULES_SCOPE_RE = _rules.SCOPE_RE

BOARD_SIZE_WARNING_BYTES = 4096
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_GITHUB_API_BASE = "https://api.github.com"


class CosOpsError(ValueError):
    """Base error for typed cos-ops tool failures."""


class SecurityError(CosOpsError):
    """Raised when a path escapes the jail or a forbidden operation is attempted."""


class ConflictError(CosOpsError):
    """Raised when optimistic etag locking fails on a board or on-duty update."""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _jail_path(candidate: Path, jail_root: Path) -> Path:
    """Resolve *candidate* and verify it stays strictly inside *jail_root*."""
    root = jail_root.resolve()
    resolved = candidate.resolve()
    if resolved != root and not resolved.is_relative_to(root):
        raise SecurityError(f"Path '{candidate}' escapes configured cos_home jail.")
    return resolved


def _validate_repo(repo: str) -> str:
    cleaned = repo.strip()
    if not _REPO_RE.match(cleaned) or ".." in cleaned:
        raise SecurityError(f"Invalid repository identifier {repo!r} (expected 'owner/name').")
    return cleaned


@contextlib.contextmanager
def _file_lock(lock_path: Path) -> Iterator[None]:
    """Acquire an exclusive advisory lock on *lock_path*."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _extract_markdown_section(text: str, heading: str) -> str | None:
    pattern = re.compile(rf"^##\s+{re.escape(heading.strip())}\s*$", re.MULTILINE)
    match = pattern.search(text)
    if not match:
        return None
    start = match.end()
    next_heading = re.search(r"^##\s+", text[start:], re.MULTILINE)
    end = start + next_heading.start() if next_heading else len(text)
    return text[start:end].strip()


def _replace_markdown_section(text: str, heading: str, new_body: str) -> str:
    heading_line = f"## {heading.strip()}"
    pattern = re.compile(rf"^##\s+{re.escape(heading.strip())}\s*$", re.MULTILINE)
    match = pattern.search(text)
    body = new_body.strip()
    replacement_block = f"{heading_line}\n\n{body}\n" if body else f"{heading_line}\n"
    if not match:
        sep = "\n\n" if text.strip() else ""
        return text.rstrip() + sep + replacement_block
    next_heading = re.search(r"^##\s+", text[match.end() :], re.MULTILINE)
    end = match.end() + next_heading.start() if next_heading else len(text)
    prefix = text[: match.start()]
    suffix = text[end:]
    if suffix and not replacement_block.endswith("\n\n"):
        replacement_block += "\n"
    return prefix + replacement_block + suffix


class _NoPostRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects on POST so a 301/302/303 never silently degrades to GET."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.get_method().upper() == "POST":
            raise CosOpsError(
                f"Refusing HTTP {code} redirect on POST {req.full_url} -> {newurl}; "
                "verify repository name before retrying."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_HTTP_OPENER = urllib.request.build_opener(_NoPostRedirectHandler())


def _default_http_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    body: dict[str, Any] | None = None,
) -> dict[str, Any] | list[Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _HTTP_OPENER.open(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise CosOpsError(f"HTTP {method} {url} failed with status {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise CosOpsError(f"HTTP request failed: {exc.reason}") from exc


HttpJsonCallable = Callable[..., dict[str, Any] | list[Any]]


def _parse_registry_line(line: str) -> dict[str, Any]:
    """Parse one registry line: ``<session>=<report>\\t<brief>...\\tfollow``."""
    parts = line.split("\t")
    head = parts[0]
    if "=" in head:
        session_id, report = head.split("=", 1)
    else:
        session_id, report = head, ""
    rest = parts[1:]
    follow = bool(rest and rest[-1] == "follow")
    meta = rest[:-1] if follow else rest
    return {
        "session_id": session_id,
        "report": report,
        "brief": meta[0] if meta else "",
        "follow": follow,
    }


def _format_registry_line(session_id: str, report: str, brief: str) -> str:
    head = f"{session_id}={report}" if report else f"{session_id}="
    fields = [head]
    if brief:
        fields.append(brief)
    fields.append("follow")
    return "\t".join(fields)


# what cos_registry_list returns of portfolio.py's state file unless asked for its history
_REGISTRY_STATE_LIVE = ("cards", "attention")


def _omnigent_auth_tokens_path() -> Path:
    data_dir = os.environ.get("OMNIGENT_DATA_DIR")
    base = Path(data_dir).expanduser() if data_dir else Path.home() / ".omnigent"
    return base / "auth_tokens.json"


def _load_omnigent_stored_token(server: str, auth_tokens_path: Path | None = None) -> str:
    """Load a non-expired bearer token for *server* from Omnigent's auth_tokens.json."""
    path = auth_tokens_path if auth_tokens_path is not None else _omnigent_auth_tokens_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return ""
    except ValueError:
        return ""
    if not isinstance(raw, dict):
        return ""
    normalized = server.rstrip("/")
    entry = raw.get(normalized)
    if entry is None:
        for key, val in raw.items():
            if isinstance(key, str) and key.rstrip("/") == normalized:
                entry = val
                break
    if not isinstance(entry, dict):
        return ""
    token = entry.get("token")
    if not isinstance(token, str) or not token.strip():
        return ""
    expires_at = entry.get("expires_at")
    if (
        isinstance(expires_at, (int, float))
        and not isinstance(expires_at, bool)
        and expires_at < time.time()
    ):
        return ""
    return token.strip()


def _gh_hosts_path() -> Path:
    """gh's own hosts file, where ``gh auth login --insecure-storage`` keeps its token."""
    if config_dir := os.environ.get("GH_CONFIG_DIR"):
        return Path(config_dir).expanduser() / "hosts.yml"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "gh" / "hosts.yml"


def _load_gh_hosts_token(path: Path | None = None, host: str = "github.com") -> str:
    """The token gh's hosts file holds for *host*, read as a file since cos-ops starts no
    process (so never ``gh auth token``): the host's ``oauth_token``, else its active user's
    under ``users``. Empty when the file is missing, unreadable or names none, as it does for
    a token gh keeps in the OS keyring (#4351)."""
    path = path if path is not None else _gh_hosts_path()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (
        OSError,
        UnicodeDecodeError,
        yaml.YAMLError,
    ):  # missing, unreadable, not UTF-8 or no YAML
        return ""
    entry = raw.get(host) if isinstance(raw, dict) else None
    if not isinstance(entry, dict):
        return ""
    token = entry.get("oauth_token")
    if not (isinstance(token, str) and token.strip()):
        users = entry.get("users")
        user = users.get(entry.get("user")) if isinstance(users, dict) else None
        token = user.get("oauth_token") if isinstance(user, dict) else None
    return token.strip() if isinstance(token, str) else ""


@dataclass
class CosOpsContext:
    home: Path
    values_file: Path | None = None
    enable_tracker: bool = False
    github_token_env: str = "GITHUB_COS_TOKEN"
    http_json: HttpJsonCallable = _default_http_json
    auth_tokens_path: Path | None = None
    gh_hosts_path: Path | None = None

    def load_values(self) -> Any:
        return _LOAD_VALUES(self.values_file, home=self.home)

    def _board_path(self, values: Any) -> Path:
        raw = values.path("board")
        if raw is None:
            raw = self.home / "chief-of-staff.md"
        return _jail_path(Path(raw), self.home)

    def _decisions_path(self, values: Any) -> Path:
        raw = values.path("decisions.file")
        if raw is None:
            raw = self.home / "decisions.md"
        return _jail_path(Path(raw), self.home)

    def _default_registry_path(self, values: Any) -> Path:
        raw = values.path("registry")
        if raw is None:
            raw = self.home / "leads.registry"
        return _jail_path(Path(raw), self.home)

    def _registry_path(self, values: Any, registry: str | None = None) -> Path:
        default_reg = self._default_registry_path(values)
        if not registry:
            return default_reg
        cleaned = registry.strip()
        if (
            not cleaned
            or "/" in cleaned
            or "\\" in cleaned
            or ".." in cleaned
            or cleaned in (".", "..")
        ):
            raise SecurityError(f"Invalid registry name {registry!r}.")
        allowed_names = {default_reg.name}
        for mgr in values.get("managers") or []:
            if isinstance(mgr, dict) and isinstance(mgr.get("registry"), str):
                allowed_names.add(Path(mgr["registry"]).name)
        if not cleaned.endswith(".registry") and cleaned not in allowed_names:
            raise SecurityError(
                f"Registry name {registry!r} is forbidden: must end with '.registry' or match a configured registry."
            )
        candidate = default_reg.parent / cleaned
        if candidate.is_symlink():
            raise SecurityError(f"Registry path '{candidate}' cannot be a symlink.")
        jailed = _jail_path(candidate, self.home)
        if jailed.exists() and jailed.is_dir():
            raise SecurityError(f"Registry path '{candidate}' is a directory.")
        return jailed

    def _on_duty_path(self) -> Path:
        return _jail_path(self.home / "on-duty.json", self.home)

    def _github_token(self) -> str:
        """The GitHub token, first found: ``github_token_env``, ``GH_TOKEN``, ``GITHUB_TOKEN``,
        then gh's hosts file, so a stdio MCP server whose runner exports no token still finds
        the one gh logged in with (#4351)."""
        for name in (self.github_token_env, "GH_TOKEN", "GITHUB_TOKEN"):
            if token := (os.environ.get(name) or "").strip():
                return token
        return _load_gh_hosts_token(self.gh_hosts_path)

    def _github_headers(self, *, write: bool = False) -> dict[str, str]:
        """GitHub request headers; a read without a token goes unauthenticated (a public repo's
        answers), a write refuses here rather than send a request GitHub answers 401."""
        token = self._github_token()
        if write and not token:
            raise CosOpsError(
                f"No GitHub token: set {self.github_token_env}, GH_TOKEN or GITHUB_TOKEN in the "
                f"cos-ops MCP server's environment, or log gh in with its token in "
                f"{self.gh_hosts_path or _gh_hosts_path()} (gh auth login --insecure-storage): "
                "a token gh keeps in the OS keyring is out of reach of cos-ops, which starts no "
                "process."
            )
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "cos-ops/0.1.0",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    @staticmethod
    def _normalize_host_row(raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise CosOpsError(f"Host row must be an object, got {raw!r}.")
        caps = raw.get("capabilities")
        caps = [] if caps is None else caps
        if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
            raise CosOpsError(f"Host {raw.get('name')!r}: capabilities must be a list of strings.")
        placement = raw.get("placement")
        placement = "auto" if placement is None else placement
        if not (isinstance(placement, str) and placement in ("auto", "manual")):
            raise CosOpsError(
                f"Host {raw.get('name')!r}: placement must be 'auto' or 'manual', not {placement!r}."
            )
        return {
            "name": str(raw.get("name") or ""),
            "host_id": str(raw.get("host_id") or "").removeprefix("host_"),
            "status": raw.get("status"),
            "capabilities": list(caps),
            "placement": placement,
            "max_load": raw.get("max_load"),
        }

    def _load_hosts(self, values: Any, hosts_json: str | None) -> list[dict[str, Any]] | None:
        """Load host registry rows without spawning any external process."""
        if hosts_json:
            jailed = _jail_path(Path(hosts_json), self.home)
            raw = json.loads(jailed.read_text(encoding="utf-8"))
            rows = raw.get("hosts", raw) if isinstance(raw, dict) else raw
            if not isinstance(rows, list):
                raise CosOpsError("hosts_json must contain a list or {'hosts': [...]} object.")
            return [self._normalize_host_row(r) for r in rows]
        server = values.get("server")
        if not server:
            return None
        url = f"{str(server).rstrip('/')}/v1/hosts"
        headers = {"Accept": "application/json"}
        # OMNIGENT_RUNNER_TOKEN is the token the runner gives a session, the only one a
        # restricted session holds: it has no login of its own in auth_tokens.json (#4400)
        token = (
            os.environ.get("OMNIGENT_TOKEN")
            or os.environ.get("OMNIGENT_API_TOKEN")
            or os.environ.get("OMNIGENT_RUNNER_TOKEN")
            or _load_omnigent_stored_token(str(server), self.auth_tokens_path)
            or ""
        ).strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        raw = self.http_json("GET", url, headers=headers)
        rows = raw.get("hosts", raw) if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            raise CosOpsError(f"Unexpected host registry payload from {url}.")
        return [self._normalize_host_row(r) for r in rows]

    # ── 1. cos_values_get ──────────────────────────────────────────────────

    def cos_values_get(self, *, key: str | None = None) -> dict[str, Any]:
        values = self.load_values()
        if key:
            return {"key": key, "value": values.get(key), "is_set": values.is_set(key)}
        return {"values": {name: values.get(name) for name in _VALUES_KEYS}}

    # ── 2. cos_start_gate_check ────────────────────────────────────────────

    def cos_start_gate_check(
        self,
        *,
        repo: str,
        host: str,
        role: str | None = None,
        agent: str | None = None,
        registry: str | None = None,
        owner_requested: bool = False,
        hosts_json: str | None = None,
    ) -> dict[str, Any]:
        reasons: list[str] = []
        cleaned_role = str(role).strip() if role is not None else ""
        role_stem = Path(cleaned_role).stem.lower() if cleaned_role else ""
        if role_stem in ("verifier", "worker"):
            reasons.append(
                f"CoS capability contract hard-denies dispatching {role_stem} sessions directly "
                "(leads stay top-level under their Project and spawn their own workers/verifiers)."
            )
            return {"allowed": False, "reasons": reasons}
        values = self.load_values()
        hosts = self._load_hosts(values, hosts_json)
        reasons.extend(
            _START_GATE_REFUSALS(
                values,
                repo=repo,
                host=host,
                owner_requested=owner_requested,
                registry=registry,
                role=cleaned_role or None,
                agent=agent,
                hosts=hosts,
            )
        )
        return {"allowed": not reasons, "reasons": reasons}

    # ── 3. cos_board_read ──────────────────────────────────────────────────

    def cos_board_read(
        self,
        *,
        section: str | None = None,
        include_console_digest: bool = False,
    ) -> dict[str, Any]:
        values = self.load_values()
        board = self._board_path(values)
        content = board.read_text(encoding="utf-8") if board.exists() else ""
        etag = _sha256_text(content)
        result: dict[str, Any] = {
            "exists": board.exists(),
            "etag": etag,
            "size_bytes": len(content.encode("utf-8")),
            "content": _extract_markdown_section(content, section) if section else content,
        }
        if include_console_digest:
            state_path = _jail_path(
                self._default_registry_path(values).with_suffix(".state.json"), self.home
            )
            if state_path.exists():
                result["console_digest"] = json.loads(state_path.read_text(encoding="utf-8"))
            else:
                result["console_digest"] = None
        return result

    # ── 4. cos_board_update ────────────────────────────────────────────────

    def cos_board_update(
        self,
        *,
        content: str,
        expected_etag: str,
        section: str | None = None,
    ) -> dict[str, Any]:
        values = self.load_values()
        board = self._board_path(values)
        lock_path = _jail_path(board.with_name(f".{board.name}.lock"), self.home)
        with _file_lock(lock_path):
            current = board.read_text(encoding="utf-8") if board.exists() else ""
            current_etag = _sha256_text(current)
            if expected_etag != current_etag:
                raise ConflictError(
                    f"Board etag mismatch: expected {expected_etag!r}, current is {current_etag!r}. "
                    "Re-read the board before retrying."
                )
            updated = _replace_markdown_section(current, section, content) if section else content
            _atomic_write_text(board, updated)
        size_bytes = len(updated.encode("utf-8"))
        warning = (
            f"Board size ({size_bytes} bytes) exceeds {BOARD_SIZE_WARNING_BYTES} bytes; keep it concise."
            if size_bytes > BOARD_SIZE_WARNING_BYTES
            else None
        )
        return {
            "updated": True,
            "etag": _sha256_text(updated),
            "size_bytes": size_bytes,
            "size_warning": warning,
        }

    # ── 5. cos_decision_log ────────────────────────────────────────────────

    def _jail_decision_write_paths(self, log_path: Path, ts: str) -> Path:
        """Jail *log_path*, its advisory lock path, and its monthly JSONL target for *ts*."""
        _jail_path(log_path, self.home)
        lock_path = log_path.parent / f".{_decisions._base_stem(log_path)}.lock"
        _jail_path(lock_path, self.home)
        return _jail_path(_decisions.monthly_path(log_path, ts), self.home)

    def _jail_decision_read_paths(self, log_path: Path) -> None:
        """Jail *log_path* and every discovered monthly JSONL file beside it."""
        _jail_path(log_path, self.home)
        for monthly in _decisions.discover_monthly_files(log_path):
            _jail_path(monthly, self.home)

    def cos_decision_log(
        self,
        *,
        what: str,
        why: str,
        undo: str,
        by: str = "",
        actor: str | None = None,
        scope: str | None = None,
        kind: str | None = None,
        ref: str = "",
        refs: list[str] | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        values = self.load_values()
        log_path = self._decisions_path(values)
        try:
            ts = _decisions._now(now)
        except _decisions.LogError as exc:
            raise CosOpsError(str(exc)) from exc
        written = self._jail_decision_write_paths(log_path, ts)
        try:
            entry = _APPEND_DECISION(
                log_path,
                what=what,
                why=why,
                undo=undo,
                by=by,
                actor=actor,
                scope=scope,
                kind=kind,
                ref=ref,
                refs=refs,
                now=ts,
            )
        except _decisions.LogError as exc:
            raise CosOpsError(str(exc)) from exc
        return {
            "logged": True,
            "ts": entry.time,
            "time": entry.time,
            "actor": entry.actor,
            "scope": entry.scope,
            "kind": entry.kind,
            "summary": entry.what,
            "what": entry.what,
            "why": entry.why,
            "undo": entry.undo,
            "refs": entry.refs,
            "file": str(written.relative_to(self.home.resolve())),
        }

    # ── 6. cos_decision_digest ─────────────────────────────────────────────

    def cos_decision_digest(
        self,
        *,
        all_entries: bool = False,
        mark_sent_via: str | None = None,
        format: str = "markdown",
        now: str | None = None,
    ) -> dict[str, Any]:
        if format not in ("markdown", "html"):
            raise CosOpsError(
                f"Unsupported digest format {format!r} (expected 'markdown' or 'html')."
            )
        values = self.load_values()
        log_path = self._decisions_path(values)
        self._board_path(values)
        self._jail_decision_read_paths(log_path)
        ts: str | None = None
        if mark_sent_via:
            try:
                ts = _decisions._now(now)
            except _decisions.LogError as exc:
                raise CosOpsError(str(exc)) from exc
            self._jail_decision_write_paths(log_path, ts)
        try:
            if format == "html":
                draft = _decisions.digest_as_html(values, include_sent=all_entries, forks=[])
            else:
                draft = _DIGEST_DECISIONS(values, include_sent=all_entries)
            marked = False
            if mark_sent_via:
                _MARK_SENT_DECISIONS(log_path, mark_sent_via, now=ts)
                marked = True
        except _decisions.LogError as exc:
            raise CosOpsError(str(exc)) from exc
        return {"digest": draft, "format": format, "marked_sent": marked}

    # ── 7. cos_registry_list ───────────────────────────────────────────────

    def cos_registry_list(
        self, *, registry: str | None = None, include_history: bool = False
    ) -> dict[str, Any]:
        """The registry's entries and its live state. By default the state is only its open
        ``cards`` and its ``attention`` queue: the full file, with its ``events`` history, can
        run to about 1 MB, past what an MCP tool result carries (#4400). ``include_history``
        returns the whole state file."""
        values = self.load_values()
        reg_path = self._registry_path(values, registry=registry)
        entries: list[dict[str, Any]] = []
        if reg_path.exists():
            for raw_line in reg_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                entries.append(_parse_registry_line(line))
        state_path = _jail_path(reg_path.with_suffix(".state.json"), self.home)
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else None
        if isinstance(state, dict) and not include_history:
            state = {key: state[key] for key in _REGISTRY_STATE_LIVE if key in state}
        return {"entries": entries, "state": state}

    # ── 8. cos_registry_update ─────────────────────────────────────────────

    def cos_registry_update(
        self,
        *,
        action: str,
        session_id: str,
        report: str = "",
        brief: str = "",
        registry: str | None = None,
    ) -> dict[str, Any]:
        if action not in ("follow", "unfollow"):
            raise CosOpsError(
                f"Unsupported registry action {action!r} (expected 'follow' or 'unfollow')."
            )
        if any(ch in session_id for ch in ("\n", "\r", "\t", "=")):
            raise CosOpsError("Invalid session_id.")
        cleaned_id = session_id.strip()
        if not cleaned_id:
            raise CosOpsError("Invalid session_id.")
        clean_report = " ".join(report.split())
        clean_brief = " ".join(brief.split())
        if action == "follow" and not clean_report:
            raise CosOpsError("action='follow' requires a non-empty 'report' path.")

        values = self.load_values()
        reg_path = self._registry_path(values, registry=registry)
        lock_path = _jail_path(Path(f"{reg_path}.lock"), self.home)
        with _file_lock(lock_path):
            existing_lines = (
                reg_path.read_text(encoding="utf-8").splitlines() if reg_path.exists() else []
            )
            kept: list[str] = []
            found = False
            for line in existing_lines:
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    parsed = _parse_registry_line(stripped)
                    if parsed["session_id"] == cleaned_id:
                        found = True
                        continue
                kept.append(line)
            if action == "follow":
                kept.append(_format_registry_line(cleaned_id, clean_report, clean_brief))
            _atomic_write_text(reg_path, ("\n".join(kept) + "\n") if kept else "")
        return {"action": action, "session_id": cleaned_id, "previously_present": found}

    # ── 8b. cos_on_duty_get / cos_on_duty_set ──────────────────────────────

    def cos_on_duty_get(self) -> dict[str, Any]:
        path = self._on_duty_path()
        raw = path.read_text(encoding="utf-8") if path.exists() else ""
        data = json.loads(raw) if raw.strip() else {}
        return {
            "exists": path.exists(),
            "etag": _sha256_text(raw),
            "session_id": data.get("session_id"),
            "updated_at": data.get("updated_at"),
            "reason": data.get("reason", ""),
        }

    def cos_on_duty_set(
        self,
        *,
        session_id: str | None,
        expected_etag: str,
        reason: str = "",
    ) -> dict[str, Any]:
        """Atomically update or clear the single replaceable async event sink target."""
        path = self._on_duty_path()
        lock_path = _jail_path(path.with_name(f".{path.name}.lock"), self.home)
        cleaned_id: str | None = None
        if session_id is not None:
            if any(ch in session_id for ch in ("\n", "\r", "\t")):
                raise CosOpsError("Invalid on-duty session_id.")
            if session_id.strip():
                cleaned_id = session_id.strip()
        with _file_lock(lock_path):
            current_raw = path.read_text(encoding="utf-8") if path.exists() else ""
            current_etag = _sha256_text(current_raw)
            if expected_etag != current_etag:
                raise ConflictError(
                    f"on-duty etag mismatch: expected {expected_etag!r}, current is {current_etag!r}. "
                    "Re-read on-duty state before retrying."
                )
            payload = {
                "session_id": cleaned_id,
                "updated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "reason": " ".join(reason.split()),
            }
            serialized = json.dumps(payload, indent=2, sort_keys=True) + "\n"
            _atomic_write_text(path, serialized)
        return {
            "updated": True,
            "etag": _sha256_text(serialized),
            **payload,
        }

    # ── 8c. cos_rules_list / cos_rules_active / cos_rules_update ───────────

    def _validate_rule_scope(self, scope: str) -> str:
        cleaned = scope.strip()
        if not cleaned or ".." in cleaned or "/" in cleaned or "\\" in cleaned:
            raise SecurityError(f"Invalid rule scope {scope!r}.")
        if not _RULES_SCOPE_RE.match(cleaned):
            raise CosOpsError(f"Invalid rule scope {scope!r}.")
        if cleaned != "global":
            _jail_path(self.home / "projects" / cleaned / "rules.yml", self.home)
        return cleaned

    def _jail_rule_files(self) -> list[tuple[Path, str | None]]:
        """Validate resolved-path containment for every rule ledger file under cos_home."""
        _jail_path(self.home / "rules.yml", self.home)
        projects_dir = self.home / "projects"
        if projects_dir.exists() or projects_dir.is_symlink():
            _jail_path(projects_dir, self.home)
        discovered = _rules.discover_rule_files(self.home)
        jailed: list[tuple[Path, str | None]] = []
        for path, expected_scope in discovered:
            jailed.append((_jail_path(path, self.home), expected_scope))
        return jailed

    def _write_rule_ledger(
        self,
        path: Path,
        entries: list[Any],
        container_kind: str,
        wrapper: dict[str, Any] | None,
    ) -> None:
        jailed = _jail_path(path, self.home)
        if container_kind == "list":
            _rules._atomic_write_yaml(jailed, entries)
        else:
            payload = dict(wrapper or {})
            payload["rules"] = entries
            _rules._atomic_write_yaml(jailed, payload)

    def _configured_decisions_path(self) -> Path | None:
        """Return jailed ``decisions.file`` if explicitly configured in values, else None."""
        try:
            values = self.load_values()
            if values.is_set("decisions.file"):
                return self._decisions_path(values)
        except Exception:  # noqa: BLE001 — keep rules mutations standalone when values lack decisions
            return None
        return None

    def _emit_rule_policy_decision(
        self,
        *,
        scope: str,
        summary: str,
        why: str,
        undo: str,
        refs: list[str],
        now_dt: datetime,
    ) -> None:
        dec_path = self._configured_decisions_path()
        if dec_path is None:
            return
        ts_str = _rules._iso_z(now_dt)
        self._jail_decision_write_paths(dec_path, ts_str)
        try:
            _rules.emit_policy_decision(
                dec_path,
                scope=scope,
                summary=summary,
                why=why,
                undo=undo,
                actor="cos",
                refs=refs,
                now=ts_str,
            )
        except _decisions.LogError as exc:
            raise CosOpsError(str(exc)) from exc

    def cos_rules_list(
        self,
        *,
        scope: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        """List all parsed rules under the jailed cos_home (optionally filtered by scope)."""
        self._jail_rule_files()
        cleaned_scope = self._validate_rule_scope(scope) if scope is not None else None
        try:
            return _LIST_RULES(self.home, scope=cleaned_scope, now=now)
        except ValueError as exc:
            raise CosOpsError(str(exc)) from exc

    def cos_rules_active(
        self,
        *,
        scope: str,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Return inherited active rules (global + scope) with read-time expiry filtering."""
        _jail_path(self.home / "rules.yml", self.home)
        cleaned_scope = self._validate_rule_scope(scope)
        if cleaned_scope != "global":
            _jail_path(self.home / "projects" / cleaned_scope / "rules.yml", self.home)
        try:
            active = _ACTIVE_RULES(self.home, scope=cleaned_scope, now=now)
        except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
            raise CosOpsError(str(exc)) from exc
        return {"scope": cleaned_scope, "rules": active}

    def cos_rules_update(
        self,
        *,
        action: str,
        id: str | None = None,
        scope: str | None = None,
        kind: str | None = None,
        rule: str | None = None,
        source: str | None = None,
        expires: str | None = None,
        until_closed: str | None = None,
        supersedes: list[str] | None = None,
        confirmed_at: str | None = None,
        ttl_override: str | None = None,
        reason: str | None = None,
        now: str | None = None,
    ) -> dict[str, Any]:
        """Add, update, retire, or supersede a typed rule with full schema validation."""
        if action not in ("add", "update", "retire", "supersede"):
            raise CosOpsError(
                f"Unsupported rules action {action!r} (expected 'add', 'update', 'retire', or 'supersede')."
            )
        try:
            now_dt = _rules._utc_now(now)
        except ValueError as exc:
            raise CosOpsError(str(exc)) from exc

        root = self.home.resolve()
        lock_path = _jail_path(self.home / _rules.RULES_LOCK_NAME, self.home)
        with _file_lock(lock_path):
            jailed_files = self._jail_rule_files()
            loaded_files: dict[Path, tuple[str | None, list[Any], str, dict[str, Any] | None]] = {}
            existing_by_id: dict[str, tuple[Path, int, dict[str, Any]]] = {}
            all_loaded_rules: list[tuple[Path, int, str, dict[str, Any]]] = []

            for path, expected_scope in jailed_files:
                rel = str(path.relative_to(root))
                try:
                    entries, container_kind, wrapper = _rules._load_yaml_entries(path)
                except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
                    raise CosOpsError(f"{rel}: failed to read YAML: {exc}") from exc
                loaded_files[path] = (expected_scope, entries, container_kind, wrapper)
                for idx, raw in enumerate(entries):
                    norm, _ = _rules.validate_rule(
                        raw, idx=idx, file_label=rel, expected_scope=expected_scope, now=None
                    )
                    if norm is not None:
                        all_loaded_rules.append((path, idx, rel, norm))
                        if norm["id"] not in existing_by_id:
                            existing_by_id[norm["id"]] = (path, idx, norm)

            def _target_for_scope(scope_arg: str | None) -> tuple[Path, str, str | None]:
                if not isinstance(scope_arg, str) or not scope_arg.strip():
                    raise CosOpsError("'scope' is required.")
                cleaned = self._validate_rule_scope(scope_arg)
                if cleaned == "global":
                    return _jail_path(self.home / "rules.yml", self.home), cleaned, None
                return (
                    _jail_path(self.home / "projects" / cleaned / "rules.yml", self.home),
                    cleaned,
                    cleaned,
                )

            def _check_proposed_conflicts(
                *,
                added: tuple[str, dict[str, Any]] | None = None,
                replaced: tuple[Path, int, str, dict[str, Any]] | None = None,
                removed: dict[Path, set[int]] | None = None,
            ) -> None:
                proposed: list[tuple[str, dict[str, Any]]] = []
                for p, i, r_rel, r_norm in all_loaded_rules:
                    if removed and i in removed.get(p, ()):
                        continue
                    if replaced is not None and p == replaced[0] and i == replaced[1]:
                        proposed.append((replaced[2], replaced[3]))
                    else:
                        proposed.append((r_rel, r_norm))
                if added is not None:
                    proposed.append(added)
                conflicts = _rules.find_supersedes_conflicts(proposed, now_dt)
                if conflicts:
                    raise CosOpsError(
                        "; ".join(conflicts)
                        + " (use action='supersede' or retire the conflicting rule first)"
                    )

            def _candidate_dict(cleaned_scope: str) -> dict[str, Any]:
                payload: dict[str, Any] = {
                    "id": id,
                    "scope": cleaned_scope,
                    "kind": kind,
                    "rule": rule,
                    "source": source,
                }
                if expires is not None:
                    payload["expires"] = expires
                if until_closed is not None:
                    payload["until_closed"] = until_closed
                if supersedes is not None:
                    payload["supersedes"] = list(supersedes)
                if confirmed_at is not None:
                    payload["confirmed_at"] = confirmed_at
                if ttl_override is not None:
                    payload["ttl_override"] = ttl_override
                return payload

            if action == "add":
                target_path, cleaned_scope, expected_scope = _target_for_scope(scope)
                rel = str(target_path.relative_to(root))
                norm, errs = _rules.validate_rule(
                    _candidate_dict(cleaned_scope),
                    idx=0,
                    file_label=rel,
                    expected_scope=expected_scope,
                    now=now_dt,
                )
                if errs or norm is None:
                    raise CosOpsError("; ".join(errs))
                if norm["id"] in existing_by_id:
                    raise CosOpsError(f"Duplicate rule id {norm['id']!r}.")
                _check_proposed_conflicts(added=(rel, norm))
                if target_path in loaded_files:
                    _, entries, container_kind, wrapper = loaded_files[target_path]
                else:
                    entries, container_kind, wrapper = [], "dict", {"rules": []}
                entries.append(norm)
                self._write_rule_ledger(target_path, entries, container_kind, wrapper)
                self._emit_rule_policy_decision(
                    scope=norm["scope"],
                    summary=f"Added rule {norm['id']} ({norm['kind']})",
                    why=(reason or "").strip() or f"Source: {norm['source']}",
                    undo=f"Retire rule {norm['id']} from {rel}",
                    refs=[f"{rel}#{norm['id']}"],
                    now_dt=now_dt,
                )
                return {"action": "add", "file": rel, "rule": norm}

            if action == "update":
                if not isinstance(id, str) or not id.strip():
                    raise CosOpsError("action='update' requires 'id'.")
                cleaned_id = id.strip()
                if cleaned_id not in existing_by_id:
                    raise CosOpsError(f"Rule {cleaned_id!r} not found.")
                target_path, idx, old_norm = existing_by_id[cleaned_id]
                expected_scope, entries, container_kind, wrapper = loaded_files[target_path]
                rel = str(target_path.relative_to(root))
                if scope is not None:
                    cleaned_scope = self._validate_rule_scope(scope)
                    if cleaned_scope != old_norm["scope"]:
                        raise CosOpsError(
                            f"Cannot change scope of rule {cleaned_id!r} via update; "
                            "retire and add a new rule instead."
                        )
                merged = dict(old_norm)
                for field_name, field_val in (
                    ("kind", kind),
                    ("rule", rule),
                    ("source", source),
                    ("expires", expires),
                    ("until_closed", until_closed),
                    ("supersedes", list(supersedes) if supersedes is not None else None),
                    ("confirmed_at", confirmed_at),
                    ("ttl_override", ttl_override),
                ):
                    if field_val is not None:
                        merged[field_name] = field_val
                norm, errs = _rules.validate_rule(
                    merged,
                    idx=idx,
                    file_label=rel,
                    expected_scope=expected_scope,
                    now=now_dt,
                )
                if errs or norm is None:
                    raise CosOpsError("; ".join(errs))
                _check_proposed_conflicts(replaced=(target_path, idx, rel, norm))
                entries[idx] = norm
                self._write_rule_ledger(target_path, entries, container_kind, wrapper)
                self._emit_rule_policy_decision(
                    scope=norm["scope"],
                    summary=f"Updated rule {norm['id']} ({norm['kind']})",
                    why=(reason or "").strip() or f"Source: {norm['source']}",
                    undo=f"Revert rule {norm['id']} in {rel}",
                    refs=[f"{rel}#{norm['id']}"],
                    now_dt=now_dt,
                )
                return {"action": "update", "file": rel, "rule": norm}

            if action == "retire":
                if not isinstance(id, str) or not id.strip():
                    raise CosOpsError("action='retire' requires 'id'.")
                cleaned_id = id.strip()
                if cleaned_id not in existing_by_id:
                    raise CosOpsError(f"Rule {cleaned_id!r} not found.")
                target_path, idx, old_norm = existing_by_id[cleaned_id]
                _, entries, container_kind, wrapper = loaded_files[target_path]
                rel = str(target_path.relative_to(root))
                _check_proposed_conflicts(removed={target_path: {idx}})
                archive_path = _jail_path(
                    self.home / "archive" / f"rules-{now_dt.date().isoformat()}.yml",
                    self.home,
                )
                archive_reason = (reason or "").strip() or "retired via cos_rules_update"
                try:
                    _rules._append_archive(
                        archive_path,
                        [
                            {
                                **old_norm,
                                "archived_at": _rules._iso_z(now_dt),
                                "archive_reason": archive_reason,
                                "archived_from": rel,
                            }
                        ],
                        home=root,
                        files=jailed_files,
                        forbidden_paths=(target_path,),
                    )
                except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
                    raise CosOpsError(f"Failed to archive rule {cleaned_id!r}: {exc}") from exc
                del entries[idx]
                self._write_rule_ledger(target_path, entries, container_kind, wrapper)
                archive_rel = str(archive_path.relative_to(root))
                self._emit_rule_policy_decision(
                    scope=old_norm["scope"],
                    summary=f"Retired rule {cleaned_id} ({old_norm['kind']})",
                    why=archive_reason,
                    undo=f"Restore rule {cleaned_id} from {archive_rel} to {rel}",
                    refs=[f"{rel}#{cleaned_id}", archive_rel],
                    now_dt=now_dt,
                )
                return {
                    "action": "retire",
                    "id": cleaned_id,
                    "file": rel,
                    "archive_file": archive_rel,
                }

            # action == "supersede"
            if not supersedes:
                raise CosOpsError("action='supersede' requires non-empty 'supersedes' rule IDs.")
            target_path, cleaned_scope, expected_scope = _target_for_scope(scope)
            rel = str(target_path.relative_to(root))
            norm, errs = _rules.validate_rule(
                _candidate_dict(cleaned_scope),
                idx=0,
                file_label=rel,
                expected_scope=expected_scope,
                now=now_dt,
            )
            if errs or norm is None:
                raise CosOpsError("; ".join(errs))
            if norm["id"] in existing_by_id:
                raise CosOpsError(f"Duplicate rule id {norm['id']!r}.")

            retired_ids: list[str] = []
            archive_records: list[dict[str, Any]] = []
            removals_by_path: dict[Path, set[int]] = {}
            for old_id in norm["supersedes"]:
                if old_id in existing_by_id:
                    old_path, old_idx, old_norm = existing_by_id[old_id]
                    retired_ids.append(old_id)
                    removals_by_path.setdefault(old_path, set()).add(old_idx)
                    archive_records.append(
                        {
                            **old_norm,
                            "archived_at": _rules._iso_z(now_dt),
                            "archive_reason": (reason or "").strip()
                            or f"superseded by {norm['id']}",
                            "archived_from": str(old_path.relative_to(root)),
                        }
                    )

            _check_proposed_conflicts(added=(rel, norm), removed=removals_by_path)

            archive_rel: str | None = None
            if archive_records:
                archive_path = _jail_path(
                    self.home / "archive" / f"rules-{now_dt.date().isoformat()}.yml",
                    self.home,
                )
                try:
                    _rules._append_archive(
                        archive_path,
                        archive_records,
                        home=root,
                        files=jailed_files,
                        forbidden_paths=(target_path, *removals_by_path.keys()),
                    )
                except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
                    raise CosOpsError(f"Failed to archive superseded rules: {exc}") from exc
                archive_rel = str(archive_path.relative_to(root))

            for old_path, idxs in removals_by_path.items():
                _, old_entries, old_kind, old_wrapper = loaded_files[old_path]
                kept = [e for i, e in enumerate(old_entries) if i not in idxs]
                loaded_files[old_path] = (loaded_files[old_path][0], kept, old_kind, old_wrapper)
                if old_path != target_path:
                    self._write_rule_ledger(old_path, kept, old_kind, old_wrapper)

            if target_path in loaded_files:
                _, entries, container_kind, wrapper = loaded_files[target_path]
            else:
                entries, container_kind, wrapper = [], "dict", {"rules": []}
            entries.append(norm)
            self._write_rule_ledger(target_path, entries, container_kind, wrapper)
            sup_refs = [f"{rel}#{norm['id']}"]
            if archive_rel:
                sup_refs.append(archive_rel)
            undo_sup = f"Retire {norm['id']} from {rel}"
            if archive_rel and retired_ids:
                undo_sup += f" and restore {', '.join(retired_ids)} from {archive_rel}"
            self._emit_rule_policy_decision(
                scope=norm["scope"],
                summary=f"Superseded {', '.join(retired_ids) or 'rules'} with {norm['id']}",
                why=(reason or "").strip() or f"Source: {norm['source']}",
                undo=undo_sup,
                refs=sup_refs,
                now_dt=now_dt,
            )
            return {
                "action": "supersede",
                "file": rel,
                "rule": norm,
                "retired_ids": retired_ids,
                "archive_file": archive_rel,
            }

    # ── 9. cos_tracker_read (opt-in standalone mode) ───────────────────────

    def cos_tracker_read(
        self,
        *,
        repo: str,
        kind: str,
        number: int | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        if not self.enable_tracker:
            raise SecurityError("Tracker tools are disabled; start cos-ops with --enable-tracker.")
        validated_repo = _validate_repo(repo)
        if kind == "issue":
            path = (
                f"/repos/{validated_repo}/issues/{int(number)}"
                if number
                else f"/repos/{validated_repo}/issues"
            )
        elif kind == "pr":
            path = (
                f"/repos/{validated_repo}/pulls/{int(number)}"
                if number
                else f"/repos/{validated_repo}/pulls"
            )
        elif kind == "checks":
            if not query:
                raise CosOpsError("kind='checks' requires 'query' (commit SHA or ref).")
            safe_ref = urllib.parse.quote(query.strip(), safe="")
            path = f"/repos/{validated_repo}/commits/{safe_ref}/check-runs"
        else:
            raise SecurityError(f"Unsupported read kind {kind!r} (allowed: issue, pr, checks).")

        url = f"{_GITHUB_API_BASE}{path}"
        if query and kind in ("issue", "pr") and number is None:
            url = f"{url}?{urllib.parse.urlencode({'state': query.strip()})}"
        payload = self.http_json("GET", url, headers=self._github_headers())
        return {"repo": validated_repo, "kind": kind, "data": payload}

    # ── 10. cos_tracker_issue (opt-in standalone mode) ─────────────────────

    def cos_tracker_issue(
        self,
        *,
        action: str,
        repo: str,
        number: int | None = None,
        title: str | None = None,
        body: str | None = None,
        labels: list[str] | None = None,
    ) -> dict[str, Any]:
        if not self.enable_tracker:
            raise SecurityError("Tracker tools are disabled; start cos-ops with --enable-tracker.")
        validated_repo = _validate_repo(repo)
        if labels is not None and (
            not isinstance(labels, list)
            or not all(isinstance(lbl, str) and lbl.strip() for lbl in labels)
        ):
            raise CosOpsError("'labels' must be a list of non-empty strings.")
        # Strictly allowlisted write endpoints ONLY: create issue, comment issue, label issue.
        if action == "create":
            if not title or not title.strip():
                raise CosOpsError("action='create' requires a non-empty 'title'.")
            url = f"{_GITHUB_API_BASE}/repos/{validated_repo}/issues"
            req_body: dict[str, Any] = {"title": title.strip(), "body": body or ""}
            if labels:
                req_body["labels"] = list(labels)
        elif action == "comment":
            if number is None or not body or not body.strip():
                raise CosOpsError("action='comment' requires 'number' and a non-empty 'body'.")
            url = f"{_GITHUB_API_BASE}/repos/{validated_repo}/issues/{int(number)}/comments"
            req_body = {"body": body}
        elif action == "label":
            if number is None or not labels:
                raise CosOpsError("action='label' requires 'number' and non-empty 'labels'.")
            url = f"{_GITHUB_API_BASE}/repos/{validated_repo}/issues/{int(number)}/labels"
            req_body = {"labels": list(labels)}
        else:
            raise SecurityError(
                f"Action {action!r} is forbidden (cos_tracker_issue allows only 'create', 'comment', 'label')."
            )

        payload = self.http_json(
            "POST", url, headers=self._github_headers(write=True), body=req_body
        )
        return {"repo": validated_repo, "action": action, "data": payload}
