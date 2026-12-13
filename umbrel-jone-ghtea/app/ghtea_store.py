"""SQLite storage for ghtea: configuration, selected repos, sync runs."""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timezone

RUN_HISTORY_LIMIT = 200


def utcnow_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS repo_cache (
    full_name TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    private INTEGER NOT NULL DEFAULT 0,
    clone_url TEXT NOT NULL DEFAULT '',
    html_url TEXT NOT NULL DEFAULT '',
    pushed_at TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS selected_repos (
    full_name TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    private INTEGER NOT NULL DEFAULT 0,
    clone_url TEXT NOT NULL DEFAULT '',
    html_url TEXT NOT NULL DEFAULT '',
    pushed_at TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_full_name TEXT NOT NULL,
    trigger TEXT NOT NULL DEFAULT 'manual',
    status TEXT NOT NULL DEFAULT 'running',
    started_at TEXT NOT NULL,
    finished_at TEXT,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS repo_sync_state (
    full_name TEXT PRIMARY KEY,
    target_owner TEXT NOT NULL DEFAULT '',
    source_refs_hash TEXT NOT NULL DEFAULT '',
    source_head TEXT NOT NULL DEFAULT '',
    source_pushed_at TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL DEFAULT '',
    synced_at TEXT NOT NULL DEFAULT ''
);
"""


class Store:
    def __init__(self, db_path):
        parent = os.path.dirname(os.path.abspath(db_path))
        os.makedirs(parent, exist_ok=True)
        self.db_path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, timeout=30, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.executescript(SCHEMA)
            self._migrate_columns()
            self._conn.commit()
        try:
            os.chmod(db_path, 0o600)
        except OSError:
            pass

    def _migrate_columns(self):
        """Add description/language columns to databases from older releases."""
        for table in ("repo_cache", "selected_repos"):
            cols = {
                row[1]
                for row in self._conn.execute(f"PRAGMA table_info({table})")
            }
            for column in ("description", "language"):
                if column not in cols:
                    self._conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} "
                        "TEXT NOT NULL DEFAULT ''"
                    )

    # -- config ---------------------------------------------------------
    def get_config(self, key, default=""):
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM config WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else default

    def set_config(self, key, value):
        with self._lock:
            self._conn.execute(
                "INSERT INTO config(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    # -- repository cache + selection -----------------------------------
    def upsert_repos(self, repos):
        with self._lock:
            self._conn.executemany(
                "INSERT INTO repo_cache(full_name, name, private, clone_url, html_url, pushed_at, description, language) "
                "VALUES(:full_name, :name, :private, :clone_url, :html_url, :pushed_at, :description, :language) "
                "ON CONFLICT(full_name) DO UPDATE SET "
                "name=excluded.name, private=excluded.private, clone_url=excluded.clone_url, "
                "html_url=excluded.html_url, pushed_at=excluded.pushed_at, "
                "description=excluded.description, language=excluded.language",
                [
                    {
                        "full_name": r["full_name"],
                        "name": r["name"],
                        "private": 1 if r.get("private") else 0,
                        "clone_url": r.get("clone_url", ""),
                        "html_url": r.get("html_url", ""),
                        "pushed_at": r.get("pushed_at", ""),
                        "description": r.get("description", "") or "",
                        "language": r.get("language", "") or "",
                    }
                    for r in repos
                ],
            )
            self._conn.commit()

    def cached_repos(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM repo_cache ORDER BY full_name"
            ).fetchall()
        return [_repo_dict(row) for row in rows]

    def set_selected(self, full_names):
        """Replace the selection set; unknown names keep a minimal snapshot."""
        with self._lock:
            cache = {
                row["full_name"]: row
                for row in self._conn.execute("SELECT * FROM repo_cache").fetchall()
            }
            self._conn.execute("DELETE FROM selected_repos")
            stored = []
            for full_name in full_names:
                row = cache.get(full_name)
                if row:
                    snapshot = _row_snapshot(row)
                else:
                    snapshot = {
                        "full_name": full_name,
                        "name": full_name.split("/", 1)[-1],
                        "private": 0,
                        "clone_url": "",
                        "html_url": "",
                        "pushed_at": "",
                        "description": "",
                        "language": "",
                    }
                self._conn.execute(
                    "INSERT OR REPLACE INTO selected_repos"
                    "(full_name, name, private, clone_url, html_url, pushed_at, description, language) "
                    "VALUES(:full_name, :name, :private, :clone_url, :html_url, :pushed_at, :description, :language)",
                    snapshot,
                )
                stored.append(full_name)
            self._conn.commit()
        return stored

    def selected_repos(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM selected_repos ORDER BY full_name"
            ).fetchall()
        return [_repo_dict(row) for row in rows]

    def selected_set(self):
        return {repo["full_name"] for repo in self.selected_repos()}

    # -- per-repository sync state ---------------------------------------
    def get_sync_state(self, full_name):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM repo_sync_state WHERE full_name = ?", (full_name,)
            ).fetchone()
        return dict(row) if row else None

    def record_sync_state(
        self, full_name, *, owner, refs_hash, head_sha, source_pushed_at
    ):
        """Remember the source refs that the target now mirrors."""
        now = utcnow_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO repo_sync_state"
                "(full_name, target_owner, source_refs_hash, source_head, "
                "source_pushed_at, checked_at, synced_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(full_name) DO UPDATE SET "
                "target_owner=excluded.target_owner, "
                "source_refs_hash=excluded.source_refs_hash, "
                "source_head=excluded.source_head, "
                "source_pushed_at=excluded.source_pushed_at, "
                "checked_at=excluded.checked_at, synced_at=excluded.synced_at",
                (
                    full_name,
                    owner,
                    refs_hash,
                    head_sha or "",
                    source_pushed_at or "",
                    now,
                    now,
                ),
            )
            self._conn.commit()

    def touch_sync_state(self, full_name):
        """Mark an unchanged repository as checked without changing its refs."""
        with self._lock:
            self._conn.execute(
                "UPDATE repo_sync_state SET checked_at = ? WHERE full_name = ?",
                (utcnow_iso(), full_name),
            )
            self._conn.commit()

    def sync_states(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM repo_sync_state ORDER BY full_name"
            ).fetchall()
        return [dict(row) for row in rows]

    # -- sync runs --------------------------------------------------------
    def start_run(self, repo_full_name, trigger):
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO sync_runs(repo_full_name, trigger, status, started_at) "
                "VALUES(?, ?, 'running', ?)",
                (repo_full_name, trigger, utcnow_iso()),
            )
            self._conn.commit()
            return cur.lastrowid

    def finish_run(self, run_id, status, detail):
        with self._lock:
            self._conn.execute(
                "UPDATE sync_runs SET status = ?, finished_at = ?, detail = ? WHERE id = ?",
                (status, utcnow_iso(), detail, run_id),
            )
            self._conn.execute(
                "DELETE FROM sync_runs WHERE id NOT IN "
                "(SELECT id FROM sync_runs ORDER BY id DESC LIMIT ?)",
                (RUN_HISTORY_LIMIT,),
            )
            self._conn.commit()

    def list_runs(self, limit=50):
        limit = max(1, min(int(limit), RUN_HISTORY_LIMIT))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    def last_finished_run(self):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sync_runs WHERE status != 'running' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    def close(self):
        with self._lock:
            self._conn.close()


def _row_snapshot(row):
    return {
        "full_name": row["full_name"],
        "name": row["name"],
        "private": row["private"],
        "clone_url": row["clone_url"],
        "html_url": row["html_url"],
        "pushed_at": row["pushed_at"],
        "description": row["description"] or "",
        "language": row["language"] or "",
    }


def _repo_dict(row):
    return {
        "full_name": row["full_name"],
        "name": row["name"],
        "private": bool(row["private"]),
        "clone_url": row["clone_url"],
        "html_url": row["html_url"],
        "pushed_at": row["pushed_at"],
        "description": row["description"] or "",
        "language": row["language"] or "",
    }
