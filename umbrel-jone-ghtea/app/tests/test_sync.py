import os
import tempfile
import unittest

import support
from ghtea_store import Store
from ghtea_sync import SyncEngine


class TestSyncEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        self.work, self.source_bare = support.make_source_repo(root)
        self.target_bare = os.path.join(root, "target", "demo.git")
        self.state = {"exists": False, "creates": 0, "deleted": []}

        def user(record):
            return 200, {"login": "jone"}

        def get_repo(record):
            if self.state["exists"]:
                return 200, {"name": "demo"}
            return 404, {"message": "not found"}

        def create_repo(record):
            self.state["creates"] += 1
            # Emulate Gitea creating an empty repo the push can land in.
            os.makedirs(os.path.dirname(self.target_bare), exist_ok=True)
            support.run_git(["init", "--bare", self.target_bare])
            self.state["exists"] = True
            return 201, {"name": "demo"}

        def delete_repo(record):
            self.state["deleted"].append(record["path"])
            self.state["exists"] = False
            return 204, {}

        self.fake = support.FakeServer({
            ("GET", "/api/v1/user"): user,
            ("GET", "/api/v1/repos/jone/demo"): get_repo,
            ("GET", "/api/v1/repos/jone/*"): get_repo,
            ("POST", "/api/v1/user/repos"): create_repo,
            ("DELETE", "/api/v1/repos/*"): delete_repo,
        })
        self.addCleanup(self.fake.stop)
        self.gh_fake = support.FakeServer({
            ("GET", "/user"): lambda record: (200, {"login": "jone"}),
        })
        self.addCleanup(self.gh_fake.stop)

        self.store = Store(os.path.join(root, "g.sqlite3"))
        self.addCleanup(self.store.close)
        self.store.set_config("gitea_base_url", self.fake.base_url)
        self.store.set_config("gitea_token", "gitea-test-token")
        self.store.set_config("gitea_owner", "jone")
        self.store.set_config("github_token", "github-test-token")

        self.engine = SyncEngine(
            self.store, tmp_root=os.path.join(root, "clones"), op_timeout=120,
            github_api_base=self.gh_fake.base_url,
        )
        self.engine.push_url_override = lambda owner, name: self.target_bare
        self.repo = {
            "full_name": "jone/demo",
            "name": "demo",
            "private": False,
            "clone_url": self.source_bare,
            "html_url": "",
            "pushed_at": "",
        }

    def test_create_then_push_mirror(self):
        summary = self.engine.run_all([self.repo], "manual")
        self.assertEqual(summary["results"][0]["status"], "success")
        self.assertIn("created and synced", summary["results"][0]["detail"])
        self.assertEqual(self.state["creates"], 1)
        self.assertEqual(support.ref_map(self.target_bare), support.ref_map(self.source_bare))
        # Temp clone cleaned up.
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "clones", "demo")))
        runs = self.store.list_runs()
        self.assertEqual(runs[0]["status"], "success")

    def test_update_existing_target(self):
        self.engine.run_all([self.repo], "manual")
        support.commit_all(self.work, "README.md", "# demo v2\n", "second")
        support.run_git(["push", self.source_bare, "main"], cwd=self.work)
        summary = self.engine.run_all([self.repo], "schedule")
        self.assertEqual(summary["results"][0]["status"], "success")
        self.assertIn("updated", summary["results"][0]["detail"])
        self.assertEqual(self.state["creates"], 1)  # not recreated
        self.assertEqual(support.ref_map(self.target_bare), support.ref_map(self.source_bare))

    def test_failure_isolated_and_recorded(self):
        bad = dict(self.repo, full_name="jone/nope", name="nope",
                   clone_url=os.path.join(self.tmp.name, "missing.git"))
        summary = self.engine.run_all([bad, self.repo], "manual")
        statuses = [r["status"] for r in summary["results"]]
        self.assertEqual(statuses, ["failed", "success"])
        runs = {r["repo_full_name"]: r for r in self.store.list_runs()}
        self.assertEqual(runs["jone/nope"]["status"], "failed")
        self.assertNotIn("github-test-token", runs["jone/nope"]["detail"])
        self.assertNotIn("gitea-test-token", runs["jone/nope"]["detail"])
        # The good repo still synced despite the earlier failure.
        self.assertEqual(support.ref_map(self.target_bare), support.ref_map(self.source_bare))

    def test_dry_run_with_cached_repo(self):
        self.store.upsert_repos([self.repo])
        summary = self.engine.run_dry_run()
        self.assertTrue(summary["ok"], summary)
        self.assertTrue(summary["probe_deleted"])
        self.assertTrue(summary["probe"].startswith("jone/ghtea-dryrun-probe-"))
        self.assertEqual(self.state["creates"], 1)
        self.assertEqual(
            self.state["deleted"],
            ["/api/v1/repos/" + summary["probe"]],
        )
        # The push really landed in the (fake) target before deletion.
        self.assertEqual(support.ref_map(self.target_bare), support.ref_map(self.source_bare))
        runs = self.store.list_runs()
        self.assertEqual(runs[0]["trigger"], "dry-run")
        self.assertEqual(runs[0]["status"], "success")
        self.assertIn("probe deleted", runs[0]["detail"])
        self.assertNotIn("github-test-token", runs[0]["detail"])
        self.assertNotIn("gitea-test-token", runs[0]["detail"])
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp.name, "clones", "dry-run-source.git")
        ))

    def test_dry_run_with_synthetic_source(self):
        summary = self.engine.run_dry_run()
        self.assertTrue(summary["ok"], summary)
        self.assertTrue(any("synthetic" in s for s in summary["steps"]))
        self.assertTrue(summary["probe_deleted"])


if __name__ == "__main__":
    unittest.main()
