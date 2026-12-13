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
             "pushed_at": "2026-01-01T00:00:00Z",
             "description": "Alpha repo", "language": "Python"},
            {"full_name": "jone/b", "name": "b", "private": False,
             "clone_url": "", "html_url": "", "pushed_at": ""},
        ])
        cached = self.store.cached_repos()
        self.assertEqual(len(cached), 2)
        self.assertEqual(cached[0]["description"], "Alpha repo")
        self.assertEqual(cached[0]["language"], "Python")
        self.assertEqual(cached[1]["description"], "")
        self.store.set_selected(["jone/a"])
        selected = self.store.selected_repos()
        self.assertEqual([r["full_name"] for r in selected], ["jone/a"])
        self.assertTrue(selected[0]["private"])
        self.store.set_selected([])
        self.assertEqual(self.store.selected_repos(), [])

    def test_sync_state_roundtrip_and_touch(self):
        self.assertIsNone(self.store.get_sync_state("jone/a"))
        self.store.record_sync_state(
            "jone/a",
            owner="jone",
            refs_hash="abc123",
            head_sha="deadbeef",
            source_pushed_at="2026-01-01T00:00:00Z",
        )
        state = self.store.get_sync_state("jone/a")
        self.assertEqual(state["target_owner"], "jone")
        self.assertEqual(state["source_refs_hash"], "abc123")
        self.assertEqual(state["source_head"], "deadbeef")
        self.assertTrue(state["synced_at"])

        self.store.touch_sync_state("jone/a")
        touched = self.store.get_sync_state("jone/a")
        self.assertEqual(touched["source_refs_hash"], "abc123")
        self.assertEqual(touched["synced_at"], state["synced_at"])

        self.store.record_sync_state(
            "jone/a",
            owner="jone",
            refs_hash="def456",
            head_sha="cafe",
            source_pushed_at="",
        )
        self.assertEqual(self.store.get_sync_state("jone/a")["source_refs_hash"], "def456")
        self.assertEqual(len(self.store.sync_states()), 1)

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

    def test_migrates_legacy_schema_without_new_columns(self):
        import sqlite3

        legacy_path = os.path.join(self.tmp.name, "legacy.sqlite3")
        conn = sqlite3.connect(legacy_path)
        conn.executescript(
            """
            CREATE TABLE repo_cache (
                full_name TEXT PRIMARY KEY, name TEXT NOT NULL,
                private INTEGER NOT NULL DEFAULT 0,
                clone_url TEXT NOT NULL DEFAULT '',
                html_url TEXT NOT NULL DEFAULT '',
                pushed_at TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE selected_repos (
                full_name TEXT PRIMARY KEY, name TEXT NOT NULL,
                private INTEGER NOT NULL DEFAULT 0,
                clone_url TEXT NOT NULL DEFAULT '',
                html_url TEXT NOT NULL DEFAULT '',
                pushed_at TEXT NOT NULL DEFAULT ''
            );
            INSERT INTO repo_cache VALUES
                ('jone/old', 'old', 0, '', '', '2026-01-01T00:00:00Z');
            """
        )
        conn.commit()
        conn.close()

        migrated = Store(legacy_path)
        self.addCleanup(migrated.close)
        repos = migrated.cached_repos()
        self.assertEqual(repos[0]["full_name"], "jone/old")
        self.assertEqual(repos[0]["description"], "")
        self.assertEqual(repos[0]["language"], "")
        migrated.upsert_repos([
            {"full_name": "jone/old", "name": "old", "private": False,
             "clone_url": "", "html_url": "", "pushed_at": "2026-02-01T00:00:00Z",
             "description": "Now described", "language": "Go"},
        ])
        self.assertEqual(migrated.cached_repos()[0]["description"], "Now described")


if __name__ == "__main__":
    unittest.main()
