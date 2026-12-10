import sqlite3

import pytest

from app.db.database import MIGRATIONS, Database
from app.db.repositories import ConsultationRepository, ConversationRepository, LeadRepository

NOW = "2026-12-08T10:00:00+05:30"


def fresh(tmp_path) -> Database:
    db = Database(tmp_path / "sub" / "t.db")     # also proves the parent folder is created
    db.migrate()
    return db


def lead_kwargs(**over):
    base = dict(name="Asha", email="a@x.com", phone=None, service_id=None,
                requirement="Need a school app", consent_statement="agreed", now=NOW)
    base.update(over)
    return base


def test_migrate_creates_tables_and_is_idempotent(tmp_path):
    db = fresh(tmp_path)
    assert db.migrate() == len(MIGRATIONS)          # second run changes nothing
    with db.connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    assert {"conversations", "leads", "consultation_requests"} <= tables


def test_conversation_roundtrip_upsert_and_unicode(tmp_path):
    repo = ConversationRepository(fresh(tmp_path))
    assert repo.get_messages("c1") is None
    repo.save("c1", [{"role": "user", "content": "नमस्ते"}], NOW)
    repo.save("c1", [{"role": "user", "content": "नमस्ते"}, {"role": "assistant", "content": "Hi"}], NOW)
    assert repo.get_messages("c1")[0]["content"] == "नमस्ते"
    assert len(repo.get_messages("c1")) == 2


def test_delete_older_than_removes_only_old_conversations(tmp_path):
    repo = ConversationRepository(fresh(tmp_path))
    repo.save("old", [], "2026-01-01T00:00:00+00:00")
    repo.save("new", [], "2026-12-01T00:00:00+00:00")
    assert repo.delete_older_than("2026-06-01T00:00:00+00:00") == 1
    assert repo.get_messages("old") is None and repo.get_messages("new") == []


def test_lead_upsert_updates_instead_of_duplicating(tmp_path):
    leads = LeadRepository(fresh(tmp_path))
    first_id, created = leads.upsert_for_conversation("c1", **lead_kwargs())
    second_id, created2 = leads.upsert_for_conversation("c1", **lead_kwargs(name="Asha K", email="b@x.com"))
    assert created and not created2 and first_id == second_id
    rec = leads.get_by_conversation("c1")
    assert (rec.name, rec.email) == ("Asha K", "b@x.com")
    assert len(leads.list_with_consultations(10)) == 1


def test_database_itself_rejects_missing_consent_and_missing_contact(tmp_path):
    db = fresh(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        with db.connect() as conn:                 # consent_given = 0
            conn.execute("INSERT INTO leads (conversation_id,name,email,requirement,consent_given,"
                         "consent_statement,created_at,updated_at) VALUES ('x','n','e@x.com','req',0,'s','t','t')")
    with pytest.raises(sqlite3.IntegrityError):
        with db.connect() as conn:                 # neither email nor phone
            conn.execute("INSERT INTO leads (conversation_id,name,requirement,consent_given,"
                         "consent_statement,created_at,updated_at) VALUES ('y','n','req',1,'s','t','t')")


def test_consultations_cascade_with_lead_but_leads_survive_transcript_purge(tmp_path):
    db = fresh(tmp_path)
    convs, leads, cons = ConversationRepository(db), LeadRepository(db), ConsultationRepository(db)
    convs.save("c1", [], "2026-01-01T00:00:00+00:00")
    lead_id, _ = leads.upsert_for_conversation("c1", **lead_kwargs())
    cons.add(lead_id, "2026-12-20", "morning", None, NOW)
    convs.delete_older_than("2026-06-01T00:00:00+00:00")           # transcript purged...
    assert leads.get_by_conversation("c1") is not None             # ...lead remains
    with db.connect() as conn:
        conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
    assert cons.count_for_lead(lead_id) == 0                       # cascade removed the request


def test_consultation_rejects_bad_time_window_at_db_level(tmp_path):
    db = fresh(tmp_path)
    lead_id, _ = LeadRepository(db).upsert_for_conversation("c1", **lead_kwargs())
    with pytest.raises(sqlite3.IntegrityError):
        ConsultationRepository(db).add(lead_id, "2026-12-20", "midnight", None, NOW)