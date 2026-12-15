"""WB-02: the web command center's static client. Stdlib only. Checks the rules the
CSP and WEB-FLOW §4 depend on (no innerHTML, no inline script) and that the server
will serve every file the client ships; poll.js's logic runs under node when node is
installed."""

import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))

from webcc import server  # noqa: E402

STATIC = ROOT / "tools" / "company" / "webcc" / "static"
FILES = sorted(p for p in STATIC.iterdir() if p.is_file())
JS = [p for p in FILES if p.suffix == ".js"]

# Ways to turn a string into markup or code. Worker text must never reach any of them.
BANNED_JS = [r"\binnerHTML\b", r"\bouterHTML\b", r"\binsertAdjacentHTML\b", r"\bdocument\.write",
             r"\beval\s*\(", r"\bnew\s+Function\b", r"\bsrcdoc\b", r"\bsetTimeout\s*\(\s*[\"'`]",
             r"\bsetAttribute\s*\(\s*[\"']on", r"\bdangerouslySetInnerHTML\b"]


def served(path: str) -> bool:
    return Path(path).name in server.STATIC_FILES and "/" not in path.removeprefix("/static/")


class StaticSafety(unittest.TestCase):
    def test_client_files_exist(self):
        names = {p.name for p in FILES}
        self.assertTrue({"index.html", "app.js", "api.js", "poll.js", "needs.js", "base.css"} <= names)

    def test_no_markup_from_strings_in_any_script(self):
        for path in JS:
            text = path.read_text()
            for pattern in BANNED_JS:
                self.assertIsNone(re.search(pattern, text), f"{path.name} matches {pattern}")

    def test_index_html_has_no_inline_script_or_style(self):
        html = (STATIC / "index.html").read_text()
        scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I)
        self.assertTrue(scripts)
        for attrs, body in scripts:
            self.assertIn("src=", attrs, "an inline <script> is blocked by the CSP")
            self.assertEqual(body.strip(), "")
        self.assertIsNone(re.search(r"<style\b", html, re.I), "inline <style> is blocked by the CSP")
        self.assertIsNone(re.search(r"\sstyle\s*=", html, re.I), "a style attribute is blocked by the CSP")
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", html, re.I), "an inline event handler is blocked")
        self.assertIsNone(re.search(r"javascript:", html, re.I))

    def test_scripts_do_not_set_inline_styles(self):
        for path in JS:
            self.assertNotIn(".style.", path.read_text().replace("CSSStyle", ""), path.name)
            self.assertNotRegex(path.read_text(), r"""["']style["']\s*:""", path.name)

    def test_token_travels_only_in_the_header(self):
        api = (STATIC / "api.js").read_text()
        self.assertIn("X-Company-Token", api)
        self.assertIn("location.hash", api)
        for path in JS:
            text = path.read_text()
            self.assertNotRegex(text, r"(localStorage|sessionStorage|document\.cookie)", path.name)
            self.assertNotRegex(text, r"""fetch\([^)]*\?[^)]*t=""", path.name)

    def test_no_absolute_or_foreign_urls(self):
        for path in FILES:
            for url in re.findall(r"""(?:src|href|import[^"']*from)\s*=?\s*["'](https?:)?//[^"']+""", path.read_text()):
                self.fail(f"{path.name} reaches off the origin: {url}")


# BLOCKED (WB-02): needs.js and base.css are in this task's owned files but not in
# server.STATIC_FILES, and server.py is WB-01's. Until a one-line addition of both names
# lands there, the server answers 404 for them. This is expected to fail until then; once
# server.py is fixed these tests pass, unittest reports "unexpected success", and the
# decorator must be deleted.
pending_allowlist = unittest.expectedFailure


class Allowlist(unittest.TestCase):
    @pending_allowlist
    def test_every_static_file_is_served(self):
        missing = [p.name for p in FILES if p.name not in server.STATIC_FILES]
        self.assertEqual(missing, [], "add these names to STATIC_FILES in webcc/server.py")

    @pending_allowlist
    def test_every_reference_resolves_to_a_served_file(self):
        refs = []
        for path in FILES:
            refs += re.findall(r"""["'](/static/[^"']+)["']""", path.read_text())
        self.assertTrue(refs)
        for ref in set(refs):
            self.assertTrue(served(ref), f"{ref} is not in the server allowlist")
            # board.js, agents.js, pipeline.js and style.css are WB-03's: loaded on demand, may not exist yet
            if Path(ref).name not in {"board.js", "agents.js", "pipeline.js", "style.css"}:
                self.assertTrue((STATIC / Path(ref).name).is_file(), f"{ref} does not exist")

    @pending_allowlist
    def test_dynamic_screens_are_in_the_allowlist(self):
        app = (STATIC / "app.js").read_text()
        for name in re.findall(r"/static/(\w+\.js)", app):
            self.assertIn(name, server.STATIC_FILES)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class PollLogic(unittest.TestCase):
    SCRIPT = """
import {createPoller, staleSeconds, isStale, ageText} from %r;
const log = [];
const doc = {hidden: false, l: [], addEventListener(_, f) {this.l.push(f)}, removeEventListener(_, f) {this.l = this.l.filter(x => x !== f)},
  fire() {this.l.forEach(f => f())}};
let timers = [], next = 1;
const setTimer = (f, ms) => {timers.push({id: next, f, ms}); return next++};
const clearTimer = (id) => {timers = timers.filter(t => t.id !== id)};
const flush = () => new Promise(r => setImmediate(r));
const p = createPoller(async () => {log.push('fetch')}, {doc, setTimer, clearTimer, interval: 3000});
p.start(); await flush();
const out = {};
out.startFetches = log.length; out.scheduled = timers.map(t => t.ms);
timers.shift().f(); await flush();
out.afterTick = log.length;
doc.hidden = true; doc.fire();
out.timersWhenHidden = timers.length;
doc.hidden = false; doc.fire(); await flush();
out.afterVisible = log.length; out.timersAfterVisible = timers.length;
p.stop(); out.timersAfterStop = timers.length; out.listeners = doc.l.length;
out.stale = staleSeconds({read_at: '2026-12-15T12:00:00Z'}, '2026-12-15T12:01:00Z');
out.staleFlag = [isStale({read_at: '2026-12-15T12:00:00Z'}, '2026-12-15T12:00:30Z'),
                 isStale({read_at: '2026-12-15T12:00:00Z'}, '2026-12-15T12:01:00Z')];
out.ages = [ageText(4), ageText(180), ageText(7300), ageText(200000)];
console.log(JSON.stringify(out));
"""

    def test_poller_and_time_helpers(self):
        script = self.SCRIPT % (STATIC / "poll.js").as_uri()
        run = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = json.loads(run.stdout)
        self.assertEqual(out["startFetches"], 1)                # one fetch at start
        self.assertEqual(out["scheduled"], [3000])              # then every 3s
        self.assertEqual(out["afterTick"], 2)
        self.assertEqual(out["timersWhenHidden"], 0)            # hidden: nothing scheduled
        self.assertEqual(out["afterVisible"], 3)                # one fetch on becoming visible
        self.assertEqual(out["timersAfterVisible"], 1)          # and the loop resumes
        self.assertEqual((out["timersAfterStop"], out["listeners"]), (0, 0))
        self.assertEqual(out["stale"], 60)
        self.assertEqual(out["staleFlag"], [False, True])
        self.assertEqual(out["ages"], ["4s", "3m", "2h", "2d"])


if __name__ == "__main__":
    unittest.main()
