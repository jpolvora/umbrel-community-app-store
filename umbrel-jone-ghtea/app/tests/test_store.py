import os
import tempfile
import unittest

import support  # noqa: F401
from ghtea_store import Store


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(os.path.join(self.tmp.name, "g.sqlite3"))
        self.addCleanup(self.store.close)

    def test_config_roundtrip(self):
        self.assertEqual(self.store.get_config("k", "dflt"), "dflt")
        self.store.set_config("k", "v1")
        self.store.set_config("k", "v2")
        self.assertEqual(self.store.get_config("k"), "v2")

    def test_repo_cache_and_selection(self):
        self.store.upsert_repos([
            {"full_name": "jone/a", "name": "a", "private": True,
             "clone_url": "https://example.invalid/a.git", "html_url": "",
             "pushed_at": "2026-01-01T00:00:00Z"},
            {"full_name": "jone/b", "name": "b", "private": False,
             "clone_url": "", "html_url": "", "pushed_at": ""},
        ])
        self.assertEqual(len(self.store.cached_repos()), 2)
        self.store.set_selected(["jone/a"])
        selected = self.store.selected_repos()
        self.assertEqual([r["full_name"] for r in selected], ["jone/a"])
        self.assertTrue(selected[0]["private"])
        self.store.set_selected([])
        self.assertEqual(self.store.selected_repos(), [])

    def test_runs_lifecycle(self):
        rid = self.store.start_run("jone/a", "manual")
        self.assertEqual(self.store.list_runs()[0]["status"], "running")
        self.store.finish_run(rid, "success", "done")
        runs = self.store.list_runs()
        self.assertEqual(runs[0]["status"], "success")
        self.assertEqual(runs[0]["detail"], "done")
        self.assertIsNotNone(runs[0]["finished_at"])
        self.assertEqual(self.store.last_finished_run()["id"], rid)

    def test_unknown_selected_name_gets_snapshot(self):
        self.store.set_selected(["jone/gone"])
        selected = self.store.selected_repos()
        self.assertEqual(selected[0]["name"], "gone")


if __name__ == "__main__":
    unittest.main()
