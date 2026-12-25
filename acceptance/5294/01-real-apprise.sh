#!/usr/bin/env bash
# The real script, run by uv with the real Apprise, pushes to a local HTTPS server standing in for ntfy.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)
trap 'kill "${server:-}" 2>/dev/null || true; rm -rf "$work"' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
    -keyout "$work/key.pem" -out "$work/cert.pem" 2>/dev/null

cat > "$work/server.py" <<'PY'
import http.server, json, ssl, sys
work = sys.argv[1]

class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with open(f"{work}/requests.jsonl", "a") as log:
            log.write(json.dumps([self.headers["Authorization"], self.headers["X-Priority"], body]) + "\n")
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass

server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(f"{work}/cert.pem", f"{work}/key.pem")
server.socket = context.wrap_socket(server.socket, server_side=True)
open(f"{work}/port", "w").write(str(server.server_port))
server.serve_forever()
PY
python3 "$work/server.py" "$work" & server=$!
for _ in $(seq 100); do [ -s "$work/port" ] && break; sleep 0.1; done

token=tk_0123456789abcdefghijklmnopqrs
( umask 077; printf 'urls:\n  - "ntfys://%s@localhost:%s/owner?auth=token&mode=private"\n' \
  "$token" "$(cat "$work/port")" > "$work/apprise.yml" )
notify() {
  env -u HTTPS_PROXY -u https_proxy -u ALL_PROXY -u all_proxy REQUESTS_CA_BUNDLE="$work/cert.pem" \
    uv run --no-project --script "$repo/chief-of-staff/skills/chief-of-staff/scripts/notify_owner.py" \
    send --config "$work/apprise.yml" "$@"
}
notify --title 'Login needed' --link https://ui.example/inbox --urgency urgent
notify --title 'Plain one'
python3 - "$work/requests.jsonl" "$token" <<'PY'
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1])]
bearer = f"Bearer {sys.argv[2]}"
assert rows == [
    [bearer, "max", {"topic": "owner", "title": "Login needed", "message": "https://ui.example/inbox"}],
    [bearer, None, {"topic": "owner", "title": "Plain one", "message": "Plain one"}],
], rows
PY

# `setup` at a real terminal: the token is typed at a hidden prompt, never echoed
env -u HTTPS_PROXY -u https_proxy -u ALL_PROXY -u all_proxy REQUESTS_CA_BUNDLE="$work/cert.pem" \
  python3 - "$repo/chief-of-staff/skills/chief-of-staff/scripts/notify_owner.py" "$work" \
  "$(cat "$work/port")" "$token" <<'PY'
import os, pty, stat, sys
script, work, port, token = sys.argv[1:]
config = f"{work}/setup/apprise.yml"
pid, terminal = pty.fork()
if pid == 0:
    os.execvp("uv", ["uv", "run", "--no-project", "--script", script, "setup", "--config", config])
seen = b""

def answer(prompt: str, reply: str) -> None:
    global seen
    while prompt.encode() not in seen:
        seen += os.read(terminal, 4096)
    seen = seen.split(prompt.encode(), 1)[1]
    log.append(prompt)
    os.write(terminal, f"{reply}\n".encode())

log, output = [], []
read = os.read
os.read = lambda *a: output.append(read(*a)) or output[-1]
answer("ntfy server URL", f"https://localhost:{port}")
answer("Topic", "")
answer("(hidden): ", token)
answer("Is the phone ready?", "y")
answer("arrive on the phone?", "y")
while b"Setup done." not in seen:
    seen += os.read(terminal, 4096)
assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0
assert token.encode() not in b"".join(output), "setup echoed the token"
assert stat.S_IMODE(os.stat(config).st_mode) == 0o600
assert token in open(config).read()
assert '"notify-owner test push"' in open(f"{work}/requests.jsonl").read()
PY

kill "$server"; wait "$server" 2>/dev/null || true
if out=$(notify --title 'Nobody home' 2>&1); then echo "a dead server exited 0"; exit 1; fi
case $out in *"$token"*|*ntfys://*) echo "the failure quoted the config"; exit 1;; esac
notify --title 'Nobody home' --non-blocking
echo "ok: real Apprise delivery, urgent priority, hidden-prompt setup, sanitized failure"
