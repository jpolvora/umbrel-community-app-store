import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime

import support
import server as server_module


class TestApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        self.work, self.source_bare = support.make_source_repo(root)
        self.target_bare = os.path.join(root, "target", "demo.git")
        self.state = {"exists": False, "creates": 0, "deleted": None}

        def gh_user(record):
            if record["headers"].get("Authorization") == "Bearer good-token":
                return 200, {"login": "jone"}
            return 401, {"message": "Bad credentials"}

        def gh_repos(record):
            return 200, [{
                "full_name": "jone/demo",
                "name": "demo",
                "private": False,
                "clone_url": self.source_bare,
                "html_url": "https://example.invalid/jone/demo",
                "pushed_at": "2026-01-01T00:00:00Z",
            }]

        def gt_user(record):
            return 200, {"login": "jone"}

        def gt_get(record):
            if self.state["exists"]:
                return 200, {"name": "demo"}
            return 404, {"message": "not found"}

        def gt_create(record):
            self.state["creates"] += 1
            os.makedirs(os.path.dirname(self.target_bare), exist_ok=True)
            support.run_git(["init", "--bare", self.target_bare])
            self.state["exists"] = True
            return 201, {"name": "demo"}

        def gt_get_any(record):
            if self.state["exists"]:
                return 200, {"name": "probe"}
            return 404, {"message": "not found"}

        def gt_delete(record):
            self.state["deleted"] = record["path"]
            self.state["exists"] = False
            return 204, {}

        self.gh_fake = support.FakeServer({
            ("GET", "/user"): gh_user,
            ("GET", "/user/repos"): gh_repos,
        })
        self.gt_fake = support.FakeServer({
            ("GET", "/api/v1/user"): gt_user,
            ("GET", "/api/v1/repos/jone/demo"): gt_get,
            ("GET", "/api/v1/repos/jone/*"): gt_get_any,
            ("POST", "/api/v1/user/repos"): gt_create,
            ("DELETE", "/api/v1/repos/*"): gt_delete,
        })
        self.addCleanup(self.gh_fake.stop)
        self.addCleanup(self.gt_fake.stop)

        self.httpd, self.ctx = server_module.create_server(
            "127.0.0.1", 0, os.path.join(root, "data"),
            github_api_base=self.gh_fake.base_url,
            op_timeout=120,
            start_scheduler=False,
        )
        self.ctx.engine.push_url_override = lambda owner, name: self.target_bare
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.httpd.server_close)

    # -- helpers ------------------------------------------------------------
    def req(self, method, path, body=None, header=True):
        data = json.dumps(body).encode() if body is not None else None
        headers = {}
        if data:
            headers["Content-Type"] = "application/json"
        if header and method in ("POST", "PUT"):
            headers["X-Ghtea"] = "1"
        request = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")

    def configure_all(self):
        status, _ = self.req("PUT", "/api/config/github", {"token": "good-token"})
        self.assertEqual(status, 200)
        status, _ = self.req("PUT", "/api/config/gitea", {
            "base_url": self.gt_fake.base_url, "owner": "jone", "token": "gt-token",
        })
        self.assertEqual(status, 200)

    def select_demo(self):
        status, data = self.req("GET", "/api/repos?refresh=1")
        self.assertEqual(status, 200)
        status, _ = self.req("PUT", "/api/repos/selection", {"selected": ["jone/demo"]})
        self.assertEqual(status, 200)

    def wait_runs_done(self, count=1):
        def done():
            runs = self.ctx.store.list_runs(10)
            finished = [r for r in runs if r["status"] != "running"]
            return len(finished) >= count
        return support.wait_for(done, timeout=60)

    # -- tests ---------------------------------------------------------------
    def test_root_and_health(self):
        with urllib.request.urlopen(self.base + "/", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn(b"GitHub to Gitea synchronizer", resp.read())
        status, data = self.req("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(data["version"], "1.2.0")

    def test_tokens_never_returned(self):
        self.configure_all()
        status, data = self.req("GET", "/api/config")
        self.assertEqual(status, 200)
        raw = json.dumps(data)
        self.assertNotIn("good-token", raw)
        self.assertNotIn("gt-token", raw)
        self.assertTrue(data["github"]["has_token"])
        self.assertTrue(data["gitea"]["has_token"])

    def test_mutation_requires_header(self):
        status, _ = self.req("PUT", "/api/config/github", {"token": "x"}, header=False)
        self.assertEqual(status, 403)

    def test_test_connections(self):
        status, data = self.req("POST", "/api/test/github", {"token": "good-token"})
        self.assertEqual((status, data.get("ok"), data.get("login")), (200, True, "jone"))
        status, data = self.req("POST", "/api/test/github", {"token": "wrong"})
        self.assertEqual((status, data.get("ok")), (200, False))
        self.configure_all()
        status, data = self.req("POST", "/api/test/gitea", {})
        self.assertEqual((status, data.get("ok"), data.get("login")), (200, True, "jone"))

    def test_missing_config_errors(self):
        status, data = self.req("GET", "/api/repos?refresh=1")
        self.assertEqual(status, 400)
        self.assertIn("GitHub token", data["error"])
        status, data = self.req("POST", "/api/sync", {})
        self.assertEqual(status, 400)

    def test_repo_ordering(self):
        self.ctx.store.upsert_repos([
            {"full_name": "jone/b", "name": "b", "private": False,
             "clone_url": "", "html_url": "", "pushed_at": "2026-03-01T10:00:00Z",
             "description": "Bee", "language": "Go"},
            {"full_name": "jone/a", "name": "a", "private": False,
             "clone_url": "", "html_url": "", "pushed_at": "2026-03-01T10:00:00Z"},
            {"full_name": "jone/c", "name": "c", "private": False,
             "clone_url": "", "html_url": "", "pushed_at": "2026-01-01T10:00:00Z"},
            {"full_name": "jone/d", "name": "d", "private": False,
             "clone_url": "", "html_url": "", "pushed_at": ""},
        ])

        def names(path):
            status, data = self.req("GET", path)
            self.assertEqual(status, 200)
            return [r["full_name"] for r in data["repos"]]

        # Default: newest pushed first, ties by name A-Z, missing pushed_at last.
        self.assertEqual(
            names("/api/repos"), ["jone/a", "jone/b", "jone/c", "jone/d"]
        )
        self.assertEqual(
            names("/api/repos?sort=pushed_at&order=asc"),
            ["jone/c", "jone/a", "jone/b", "jone/d"],
        )
        self.assertEqual(
            names("/api/repos?sort=name&order=desc"),
            ["jone/d", "jone/c", "jone/b", "jone/a"],
        )
        # Invalid params fall back to the default ordering.
        self.assertEqual(
            names("/api/repos?sort=bogus&order=sideways"),
            ["jone/a", "jone/b", "jone/c", "jone/d"],
        )
        status, data = self.req("GET", "/api/repos")
        by_name = {r["full_name"]: r for r in data["repos"]}
        self.assertEqual(by_name["jone/b"]["description"], "Bee")
        self.assertEqual(by_name["jone/b"]["language"], "Go")

    def test_listing_and_selection_persist(self):
        self.configure_all()
        self.select_demo()
        status, data = self.req("GET", "/api/repos")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["repos"]), 1)
        self.assertTrue(data["repos"][0]["selected"])

    def test_sync_end_to_end_and_conflict(self):
        self.configure_all()
        self.select_demo()
        # Single-flight: hold the engine lock, sync must conflict.
        self.assertTrue(self.ctx.engine._lock.acquire(blocking=False))
        try:
            status, _ = self.req("POST", "/api/sync", {})
            self.assertEqual(status, 409)
        finally:
            self.ctx.engine._lock.release()
        status, data = self.req("POST", "/api/sync", {})
        self.assertEqual(status, 202)
        self.assertFalse(data.get("force"))
        self.assertTrue(self.wait_runs_done(1))
        runs = self.ctx.store.list_runs(5)
        self.assertEqual(runs[0]["status"], "success")
        self.assertEqual(self.state["creates"], 1)
        self.assertEqual(support.ref_map(self.target_bare), support.ref_map(self.source_bare))

        # An unchanged repository is skipped on the next run.
        status, data = self.req("POST", "/api/sync", {})
        self.assertEqual(status, 202)
        self.assertTrue(self.wait_runs_done(2))
        self.assertIn("skipped", self.ctx.store.list_runs(5)[0]["detail"])

        # Force re-push bypasses the fingerprint check.
        status, data = self.req("POST", "/api/sync", {"force": True})
        self.assertEqual((status, data.get("force")), (202, True))
        self.assertTrue(self.wait_runs_done(3))
        self.assertNotIn("skipped", self.ctx.store.list_runs(5)[0]["detail"])

    def test_dry_run_requires_config(self):
        status, data = self.req("POST", "/api/test/sync", {})
        self.assertEqual(status, 400)
        self.assertIn("GitHub token", data["error"])

    def test_dry_run_end_to_end(self):
        self.configure_all()
        self.select_demo()
        status, data = self.req("POST", "/api/test/sync", {})
        self.assertEqual((status, data.get("dry_run")), (202, True))
        self.assertTrue(self.wait_runs_done(1))
        runs = self.ctx.store.list_runs(5)
        self.assertEqual(runs[0]["trigger"], "dry-run")
        self.assertEqual(runs[0]["status"], "success")
        self.assertIn("probe deleted", runs[0]["detail"])
        probe = runs[0]["repo_full_name"]
        self.assertTrue(probe.startswith("jone/ghtea-dryrun-probe-"))
        self.assertEqual(self.state["deleted"], "/api/v1/repos/" + probe)
        self.assertEqual(support.ref_map(self.target_bare), support.ref_map(self.source_bare))

    def test_schedule_validation_widget_and_tick(self):
        self.configure_all()
        self.select_demo()
        status, data = self.req("PUT", "/api/schedule", {"enabled": True, "cron": "nope"})
        self.assertEqual(status, 400)
        status, data = self.req("PUT", "/api/schedule", {"enabled": True, "cron": "0 4 * * *"})
        self.assertEqual(status, 200)
        self.assertTrue(data["next_run"].endswith("T04:00:00"))
        status, widget = self.req("GET", "/api/widget")
        self.assertEqual(status, 200)
        self.assertEqual(widget["type"], "three-stats")
        self.assertEqual(len(widget["items"]), 3)
        self.assertEqual(widget["items"][0]["text"], "1")
        # Fire the scheduler manually at a matching time.
        self.assertTrue(self.ctx.scheduler.tick(now=datetime(2026, 1, 5, 4, 0)))
        self.assertTrue(self.wait_runs_done(1))
        self.assertEqual(self.ctx.store.list_runs(5)[0]["trigger"], "schedule")


if __name__ == "__main__":
    unittest.main()
