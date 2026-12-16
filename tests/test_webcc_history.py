"""WV-01: GET /api/history on the web server, over temp repos with hand-written
logs. Same harness as test_webcc_server (a server that never binds)."""

import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "company"))
sys.path.insert(0, str(ROOT))

import history  # noqa: E402
from tests.test_webcc_server import Base  # noqa: E402

TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


def ev(seq, name, task="T-1", actor="a", hour=1, **data):
    return {"seq": seq, "project": "p", "ts": f"{TODAY}T{hour:02d}:00:00Z", "event": name,
            "actor": actor, "task": task, "data": data}


class History(Base):
    def setUp(self):
        super().setUp()
        history._cache.clear()

    def get(self, query="", **kw):
        return self.request("GET", "/api/history" + query, **kw)

    def two_repos(self):
        self.repo("alpha", [ev(1, "REVIEW_PASSED"), ev(2, "WORKER_STARTED", actor="w", role="x"),
                            ev(3, "WORKER_EXITED", actor="w", hour=2, cost_usd_estimate=0.5)])
        self.repo("beta", [ev(1, "REVIEW_FAILED"), ev(2, "TASK_ASSIGNED", hour=3)])
        self.start()

    def test_merges_every_registry_repo_tagged_with_its_id(self):
        self.two_repos()
        status, resp, body = self.get("?days=2")
        self.assertEqual(status, 200)
        ids = {r["repo"]: r["id"] for r in body["repos"]}
        self.assertEqual(set(ids), {"alpha", "beta"})
        self.assertTrue(all(r["error"] is None for r in body["repos"]))
        today = [d for d in body["days"] if d["date"] == TODAY]
        self.assertEqual([(d["repo"], d["repo_id"], d["gate_pass"], d["gate_fail"], d["spend_settled"])
                          for d in today],
                         [("alpha", ids["alpha"], 1, 0, 0.5), ("beta", ids["beta"], 0, 1, 0.0)])
        self.assertEqual(len(body["days"]), 4)  # 2 days x 2 repos
        self.assertEqual([(t["repo"], t["to"]) for t in body["transitions"]],
                         [("alpha", "IN_PROGRESS"), ("beta", "READY")])
        self.assertEqual([(w["repo_id"], w["usd"]) for w in body["workers"]], [(ids["alpha"], 0.5)])
        self.assertIn("generated_at", body)

    def test_default_is_14_days(self):
        self.two_repos()
        _, _, body = self.get()
        self.assertEqual(len({d["date"] for d in body["days"]}), 14)

    def test_days_must_be_a_whole_number_from_1_to_90(self):
        self.two_repos()
        for query in ("?days=0", "?days=91", "?days=-1", "?days=x", "?days=", "?days=1.5",
                      "?days=1&days=2", "?days=0000009999"):
            status, _, body = self.get(query)
            self.assertEqual(status, 400, query)
            self.assertIn("days", body["error"])
        for query in ("?days=1", "?days=90", "?days=007", "?x=1"):
            self.assertEqual(self.get(query)[0], 200, query)

    def test_a_repo_that_cannot_be_read_reports_error_and_the_rest_still_serve(self):
        self.two_repos()
        bad = self.repo("gamma")
        (bad / ".company" / "events" / "events.jsonl").write_text("{not json\n")
        _, _, body = self.get()
        errors = {r["repo"]: r["error"] for r in body["repos"]}
        self.assertIsNone(errors["alpha"])
        self.assertIn("cannot read the event log", errors["gamma"])
        self.assertNotIn("gamma", {d["repo"] for d in body["days"]})

    def test_a_folder_that_is_not_onboarded_reports_error(self):
        self.two_repos()
        gone = self.repo("delta")
        for p in (gone / ".company" / "events" / "events.jsonl", gone / ".company" / "events"):
            p.unlink() if p.is_file() else p.rmdir()
        _, _, body = self.get()
        error = next(r["error"] for r in body["repos"] if r["repo"] == "delta")
        self.assertTrue(error)

    def test_bad_host_is_421(self):
        self.two_repos()
        self.assertEqual(self.get(host="evil.example:80")[0], 421)

    def test_only_get(self):
        self.two_repos()
        for method in ("POST", "PUT", "DELETE", "HEAD"):
            self.assertEqual(self.request(method, "/api/history")[0], 405 if method != "POST" else 404,
                             method)

    def test_no_store_and_etag_with_304(self):
        self.two_repos()
        status, resp, _ = self.get("?days=3")
        self.assertEqual(resp.getheader("Cache-Control"), "no-store")
        etag = resp.getheader("ETag")
        self.assertTrue(etag)
        status, resp2, body2 = self.get("?days=3", headers={"If-None-Match": etag})
        self.assertEqual((status, body2), (304, b""))
        self.assertEqual(resp2.getheader("Cache-Control"), "no-store")
        # another window is another body: the old tag must not match it
        self.assertEqual(self.get("?days=4", headers={"If-None-Match": etag})[0], 200)
        # a changed log is a changed ETag
        self.write_log(self.tmp / "alpha", [ev(1, "REVIEW_PASSED"), ev(2, "REVIEW_PASSED")])
        status, resp3, _ = self.get("?days=3", headers={"If-None-Match": etag})
        self.assertEqual(status, 200)
        self.assertNotEqual(resp3.getheader("ETag"), etag)

    def test_a_nan_or_infinite_cost_is_not_served(self):
        # security finding: a forged cost_usd_estimate of NaN / 1e999 reached the body
        # as a bare NaN / Infinity, which is not JSON
        path = self.repo("alpha")
        (path / ".company" / "events" / "events.jsonl").write_text("".join(
            '{"seq": %d, "project": "p", "ts": "%sT01:00:00Z", "event": "WORKER_EXITED", '
            '"actor": "w%d", "task": "T-1", "data": {"cost_usd_estimate": %s}}\n'
            % (i, TODAY, i, cost) for i, cost in enumerate(["NaN", "1e999", "-1", "0.5"])))
        self.start()
        status, _, body = self.get("?days=1")
        self.assertEqual(status, 200)
        self.assertEqual([d["spend_settled"] for d in body["days"]], [0.5])
        json.dumps(body, allow_nan=False)

    def test_a_response_holding_nan_is_a_json_500_not_a_bare_nan(self):
        # portfolio.py still sums a NaN cost; the server answers rather than emit it or drop
        path = self.repo("alpha")
        (path / ".company" / "events" / "events.jsonl").write_text(
            '{"seq": 1, "project": "p", "ts": "%sT01:00:00Z", "event": "WORKER_EXITED", '
            '"actor": "w", "task": "T-1", "data": {"cost_usd_estimate": NaN}}\n' % TODAY)
        self.start()
        status, resp, body = self.request("GET", "/api/portfolio")
        self.assertIn(status, (200, 500))
        self.assertEqual(resp.getheader("Content-Type"), "application/json")
        json.dumps(body, allow_nan=False)
        from webcc import server
        sent = []
        handler = server.Handler.__new__(server.Handler)
        handler._send = lambda *args: sent.append(args)
        handler._json(200, {"x": float("nan")}, {"ETag": '"t"'})
        self.assertEqual(sent, [(500, b'{"error": "response holds a non-finite number"}',
                                 "application/json", None)])

    def test_the_static_allowlist_is_untouched(self):
        from webcc import server
        self.assertNotIn("history", " ".join(server.STATIC_FILES))


if __name__ == "__main__":
    unittest.main()
