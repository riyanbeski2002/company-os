"""The web command center's server: threaded stdlib http.server on 127.0.0.1,
serving portfolio.py's shapes as JSON and a fixed set of static files. Endpoints,
shapes and error codes are frozen in docs/command-center/WEB-API.md.

It reads through the terminal app's backend (the registry, the per-repo read, the
resolve argv and the way a child process is pointed at a repo), so the two apps
cannot disagree on what a click does. The only write is `company resolve`.

Security (WEB-FLOW §4): loopback bind only; a Host check on every request against
DNS rebinding; POST needs the server's own Origin, the per-launch token and a JSON
body; the client never sends argv; no CORS header is ever sent."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import history
import portfolio
from eventlog import EventLog
from tui import backend

LOOPBACK = "127.0.0.1"
SAFETY_S = 30        # a repo is re-read at least this often, changed or not
PARALLEL = 3         # repos read at once
MAX_BODY = 16 * 1024
CSP = "default-src 'self'; script-src 'self'; frame-ancestors 'none'"
_ESC_ID = re.compile(r"ESC-[0-9]+")  # what escalations.py issues; `fullmatch`, never `match`
STATIC_DIR = Path(__file__).resolve().parent / "static"
# The only files /static/ serves: exactly the files shipped in static/. A new one is
# added here, and tests/test_webcc_e2e.py fails if this and the folder disagree.
_JS, _CSS, _HTML = "text/javascript; charset=utf-8", "text/css; charset=utf-8", "text/html; charset=utf-8"
STATIC_FILES = {
    "index.html": _HTML,
    "app.js": _JS, "api.js": _JS, "poll.js": _JS, "needs.js": _JS,
    "board.js": _JS, "agents.js": _JS, "pipeline.js": _JS,
    "base.css": _CSS, "screens.css": _CSS,
}
PLACEHOLDER = (b"<!doctype html><title>company</title>"
               b"<p>The web command center's pages are not installed.</p>\n")
_PIPELINE = re.compile(r"^/api/repo/([^/]+)/pipeline$")
_READ_ERRORS = (OSError, ValueError, KeyError, TypeError)  # a log that cannot be read


def repo_id(path) -> str:
    """The opaque id a client uses for a repo: a hash of its resolved folder."""
    return hashlib.sha256(str(Path(path).resolve()).encode("utf-8")).hexdigest()[:12]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Refusal(Exception):
    """A request the server will not act on: an HTTP status and a one-line reason."""

    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(message)


class Store:
    """What the portfolio endpoint serves. One record per registry repo, re-read
    only when its events.jsonl size or mtime changed or SAFETY_S has passed (the
    safety read catches what the log does not show: a worker's pid file, the
    clock). The registry itself is re-read on every request: it is one small file."""

    def __init__(self, cli: backend.CompanyCLI, clock=time.monotonic):
        self.cli = cli
        self._clock = clock
        self._lock = threading.Lock()
        self._records: dict[str, dict] = {}
        self._hash = None
        self._version = 0
        self.nonce = secrets.token_hex(4)  # an ETag from another launch never matches

    def entries(self) -> dict[str, dict]:
        """{id: tui.recent.describe() entry} for the live registry."""
        return {repo_id(e["path"]): e for e in self.cli.portfolio_entries()}

    @staticmethod
    def _signature(entry: dict) -> tuple:
        try:
            stat = EventLog(Path(entry["path"]) / ".company").path.stat()
            return (entry["onboarded"], entry["missing"], stat.st_mtime_ns, stat.st_size)
        except OSError:
            return (entry["onboarded"], entry["missing"], None)

    def _load(self, rid: str, entry: dict, sig: tuple) -> dict:
        read = self.cli.read_repo(entry)
        summary, agents = read["summary"], []
        if summary["error"] is None:
            try:
                digest = portfolio.digest(Path(entry["path"]) / ".company")
                agents = [{**card, "repo_id": rid}
                          for card in portfolio.agent_cards(entry["path"], digest)]
            except _READ_ERRORS as exc:
                summary = {**summary, "error": f"cannot read the event log: {exc}"}
        return {"sig": sig, "at": self._clock(), "escalations": read["escalations"],
                "agents": agents, "summary": {**summary, "id": rid, "read_at": _utc_now()}}

    def snapshot(self) -> dict:
        """The /api/portfolio payload. `version` changes exactly when something
        but generated_at does."""
        with self._lock:
            entries = self.entries()
            now = self._clock()
            due = {}
            for rid, entry in entries.items():
                rec, sig = self._records.get(rid), self._signature(entry)
                if rec is None or rec["sig"] != sig or now - rec["at"] >= SAFETY_S:
                    due[rid] = (entry, sig)
            if due:
                with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
                    loaded = pool.map(lambda args: self._load(*args),
                                      [(rid, entry, sig) for rid, (entry, sig) in due.items()])
                    fresh = dict(zip(due, loaded))
            else:
                fresh = {}
            self._records = {rid: fresh.get(rid) or self._records[rid] for rid in entries}
            records = list(self._records.values())
            by_path = {r["summary"]["repo"]: r["summary"]["id"] for r in records}
            inbox = portfolio.inbox({r["summary"]["repo"]: {"escalations": r["escalations"]}
                                     for r in records})
            payload = {
                "repos": [r["summary"] for r in records],
                "inbox": [{**item, "repo_id": by_path[item["repo"]]} for item in inbox],
                "agents": [card for r in records for card in r["agents"]],
            }
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
            if digest != self._hash:
                self._hash, self._version = digest, self._version + 1
            return {**payload, "generated_at": _utc_now(), "version": self._version}

    def etag(self, snapshot: dict) -> str:
        return f'"{self.nonce}-{snapshot["version"]}"'


class CommandCenter(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, host: str, port: int, cli: backend.CompanyCLI, *, token: str | None = None,
                 static_dir: Path = STATIC_DIR, bind_and_activate: bool = True):
        if host != LOOPBACK:
            raise ValueError(f"refusing to bind {host!r}: the web command center listens on "
                             f"{LOOPBACK} only")
        super().__init__((host, port), Handler, bind_and_activate)
        self.port = self.server_address[1]
        self.hosts = {f"{LOOPBACK}:{self.port}", f"localhost:{self.port}"}
        self.token = token or secrets.token_urlsafe(24)
        self.cli = cli
        self.store = Store(cli)
        self.static_dir = Path(static_dir)
        self._resolving = threading.Lock()  # one resolve at a time

    @property
    def url(self) -> str:
        return f"http://{LOOPBACK}:{self.port}/#t={self.token}"

    # --- request logic, free of http -------------------------------------------

    def pipeline(self, rid: str) -> list[dict]:
        entry = self.store.entries().get(rid)
        if entry is None:
            raise Refusal(404, "no such repo")
        try:
            return portfolio.pipeline_nodes(portfolio.digest(Path(entry["path"]) / ".company"))
        except _READ_ERRORS as exc:
            raise Refusal(409, f"cannot read the event log: {exc}") from None

    def history(self, days: int) -> dict:
        """The /api/history payload: every registry repo's series merged (days by
        date then repo, transitions by time, workers by start), each item tagged with
        its repo_id. A repo that cannot be read adds nothing and reports `error`."""
        repos, series = [], []
        for rid, entry in self.store.entries().items():
            error = None
            if not entry["onboarded"]:
                error = ("folder missing or no longer holds a .company/" if entry["missing"]
                         else "not onboarded: no .company/events/")
            else:
                try:
                    series.append((rid, history.history(Path(entry["path"]) / ".company", days)))
                except _READ_ERRORS as exc:  # ValueError: a corrupt line
                    error = f"cannot read the event log: {exc}"
            repos.append({"id": rid, "repo": entry["name"], "error": error})
        tagged = {key: [{**item, "repo_id": rid} for rid, h in series for item in h[key]]
                  for key in ("days", "transitions", "workers")}
        tagged["days"].sort(key=lambda d: (d["date"], d["repo"], d["repo_id"]))
        tagged["transitions"].sort(key=lambda t: t["at"])
        tagged["workers"].sort(key=lambda w: w["start"])
        return {**tagged, "repos": repos}

    def resolve(self, body: dict) -> dict:
        """Validate a resolve request against the live registry, that repo's open
        escalations and the item's options; then the dry-run or the run."""
        fields = {k: body.get(k) for k in ("repo_id", "esc_id", "option")}
        dry_run = body.get("dry_run", False)
        if not all(isinstance(v, str) and v for v in fields.values()) \
                or not isinstance(dry_run, bool):
            raise Refusal(400, "need repo_id, esc_id and option (strings) and dry_run (bool)")
        if dry_run:
            return self._resolve(**fields, dry_run=True)
        with self._resolving:  # validated inside it: a second click finds the item resolved
            return self._resolve(**fields, dry_run=False)

    def _resolve(self, repo_id: str, esc_id: str, option: str, dry_run: bool) -> dict:
        if not _ESC_ID.fullmatch(esc_id):
            raise Refusal(422, "esc_id must look like ESC-<digits>")
        entry = self.store.entries().get(repo_id)
        if entry is None:
            raise Refusal(404, "no such repo")
        try:
            escs = portfolio.digest(Path(entry["path"]) / ".company")["escalations"]
        except _READ_ERRORS as exc:
            raise Refusal(409, f"cannot read the event log: {exc}") from None
        esc = next((e for e in escs if e.get("id") == esc_id), None)
        if esc is None:
            raise Refusal(404, "no such open escalation in that repo")
        if option not in (esc.get("options") or []) or option.startswith("-"):
            raise Refusal(422, "option is not one of that escalation's options")
        action = self.cli.resolve(esc_id, option, repo=entry["path"])
        if "refusal" in action:
            raise Refusal(409, action["refusal"])
        # `--` ends the flags, so a log-supplied id can never be read as one
        argv = ["resolve", "--resolution", option, "--", esc_id]
        if dry_run:
            return {"argv": [sys.executable, str(backend.CLI), *argv], "cwd": action["repo"]}
        try:
            result = self.cli.execute(argv, repo=action["repo"])
        except OSError as exc:
            return {"ok": False, "exit": 1, "last_line": str(exc)}
        exit_code = result["exit_code"]
        text = ((result["stderr"] if exit_code else "").strip() or result["stdout"].strip())
        return {"ok": exit_code == 0, "exit": exit_code,
                "last_line": text.splitlines()[-1] if text else ""}


class Handler(BaseHTTPRequestHandler):
    server_version = "company-web"

    def log_message(self, format, *args):  # quiet: the terminal holds the URL
        pass

    def end_headers(self):  # every response, errors included
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj, extra: dict | None = None):
        try:  # a bare NaN / Infinity is not JSON: answer 500 rather than emit one
            body = json.dumps(obj, allow_nan=False)
        except ValueError:
            status, body, extra = 500, json.dumps({"error": "response holds a non-finite number"}), None
        self._send(status, body.encode("utf-8"), "application/json", extra)

    def _check_host(self):
        if self.headers.get("Host") not in self.server.hosts:
            raise Refusal(421, "unexpected Host")

    def _check_post(self) -> dict:
        origin = self.headers.get("Origin")
        if origin not in {f"http://{h}" for h in self.server.hosts}:
            raise Refusal(403, "Origin is not this server's")
        token = self.headers.get("X-Company-Token") or ""
        if not hmac.compare_digest(token.encode("utf-8"), self.server.token.encode("utf-8")):
            raise Refusal(403, "missing or wrong token")
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() \
                != "application/json":
            raise Refusal(415, "Content-Type must be application/json")
        try:
            length = int(self.headers.get("Content-Length") or "")
        except ValueError:
            raise Refusal(400, "Content-Length required") from None
        if not 0 <= length <= MAX_BODY:
            raise Refusal(400, f"body must be at most {MAX_BODY} bytes")
        try:
            body = json.loads(self.rfile.read(length))
        except ValueError:
            raise Refusal(400, "body is not JSON") from None
        if not isinstance(body, dict):
            raise Refusal(400, "body must be a JSON object")
        return body

    def _serve(self, route):
        try:
            self._check_host()
            route()
        except Refusal as refusal:
            self._json(refusal.status, {"error": str(refusal)})

    def do_GET(self):
        self._serve(self._get)

    def do_POST(self):
        self._serve(self._post)

    def _other(self):
        def refuse():
            raise Refusal(405, "only GET and POST")
        self._serve(refuse)

    do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _other

    def _get(self):
        path = urlsplit(self.path).path
        if path == "/api/portfolio":
            return self._portfolio()
        if path == "/api/history":
            return self._history(urlsplit(self.path).query)
        match = _PIPELINE.match(path)
        if match:
            return self._json(200, self.server.pipeline(match.group(1)))
        if path == "/":
            return self._static("index.html", placeholder=True)
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        raise Refusal(404, "not found")

    def _portfolio(self):
        store = self.server.store
        snapshot = store.snapshot()
        self._conditional(snapshot, store.etag(snapshot))

    def _history(self, query: str):
        values = parse_qs(query, keep_blank_values=True).get("days", [str(history.DEFAULT_DAYS)])
        if len(values) != 1 or not re.fullmatch(r"[0-9]{1,3}", values[0]) \
                or not 1 <= int(values[0]) <= history.MAX_DAYS:
            raise Refusal(400, f"days must be a whole number from 1 to {history.MAX_DAYS}")
        payload = self.server.history(int(values[0]))
        # no `version` here: the ETag is a hash of what the client would see
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]
        self._conditional({**payload, "generated_at": _utc_now()},
                          f'"{self.server.store.nonce}-{digest}"')

    def _conditional(self, payload: dict, etag: str):
        tags = [t.strip().removeprefix("W/") for t in
                (self.headers.get("If-None-Match") or "").split(",")]
        if etag in tags:
            return self._send(304, b"", "application/json", {"ETag": etag})
        self._json(200, payload, {"ETag": etag})

    def _static(self, name: str, placeholder: bool = False):
        file = self.server.static_dir / name
        if name in STATIC_FILES and file.is_file():
            return self._send(200, file.read_bytes(), STATIC_FILES[name])
        if placeholder:
            return self._send(200, PLACEHOLDER, STATIC_FILES["index.html"])
        raise Refusal(404, "not found")

    def _post(self):
        if urlsplit(self.path).path != "/api/resolve":
            raise Refusal(404, "not found")
        self._json(200, self.server.resolve(self._check_post()))
