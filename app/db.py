"""SQLite cache. One short-lived connection per call, so any thread may use it safely.

Holds: the local profile (argon2 hash only), app settings, cached assignments and iMath
problems, solved-problem cache and per-platform sync state. No site passwords live here;
those are in Windows Credential Manager (see credentials.py).
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional

from app import paths
from app.models import Assignment, ImathProblem, from_iso, to_iso, utcnow

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    remember_digest TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    id TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    due_at TEXT,
    status TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    attachments TEXT NOT NULL DEFAULT '[]',
    notified_due TEXT,
    seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assignments_platform ON assignments(platform);
CREATE TABLE IF NOT EXISTS imath_problems (
    id TEXT PRIMARY KEY,
    assignment_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    ext_id TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    images TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_problems_assignment ON imath_problems(assignment_id);
CREATE TABLE IF NOT EXISTS solved (
    problem_key TEXT PRIMARY KEY,
    solution_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sync_state (
    platform TEXT PRIMARY KEY,
    last_attempt_at TEXT,
    last_success_at TEXT,
    ok INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT ''
);
"""


class Database:
    def __init__(self, path: Optional[Path] = None):
        self._path = path
        self.init()

    @property
    def path(self) -> Path:
        return self._path or paths.db_path()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        p = self.path
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(p, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        with self.connect() as c:
            c.execute("PRAGMA journal_mode = WAL")
            c.executescript(_SCHEMA)
            c.execute("PRAGMA user_version = %d" % SCHEMA_VERSION)

    # ------------------------------------------------------------------ profile
    def has_profile(self) -> bool:
        with self.connect() as c:
            return c.execute("SELECT 1 FROM profile WHERE id = 1").fetchone() is not None

    def create_profile(self, username: str, password_hash: str) -> None:
        with self.connect() as c:
            c.execute(
                "INSERT INTO profile (id, username, password_hash, created_at) VALUES (1, ?, ?, ?)",
                (username, password_hash, to_iso(utcnow())),
            )

    def get_profile(self) -> Optional[dict]:
        with self.connect() as c:
            row = c.execute("SELECT * FROM profile WHERE id = 1").fetchone()
            return dict(row) if row else None

    def set_password_hash(self, password_hash: str) -> None:
        with self.connect() as c:
            c.execute("UPDATE profile SET password_hash = ? WHERE id = 1", (password_hash,))

    def set_remember_digest(self, digest: Optional[str]) -> None:
        with self.connect() as c:
            c.execute("UPDATE profile SET remember_digest = ? WHERE id = 1", (digest,))

    # ----------------------------------------------------------------- settings
    def get_setting(self, key: str) -> Optional[str]:
        with self.connect() as c:
            row = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else None

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as c:
            c.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    # -------------------------------------------------------------- assignments
    @staticmethod
    def _assignment(row: sqlite3.Row) -> Assignment:
        try:
            attachments = json.loads(row["attachments"] or "[]")
        except ValueError:
            attachments = []
        return Assignment(
            platform=row["platform"], external_id=row["external_id"], title=row["title"],
            subject=row["subject"], due_at=from_iso(row["due_at"]), status=row["status"],
            description=row["description"], url=row["url"],
            attachments=attachments if isinstance(attachments, list) else [],
            notified_due=row["notified_due"],
        )

    def replace_assignments(self, platform: str, items: list[Assignment]) -> None:
        """Replace everything cached for one platform with a fresh scrape.

        Keeps the `notified_due` marker for assignments whose due date did not change, so the
        same reminder is not shown on every sync.
        """
        now = to_iso(utcnow())
        with self.connect() as c:
            old = {
                r["id"]: (r["due_at"], r["notified_due"])
                for r in c.execute("SELECT id, due_at, notified_due FROM assignments WHERE platform = ?",
                                   (platform,))
            }
            c.execute("DELETE FROM assignments WHERE platform = ?", (platform,))
            for a in items:
                due = to_iso(a.due_at)
                notified = a.notified_due
                prev = old.get(a.id)
                if notified is None and prev and prev[0] == due:
                    notified = prev[1]
                c.execute(
                    "INSERT OR REPLACE INTO assignments (id, platform, external_id, title, subject, due_at, "
                    "status, description, url, attachments, notified_due, seen_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (a.id, a.platform, a.external_id, a.title, a.subject, due, a.status,
                     a.description, a.url, a.attachments_json(), notified, now),
                )

    def list_assignments(self, platform: Optional[str] = None) -> list[Assignment]:
        sql = "SELECT * FROM assignments"
        args: tuple = ()
        if platform:
            sql += " WHERE platform = ?"
            args = (platform,)
        sql += " ORDER BY due_at IS NULL, due_at, title"
        with self.connect() as c:
            return [self._assignment(r) for r in c.execute(sql, args)]

    def get_assignment(self, assignment_id: str) -> Optional[Assignment]:
        with self.connect() as c:
            row = c.execute("SELECT * FROM assignments WHERE id = ?", (assignment_id,)).fetchone()
            return self._assignment(row) if row else None

    def mark_notified(self, assignment_id: str, due_at: Optional[datetime]) -> None:
        with self.connect() as c:
            c.execute("UPDATE assignments SET notified_due = ? WHERE id = ?",
                      (to_iso(due_at), assignment_id))

    # ----------------------------------------------------------- iMath problems
    def replace_problems(self, assignment_id: str, problems: list[ImathProblem]) -> None:
        with self.connect() as c:
            c.execute("DELETE FROM imath_problems WHERE assignment_id = ?", (assignment_id,))
            for p in problems:
                c.execute(
                    "INSERT OR REPLACE INTO imath_problems (id, assignment_id, position, ext_id, text, images) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (p.id, p.assignment_id, p.position, p.ext_id, p.text,
                     json.dumps(p.images, ensure_ascii=False)),
                )

    def delete_orphan_problems(self) -> None:
        with self.connect() as c:
            c.execute("DELETE FROM imath_problems WHERE assignment_id NOT IN (SELECT id FROM assignments)")

    def list_problems(self, assignment_id: Optional[str] = None) -> list[ImathProblem]:
        sql = "SELECT * FROM imath_problems"
        args: tuple = ()
        if assignment_id:
            sql += " WHERE assignment_id = ?"
            args = (assignment_id,)
        sql += " ORDER BY assignment_id, position"
        out: list[ImathProblem] = []
        with self.connect() as c:
            for r in c.execute(sql, args):
                try:
                    images = json.loads(r["images"] or "[]")
                except ValueError:
                    images = []
                out.append(ImathProblem(assignment_id=r["assignment_id"], position=r["position"],
                                        text=r["text"], ext_id=r["ext_id"],
                                        images=images if isinstance(images, list) else []))
        return out

    # ------------------------------------------------------------ solved cache
    def get_solution(self, problem_key: str) -> Optional[str]:
        with self.connect() as c:
            row = c.execute("SELECT solution_json FROM solved WHERE problem_key = ?",
                            (problem_key,)).fetchone()
            return row["solution_json"] if row else None

    def put_solution(self, problem_key: str, solution_json: str) -> None:
        with self.connect() as c:
            c.execute(
                "INSERT INTO solved (problem_key, solution_json, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT(problem_key) DO UPDATE SET solution_json = excluded.solution_json, "
                "created_at = excluded.created_at",
                (problem_key, solution_json, to_iso(utcnow())),
            )

    # --------------------------------------------------------------- sync state
    def set_sync_state(self, platform: str, ok: bool, message: str) -> None:
        now = to_iso(utcnow())
        with self.connect() as c:
            c.execute(
                "INSERT INTO sync_state (platform, last_attempt_at, last_success_at, ok, message) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(platform) DO UPDATE SET "
                "last_attempt_at = excluded.last_attempt_at, ok = excluded.ok, message = excluded.message, "
                "last_success_at = CASE WHEN excluded.ok = 1 THEN excluded.last_success_at "
                "ELSE sync_state.last_success_at END",
                (platform, now, now if ok else None, 1 if ok else 0, message),
            )

    def get_sync_state(self, platform: str) -> Optional[dict]:
        with self.connect() as c:
            row = c.execute("SELECT * FROM sync_state WHERE platform = ?", (platform,)).fetchone()
            return dict(row) if row else None

    # ------------------------------------------------------------------- wipes
    def clear_cache(self) -> None:
        """Remove cached site data (assignments, problems, solutions, sync state). Keeps profile + settings."""
        with self.connect() as c:
            for table in ("assignments", "imath_problems", "solved", "sync_state"):
                c.execute(f"DELETE FROM {table}")
