"""Plain SQL, one class per table. No business rules here: validation lives in the services."""
import json
from dataclasses import dataclass
from typing import Any

from app.db.database import Database


@dataclass(frozen=True)
class LeadRecord:
    id: int
    conversation_id: str
    name: str
    email: str | None
    phone: str | None
    service_id: str | None
    requirement: str


class ConversationRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def get_messages(self, conversation_id: str) -> list[dict[str, Any]] | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT messages FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        return json.loads(row["messages"]) if row else None

    def save(self, conversation_id: str, messages: list[dict[str, Any]], now: str) -> None:
        with self._db.connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, messages, created_at, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET messages = excluded.messages, updated_at = excluded.updated_at",
                (conversation_id, json.dumps(messages, ensure_ascii=False), now, now),
            )

    def delete_older_than(self, cutoff_iso: str) -> int:
        with self._db.connect() as conn:
            return conn.execute("DELETE FROM conversations WHERE updated_at < ?", (cutoff_iso,)).rowcount


class LeadRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def upsert_for_conversation(self, conversation_id: str, *, name: str, email: str | None, phone: str | None,
                                service_id: str | None, requirement: str, consent_statement: str,
                                now: str) -> tuple[int, bool]:
        """One lead per conversation: a second call corrects the details. Returns (lead_id, created)."""
        with self._db.connect() as conn:
            row = conn.execute("SELECT id FROM leads WHERE conversation_id = ?", (conversation_id,)).fetchone()
            if row:
                conn.execute(
                    "UPDATE leads SET name=?, email=?, phone=?, service_id=?, requirement=?, "
                    "consent_statement=?, updated_at=? WHERE id=?",
                    (name, email, phone, service_id, requirement, consent_statement, now, row["id"]),
                )
                return row["id"], False
            cur = conn.execute(
                "INSERT INTO leads (conversation_id, name, email, phone, service_id, requirement, "
                "consent_given, consent_statement, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
                (conversation_id, name, email, phone, service_id, requirement, consent_statement, now, now),
            )
            return cur.lastrowid, True

    def get_by_conversation(self, conversation_id: str) -> LeadRecord | None:
        with self._db.connect() as conn:
            r = conn.execute(
                "SELECT id, conversation_id, name, email, phone, service_id, requirement FROM leads "
                "WHERE conversation_id = ?", (conversation_id,)).fetchone()
        return LeadRecord(**dict(r)) if r else None

    def list_with_consultations(self, limit: int) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            leads = [dict(r) for r in conn.execute(
                "SELECT id, name, email, phone, service_id, requirement, consent_given, created_at, updated_at "
                "FROM leads ORDER BY id DESC LIMIT ?", (limit,))]
            for lead in leads:
                lead["consultation_requests"] = [dict(r) for r in conn.execute(
                    "SELECT id, preferred_date, time_window, note, status, created_at "
                    "FROM consultation_requests WHERE lead_id = ? ORDER BY id", (lead["id"],))]
        return leads


class ConsultationRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def count_for_lead(self, lead_id: int) -> int:
        with self._db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM consultation_requests WHERE lead_id = ?", (lead_id,)).fetchone()[0]

    def add(self, lead_id: int, preferred_date: str, time_window: str, note: str | None, now: str) -> int:
        with self._db.connect() as conn:
            return conn.execute(
                "INSERT INTO consultation_requests (lead_id, preferred_date, time_window, note, created_at) "
                "VALUES (?, ?, ?, ?, ?)", (lead_id, preferred_date, time_window, note, now)).lastrowid