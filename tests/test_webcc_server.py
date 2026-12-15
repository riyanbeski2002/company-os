"""WB-01: the web command center server (webcc/server.py) and `company web`.
A real server on 127.0.0.1:0 over temp repos with hand-written logs; the CLI the
resolve would run is stubbed through run=, so nothing is resolved for real."""

import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import portfolio  # noqa: E402
from tui import backend, recent  # noqa: E402
from webcc import server  # noqa: E402

CLI = ROOT / "tools" / "company" / "cli.py"
TOKEN = "t0k3n"
PORT = 48765  # the port a never-bound test server claims


def event(seq, name, task=None, actor="company-pm", **data):
    return {"seq": seq, "project": "p", "ts": f"2026-12-15T12:00:{seq:02d}Z", "event": name,
            "actor": actor, "task": task, "data": data}


def raised(seq, esc_id, options=("approve", "reject"), blocking=True, task="T-1"):
    return event(seq, "ESCALATION_RAISED", task, id=esc_id, kind="decision", need="pick one",
                 blocking=blocking, **({"options": list(options)} if options else {}))


class Stub:
    """Stands in for subprocess.run, recording every call."""

    def __init__(self, returncode=0, stdout='{"ok": true}\n', stderr=""):
        self.calls = []
        self.result = (returncode, stdout, stderr)

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, *self.result)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        portfolio._cache.clear()
        self.recents = recent.Recents(self.tmp / "recent.json")
        self.stub = Stub()
        self.cli = backend.CompanyCLI(self.tmp, run=self.stub, recents=self.recents)
        self.static = self.tmp / "static"

    def repo(self, name, events=()) -> Path:
        path = self.tmp / name
        (path / ".company" / "events").mkdir(parents=True)
        self.write_log(path, events)
        self.recents.add(path)
        return path

    @staticmethod
    def write_log(path, events):
        (path / ".company" / "events" / "events.jsonl").write_text(
            "".join(json.dumps(ev, sort_keys=True) + "\n" for ev in events), encoding="utf-8")

    def start(self, **kw) -> server.CommandCenter:
        """A server that never binds: requests are fed to its handler over a
        socketpair, so the tests need no network (a sandbox may refuse to listen)."""
        srv = server.CommandCenter("127.0.0.1", PORT, self.cli, token=TOKEN,
                                   static_dir=self.static, bind_and_activate=False, **kw)
        self.addCleanup(srv.server_close)
        self.srv = srv
        return srv

    def request(self, method, path, body=None, headers=None, host=None):
        """(status, response, parsed body) of one request, with a good Host unless `host`."""
        hdrs = {"Host": host if host is not None else f"127.0.0.1:{self.srv.port}",
                **(headers or {})}
        raw = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else b""
        if body is not None:
            hdrs["Content-Length"] = str(len(raw))
        head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items())
        return self.exchange(head.encode("utf-8") + b"\r\n" + raw, method)

    def exchange(self, wire: bytes, method="GET"):
        client, served = socket.socketpair()
        self.addCleanup(client.close)
        self.srv.process_request(served, ("127.0.0.1", 50000))  # a thread; closes `served`
        client.settimeout(10)
        try:
            client.sendall(wire)
        except (BrokenPipeError, ConnectionResetError):
            pass  # refused before the whole body was read: the response is still there
        resp = http.client.HTTPResponse(client, method=method)
        resp.begin()
        data = resp.read()
        parsed = json.loads(data) if data and "json" in resp.getheader("Content-Type", "") else data
        return resp.status, resp, parsed

    def post(self, body, *, origin="same", token=TOKEN, ctype="application/json", host=None):
        headers = {}
        if origin == "same":
            origin = f"http://127.0.0.1:{self.srv.port}"
        if origin is not None:
            headers["Origin"] = origin
        if token is not None:
            headers["X-Company-Token"] = token
        if ctype is not None:
            headers["Content-Type"] = ctype
        return self.request("POST", "/api/resolve", body, headers, host)


class Launch(Base):
    def test_binds_loopback_only(self):
        for host in ("0.0.0.0", "", "localhost", "192.168.1.5", "::1"):
            with self.assertRaises(ValueError, msg=host):
                server.CommandCenter(host, 0, self.cli)
        srv = self.start()
        self.assertEqual(srv.server_address[0], "127.0.0.1")
        self.assertEqual(srv.url, f"http://127.0.0.1:{PORT}/#t={TOKEN}")

    def test_token_is_random_per_launch(self):
        a, b = (server.CommandCenter("127.0.0.1", PORT, self.cli, bind_and_activate=False)
                for _ in range(2))
        self.addCleanup(a.server_close)
        self.addCleanup(b.server_close)
        self.assertNotEqual(a.token, b.token)
        self.assertGreaterEqual(len(a.token), 24)

    def test_serves_over_a_real_socket(self):
        try:
            srv = server.CommandCenter("127.0.0.1", 0, self.cli, static_dir=self.static)
        except PermissionError:
            self.skipTest("this sandbox does not allow listening on a local port")
        self.addCleanup(srv.server_close)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("GET", "/api/portfolio")
        self.assertEqual(conn.getresponse().status, 200)

    def test_verb_refuses_other_binds_and_prints_the_url(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("COMPANY_")}
        env["COMPANY_HOME"] = str(self.tmp / "home")
        run = subprocess.run([sys.executable, str(CLI), "web", "--host", "0.0.0.0"],
                             capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(run.returncode, 2)
        self.assertIn("127.0.0.1", run.stderr)


class Guards(Base):
    def test_rebinding_host_is_421_for_get_and_post(self):
        self.start()
        port = self.srv.port
        for host in ("evil.example", f"evil.example:{port}", f"127.0.0.1:{port + 1}",
                     "127.0.0.1", "localhost", f"127.0.0.1.evil.example:{port}", ""):
            for path in ("/", "/api/portfolio", "/api/repo/abc/pipeline", "/static/app.js"):
                status, _, _ = self.request("GET", path, host=host)
                self.assertEqual(status, 421, (host, path))
            status, _, _ = self.post({}, host=host)
            self.assertEqual(status, 421, host)

    def test_both_loopback_spellings_are_accepted(self):
        self.start()
        for host in (f"127.0.0.1:{self.srv.port}", f"localhost:{self.srv.port}"):
            self.assertEqual(self.request("GET", "/api/portfolio", host=host)[0], 200)

    def test_every_response_is_no_store_with_a_csp_and_no_cors(self):
        self.start()
        for method, path in (("GET", "/api/portfolio"), ("GET", "/"), ("GET", "/nope"),
                             ("GET", "/api/repo/x/pipeline"), ("POST", "/api/resolve"),
                             ("DELETE", "/api/portfolio"), ("OPTIONS", "/api/resolve")):
            _, resp, _ = self.request(method, path, host="localhost:1" if path == "/" else None)
            self.assertEqual(resp.getheader("Cache-Control"), "no-store", (method, path))
            self.assertEqual(resp.getheader("Content-Security-Policy"),
                             "default-src 'self'; script-src 'self'; frame-ancestors 'none'",
                             (method, path))
            self.assertEqual(resp.getheader("X-Frame-Options"), "DENY", (method, path))
            self.assertFalse([k for k, _ in resp.getheaders()
                              if k.lower().startswith("access-control-")], (method, path))

    def test_other_methods_are_405(self):
        self.start()
        for method in ("PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"):
            self.assertEqual(self.request(method, "/api/portfolio")[0], 405, method)


class Static(Base):
    def test_missing_static_dir_serves_a_one_line_placeholder(self):
        self.start()
        status, resp, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertEqual(resp.getheader("Content-Type"), "text/html; charset=utf-8")
        self.assertEqual(len(body.strip().splitlines()), 1)
        self.assertEqual(self.request("GET", "/static/app.js")[0], 404)

    def test_serves_only_the_allowlist(self):
        self.static.mkdir()
        (self.static / "index.html").write_text("<p>home</p>")
        (self.static / "app.js").write_text("// app")
        (self.static / "secret.js").write_text("// not listed")
        (self.static / "sub").mkdir()
        (self.static / "sub" / "app.js").write_text("// nested")
        (self.tmp / "app.js").write_text("// outside")
        self.start()
        status, resp, body = self.request("GET", "/")
        self.assertEqual((status, body), (200, b"<p>home</p>"))
        status, resp, body = self.request("GET", "/static/app.js")
        self.assertEqual((status, body), (200, b"// app"))
        self.assertEqual(resp.getheader("Content-Type"), "text/javascript; charset=utf-8")
        for path in ("/static/secret.js", "/static/style.css", "/static/sub/app.js",
                     "/static/../app.js", "/static/%2e%2e/app.js", "/static/..%2fapp.js",
                     "/static//app.js", "/static/", "/static", "/index.html",
                     "/static/app.js/", "/etc/passwd"):
            self.assertEqual(self.request("GET", path)[0], 404, path)


class Portfolio(Base):
    def test_payload_shape_and_registry_ids(self):
        a = self.repo("alpha", [raised(1, "E-1")])
        self.repo("beta")
        self.start()
        status, resp, body = self.request("GET", "/api/portfolio")
        self.assertEqual(status, 200)
        self.assertEqual(set(body), {"repos", "inbox", "agents", "generated_at", "version"})
        by_name = {r["name"]: r for r in body["repos"]}
        self.assertEqual(by_name["alpha"]["id"], server.repo_id(a))
        self.assertEqual(by_name["alpha"]["open_escalations"], 1)
        self.assertTrue(by_name["alpha"]["read_at"].endswith("Z"))
        self.assertIsNone(by_name["alpha"]["error"])
        self.assertEqual([i["esc"]["id"] for i in body["inbox"]], ["E-1"])
        self.assertEqual(body["inbox"][0]["repo_id"], server.repo_id(a))
        self.assertEqual(body["inbox"][0]["rank"], 1)

    def test_unreadable_repo_has_an_error_and_does_not_fail_the_rest(self):
        good = self.repo("good", [raised(1, "E-1")])
        bad = self.repo("bad")
        (bad / ".company" / "events" / "events.jsonl").write_text("{not json\n")
        gone = self.repo("gone")
        for child in (gone / ".company" / "events").iterdir():
            child.unlink()
        (gone / ".company" / "events").rmdir()
        (gone / ".company").rmdir()
        self.start()
        body = self.request("GET", "/api/portfolio")[2]
        by_name = {r["name"]: r for r in body["repos"]}
        self.assertIsNone(by_name["good"]["error"])
        self.assertIn("cannot read the event log", by_name["bad"]["error"])
        self.assertTrue(by_name["gone"]["error"])
        self.assertEqual(len(body["inbox"]), 1)
        self.assertEqual(body["inbox"][0]["repo"], str(good))

    def test_etag_lets_the_client_skip_an_unchanged_payload(self):
        repo = self.repo("alpha", [raised(1, "E-1")])
        self.start()
        _, resp, body = self.request("GET", "/api/portfolio")
        etag = resp.getheader("ETag")
        status, resp2, body2 = self.request("GET", "/api/portfolio", headers={"If-None-Match": etag})
        self.assertEqual((status, body2), (304, b""))
        self.assertEqual(resp2.getheader("ETag"), etag)
        self.write_log(repo, [raised(1, "E-1"), raised(2, "E-2")])
        status, resp3, body3 = self.request("GET", "/api/portfolio", headers={"If-None-Match": etag})
        self.assertEqual(status, 200)
        self.assertNotEqual(resp3.getheader("ETag"), etag)
        self.assertEqual(body3["version"], body["version"] + 1)
        self.assertEqual(len(body3["inbox"]), 2)

    def test_rereads_only_changed_repos_plus_a_30s_safety_refresh(self):
        a = self.repo("alpha", [raised(1, "E-1")])
        b = self.repo("beta", [raised(1, "E-9")])
        clock = [1000.0]
        store = server.Store(self.cli, clock=lambda: clock[0])
        loads = []
        real = store._load
        store._load = lambda rid, entry, sig: (loads.append(entry["name"]), real(rid, entry, sig))[1]
        store.snapshot()
        self.assertCountEqual(loads, ["alpha", "beta"])
        loads.clear()
        store.snapshot()
        self.assertEqual(loads, [])
        self.write_log(a, [raised(1, "E-1"), raised(2, "E-2")])
        snap = store.snapshot()
        self.assertEqual(loads, ["alpha"])
        self.assertEqual(len(snap["inbox"]), 3)
        loads.clear()
        clock[0] += server.SAFETY_S - 1
        store.snapshot()
        self.assertEqual(loads, [])
        clock[0] += 1
        store.snapshot()
        self.assertCountEqual(loads, ["alpha", "beta"])
        del b

    def test_reads_are_capped_at_three_at_once(self):
        for i in range(8):
            self.repo(f"r{i}")
        store = server.Store(self.cli)
        lock, live, peak = threading.Lock(), [0], [0]
        real = store._load

        def slow(rid, entry, sig):
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
            time.sleep(0.05)
            with lock:
                live[0] -= 1
            return real(rid, entry, sig)
        store._load = slow
        store.snapshot()
        self.assertEqual(peak[0], 3)

    def test_registry_changes_show_without_a_restart(self):
        self.repo("alpha")
        self.start()
        self.assertEqual(len(self.request("GET", "/api/portfolio")[2]["repos"]), 1)
        self.repo("beta")
        self.assertEqual(len(self.request("GET", "/api/portfolio")[2]["repos"]), 2)


class Pipeline(Base):
    def test_nodes_for_an_opaque_id(self):
        repo = self.repo("alpha", [event(1, "TASK_CREATED", "T-1", title="one"),
                                   event(2, "TASK_CREATED", "T-2", title="two", depends_on=["T-1"])])
        self.start()
        status, _, nodes = self.request("GET", f"/api/repo/{server.repo_id(repo)}/pipeline")
        self.assertEqual(status, 200)
        self.assertEqual({n["id"]: n["deps"] for n in nodes}, {"T-1": [], "T-2": ["T-1"]})
        self.assertEqual(set(nodes[0]), {"id", "title", "status", "gates", "deps"})

    def test_a_path_or_an_unknown_id_is_404(self):
        repo = self.repo("alpha")
        self.start()
        for ident in ("0" * 12, str(repo).replace("/", "%2F"), "..", "alpha"):
            self.assertEqual(self.request("GET", f"/api/repo/{ident}/pipeline")[0], 404, ident)
        self.assertEqual(self.request("GET", f"/api/repo{repo}/pipeline")[0], 404)

    def test_unreadable_log_is_409(self):
        repo = self.repo("alpha")
        (repo / ".company" / "events" / "events.jsonl").write_text("{not json\n")
        self.start()
        self.assertEqual(self.request("GET", f"/api/repo/{server.repo_id(repo)}/pipeline")[0], 409)


class Resolve(Base):
    def setUp(self):
        super().setUp()
        self.alpha = self.repo("alpha", [raised(1, "ESC-1")])
        self.beta = self.repo("beta", [raised(1, "ESC-1", options=("yes", "no")),
                                       raised(2, "ESC-2", options=())])
        self.start()

    def body(self, repo=None, esc="ESC-1", option="approve", **extra):
        return {"repo_id": server.repo_id(repo or self.alpha), "esc_id": esc, "option": option,
                **extra}

    def test_dry_run_returns_the_argv_and_cwd_and_runs_nothing(self):
        status, _, out = self.post(self.body(dry_run=True))
        self.assertEqual(status, 200)
        self.assertEqual(out, {"argv": [sys.executable, str(backend.CLI), "resolve",
                                        "--resolution", "approve", "--", "ESC-1"], "cwd": str(self.alpha)})
        self.assertEqual(self.stub.calls, [])

    def test_run_uses_that_repos_cwd_and_company_root(self):
        status, _, out = self.post(self.body(self.beta, option="no"))
        self.assertEqual((status, out), (200, {"ok": True, "exit": 0, "last_line": '{"ok": true}'}))
        (cmd, kw), = self.stub.calls
        self.assertEqual(cmd, [sys.executable, str(backend.CLI), "resolve",
                               "--resolution", "no", "--", "ESC-1"])
        self.assertEqual(Path(kw["cwd"]), self.beta)
        self.assertEqual(kw["env"]["COMPANY_ROOT"], str(self.beta / ".company"))
        self.assertIs(kw["stdin"], subprocess.DEVNULL)  # a list, never a shell
        self.assertNotIn("shell", kw)

    def test_a_failing_verb_is_ok_false_with_the_last_stderr_line(self):
        self.stub.result = (1, "", "warning\nerror: no open escalation 'ESC-1'\n")
        status, _, out = self.post(self.body())
        self.assertEqual((status, out), (200, {"ok": False, "exit": 1,
                                               "last_line": "error: no open escalation 'ESC-1'"}))

    def test_unknown_repo_esc_or_option_is_refused_and_runs_nothing(self):
        cases = [
            (self.body() | {"repo_id": "0" * 12}, 404),
            (self.body() | {"repo_id": str(self.alpha)}, 404),     # a path is not an id
            (self.body(esc="ESC-9"), 404),
            (self.body(esc="ESC-2"), 404),                           # beta's, not alpha's
            (self.body(option="maybe"), 422),
            (self.body(option="Approve"), 422),
            (self.body(option="approve --force"), 422),
            (self.body(self.beta, esc="ESC-2", option="anything"), 422),  # no options at all
            ({"repo_id": server.repo_id(self.alpha)}, 400),
            (self.body() | {"option": 1}, 400),
            (self.body() | {"esc_id": ""}, 400),
            (self.body() | {"dry_run": "yes"}, 400),
            ([1, 2], 400),
        ]
        for body, want in cases:
            for dry in (True, False):
                payload = body if isinstance(body, list) else {"dry_run": dry, **body}
                self.assertEqual(self.post(payload)[0], want, payload)
        self.assertEqual(self.stub.calls, [])

    def test_a_forged_id_or_option_is_never_an_argv_flag(self):
        """A log is data an agent wrote: an id like '-h' or an option like '--evil' that
        the item itself lists is refused, not run and not reported as a success."""
        hostile = self.repo("hostile", [
            raised(1, "-h", options=("approve",)), raised(2, "ESC-3", options=("--evil", "ok")),
            raised(3, "ESC-4x", options=("ok",)), raised(4, "ESC-5\n", options=("ok",))])
        cases = [self.body(hostile, esc="-h", option="approve"),
                 self.body(hostile, esc="ESC-3", option="--evil"),
                 self.body(hostile, esc="ESC-4x", option="ok"),
                 self.body(hostile, esc="ESC-5\n", option="ok"),
                 self.body(esc="--help"), self.body(esc="ESC-"), self.body(option="--evil")]
        for body in cases:
            for dry in (True, False):
                status, _, out = self.post({**body, "dry_run": dry})
                self.assertIn(status, (404, 422), body)
                self.assertNotIn("ok", out, body)
                self.assertNotIn("argv", out, body)
        self.assertEqual(self.stub.calls, [])
        status, _, out = self.post(self.body(hostile, esc="ESC-3", option="ok", dry_run=True))
        self.assertEqual((status, out["argv"][-4:]), (200, ["--resolution", "ok", "--", "ESC-3"]))

    def test_origin_must_be_the_servers_own(self):
        port = self.srv.port
        for origin in (None, "null", "", "http://evil.example", f"http://evil.example:{port}",
                       f"https://127.0.0.1:{port}", f"http://127.0.0.1:{port + 1}",
                       f"http://127.0.0.1:{port}.evil.example", "*"):
            self.assertEqual(self.post(self.body(), origin=origin)[0], 403, origin)
        self.assertEqual(self.post(self.body(dry_run=True), origin=f"http://localhost:{port}")[0], 200)
        self.assertEqual(self.stub.calls, [])

    def test_token_must_match(self):
        for token in (None, "", "wrong", TOKEN + "x", TOKEN[:-1], TOKEN.upper(), "é"):
            self.assertEqual(self.post(self.body(), token=token)[0], 403, token)
        self.assertEqual(self.stub.calls, [])

    def test_body_must_be_json(self):
        for ctype in (None, "text/plain", "application/x-www-form-urlencoded",
                      "multipart/form-data", "application/jsonp"):
            self.assertEqual(self.post(self.body(), ctype=ctype)[0], 415, ctype)
        self.assertEqual(self.post(b"not json")[0], 400)
        self.assertEqual(self.post(b"")[0], 400)
        self.assertEqual(self.post(b"x" * (server.MAX_BODY + 1))[0], 400)
        self.assertEqual(self.post(self.body(dry_run=True), ctype="application/json; charset=utf-8")[0], 200)
        self.assertEqual(self.stub.calls, [])

    def test_get_is_not_a_way_to_resolve(self):
        self.assertEqual(self.request("GET", "/api/resolve")[0], 404)

    def test_one_resolve_at_a_time(self):
        live, peak, lock = [0], [0], threading.Lock()
        original = self.stub.__call__

        def slow(cmd, **kw):
            with lock:
                live[0] += 1
                peak[0] = max(peak[0], live[0])
                time.sleep(0.1)
            with lock:
                live[0] -= 1
            return original(cmd, **kw)
        self.cli._run = slow
        results = []
        threads = [threading.Thread(target=lambda: results.append(
            self.post(self.body(self.beta, option="yes"))[0])) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results, [200] * 3)  # the stub does not resolve anything for real
        self.assertEqual(peak[0], 1)


if __name__ == "__main__":
    unittest.main()
