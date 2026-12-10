"""SQLite access: one short-lived connection per operation, plus versioned migrations."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

# Append new migrations to the end. Never edit one that has already shipped.
MIGRATIONS: list[str] = [
    """
    CREATE TABLE conversations (
        id          TEXT PRIMARY KEY,
        messages    TEXT NOT NULL,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );
    CREATE INDEX idx_conversations_updated ON conversations(updated_at);

    -- conversation_id is deliberately NOT a foreign key: transcripts can be purged on a
    -- retention schedule without deleting the leads that came from them.
    CREATE TABLE leads (
        id                 INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id    TEXT NOT NULL UNIQUE,
        name               TEXT NOT NULL,
        email              TEXT,
        phone              TEXT,
        service_id         TEXT,
        requirement        TEXT NOT NULL,
        consent_given      INTEGER NOT NULL CHECK (consent_given = 1),
        consent_statement  TEXT NOT NULL,
        created_at         TEXT NOT NULL,
        updated_at         TEXT NOT NULL,
        CHECK (email IS NOT NULL OR phone IS NOT NULL)
    );

    CREATE TABLE consultation_requests (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id         INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
        preferred_date  TEXT NOT NULL,
        time_window     TEXT NOT NULL CHECK (time_window IN ('morning', 'afternoon', 'evening')),
        note            TEXT,
        status          TEXT NOT NULL DEFAULT 'requested',
        created_at      TEXT NOT NULL
    );
    CREATE INDEX idx_consultations_lead ON consultation_requests(lead_id);
    """,
]


class Database:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def ping(self) -> None:
        """Raises if the database is unreachable or its schema is not current (used by /ready)."""
        with self.connect() as conn:
            conn.execute("SELECT 1").fetchone()
            version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != len(MIGRATIONS):
            raise RuntimeError(f"Database schema is at version {version}, expected {len(MIGRATIONS)}")

    def migrate(self) -> int:
        """Apply pending migrations atomically. Returns the schema version."""
        with self.connect() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {number};\nCOMMIT;")
            return len(MIGRATIONS)