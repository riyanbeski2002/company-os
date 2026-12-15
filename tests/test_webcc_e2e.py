"""WB-03: the web command center end to end. Starts the real server on a free port
with a scratch registry, fetches index.html and follows every script, stylesheet and
ES module import it leads to (app.js's dynamic screen modules included), asserting
each answers 200 with the right content type. The loader in app.js swallows a failed
screen import, so a file missing from the allowlist would otherwise show up only as
"this screen is not part of this build yet" in a browser."""

import http.client
import json
import re
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

import portfolio  # noqa: E402
from tui import backend, recent  # noqa: E402
from webcc import server  # noqa: E402

STATIC = ROOT / "tools" / "company" / "webcc" / "static"
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}

HTML_REF = re.compile(r"""<(?:script|link)\b[^>]*?\b(?:src|href)\s*=\s*["']([^"']+)["']""", re.I)
# import x from "p" / import {a} from "p" / import "p" / import("p") / a string literal
# that is a /static/ path (app.js keeps its screen modules in a table).
JS_REF = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*)["']([^"']+)["']|["'](/static/[\w./-]+)["']""")
NAMED_IMPORT = re.compile(r"""\bimport\s*\{([^}]*)\}\s*from\s*["']([^"']+)["']""")
LOCAL = re.compile(r"^(/|\./|\.\./)")


def exports(source: str) -> set:
    names = set(re.findall(r"\bexport\s+(?:async\s+)?(?:function\*?|class|const|let|var)\s+(\w+)", source))
    for group in re.findall(r"\bexport\s*\{([^}]*)\}", source):
        names |= {part.split(" as ")[-1].strip() for part in group.split(",") if part.strip()}
    return names


class EndToEnd(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_path = Path(tmp.name).resolve()
        portfolio._cache.clear()
        repo = tmp_path / "repo"  # a scratch registry with one onboarded repo
        (repo / ".company" / "events").mkdir(parents=True)
        (repo / ".company" / "events" / "events.jsonl").write_text("", encoding="utf-8")
        recents = recent.Recents(tmp_path / "recent.json")
        recents.add(repo)
        cli = backend.CompanyCLI(tmp_path, recents=recents)
        self.bound = True
        try:
            self.srv = server.CommandCenter("127.0.0.1", 0, cli)
            threading.Thread(target=self.srv.serve_forever, daemon=True).start()
            self.addCleanup(self.srv.shutdown)
        except PermissionError:
            # A sandbox that refuses to listen: the same server and handler, fed over a
            # socketpair instead of a port (what tests/test_webcc_server.py does).
            self.bound = False
            self.srv = server.CommandCenter("127.0.0.1", 48765, cli, bind_and_activate=False)
        self.addCleanup(self.srv.server_close)

    def get(self, path):
        if self.bound:
            conn = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
            self.addCleanup(conn.close)
            conn.request("GET", path)
            resp = conn.getresponse()
        else:
            client, served = socket.socketpair()
            self.addCleanup(client.close)
            self.srv.process_request(served, ("127.0.0.1", 50000))  # a thread; closes `served`
            client.settimeout(10)
            client.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.srv.port}\r\n\r\n".encode())
            resp = http.client.HTTPResponse(client, method="GET")
            resp.begin()
        return resp.status, resp.getheader("Content-Type", ""), resp.read().decode("utf-8", "replace")

    def crawl(self) -> dict:
        """{url path: (status, content type, body)} for everything index.html reaches."""
        seen, todo = {}, ["/"]
        while todo:
            url = todo.pop()
            if url in seen:
                continue
            seen[url] = self.get(url)
            status, ctype, body = seen[url]
            if status != 200:
                continue
            if url == "/":
                refs = HTML_REF.findall(body)
            elif url.endswith(".js"):
                refs = [a or b for a, b in JS_REF.findall(body)]
            else:
                refs = []
            for ref in refs:
                if ref.startswith(("http:", "https:", "//", "data:", "#")):
                    self.fail(f"{url} reaches off the origin: {ref}")
                if LOCAL.match(ref):
                    todo.append(urlsplit(Path(url).parent.joinpath(ref).as_posix()
                                         if not ref.startswith("/") else ref).path)
        return seen

    def test_every_file_index_html_reaches_is_served_with_its_type(self):
        seen = self.crawl()
        self.assertGreater(len(seen), 5, sorted(seen))
        for url, (status, ctype, body) in sorted(seen.items()):
            self.assertEqual(status, 200, f"{url} answered {status}")
            want = TYPES[Path(url).suffix or ".html"]
            self.assertTrue(ctype.startswith(want), f"{url} is {ctype!r}, want {want}")
            self.assertTrue(body.strip(), f"{url} is empty")

    def test_index_html_reaches_every_shipped_file(self):
        reached = {Path(url).name for url in self.crawl() if url != "/"} | {"index.html"}
        self.assertEqual(reached, {p.name for p in STATIC.iterdir() if p.is_file()},
                         "a shipped file nothing loads, or a load of a file that is not shipped")

    def test_the_page_links_both_stylesheets_and_the_entry_module(self):
        refs = HTML_REF.findall(self.get("/")[2])
        for want in ("/static/base.css", "/static/screens.css", "/static/app.js"):
            self.assertIn(want, refs)

    def test_every_named_import_is_exported_by_the_file_it_names(self):
        for path in STATIC.glob("*.js"):
            for names, ref in NAMED_IMPORT.findall(path.read_text()):
                target = STATIC / Path(ref).name
                self.assertTrue(target.is_file(), f"{path.name} imports {ref}")
                wanted = {n.split(" as ")[0].strip() for n in names.split(",") if n.strip()}
                self.assertLessEqual(wanted, exports(target.read_text()), f"{path.name} <- {ref}")

    def test_the_api_the_screens_read_answers(self):
        status, ctype, body = self.get("/api/portfolio")
        self.assertEqual((status, ctype.split(";")[0]), (200, "application/json"))
        data = json.loads(body)
        self.assertEqual(len(data["repos"]), 1)
        rid = data["repos"][0]["id"]
        self.assertEqual(self.get(f"/api/repo/{rid}/pipeline")[0], 200)


class Allowlist(unittest.TestCase):
    def test_allowlist_and_static_folder_name_the_same_files(self):
        shipped = {p.name for p in STATIC.iterdir() if p.is_file()}
        self.assertEqual(set(server.STATIC_FILES), shipped,
                         "STATIC_FILES in webcc/server.py must list exactly the files in static/")

    def test_every_allowlisted_type_matches_its_extension(self):
        for name, ctype in server.STATIC_FILES.items():
            self.assertTrue(ctype.startswith(TYPES[Path(name).suffix]), name)


if __name__ == "__main__":
    unittest.main()
