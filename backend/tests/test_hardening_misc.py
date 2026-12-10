import asyncio
import logging
import sqlite3
from datetime import datetime

import pytest

from app.core.log_config import RequestIdFilter, configure_logging
from app.db.database import Database
from app.db.repositories import ConversationRepository
from app.security.context import request_id_var
from app.services.retention import purge_expired_conversations, retention_loop
from tests.helpers import IST


# ---------------- retention ----------------
def repo_with_conversations(tmp_path):
    db = Database(tmp_path / "t.db"); db.migrate()
    repo = ConversationRepository(db)
    repo.save("ancient", [], "2026-01-01T10:00:00+05:30")
    repo.save("old", [], "2026-11-01T10:00:00+05:30")
    repo.save("recent", [], "2026-12-05T10:00:00+05:30")
    return db, repo


def test_only_conversations_older_than_the_window_are_deleted(tmp_path):
    _, repo = repo_with_conversations(tmp_path)
    removed = purge_expired_conversations(repo, datetime(2026, 12, 8, 10, 0, tzinfo=IST), 30)
    assert removed == 2
    assert repo.get_messages("recent") == [] and repo.get_messages("old") is None and repo.get_messages("ancient") is None


def test_the_boundary_is_exact(tmp_path):
    db = Database(tmp_path / "b.db"); db.migrate()
    repo = ConversationRepository(db)
    repo.save("just_inside", [], "2026-11-08T10:00:01+05:30")     # 29d 23h 59m 59s old
    repo.save("just_outside", [], "2026-11-08T09:59:59+05:30")    # 30d 0h 0m 1s old
    purge_expired_conversations(repo, datetime(2026, 12, 8, 10, 0, tzinfo=IST), 30)
    assert repo.get_messages("just_inside") == [] and repo.get_messages("just_outside") is None


@pytest.mark.parametrize("days", [0, -5])
def test_zero_or_negative_retention_disables_purging(tmp_path, days):
    _, repo = repo_with_conversations(tmp_path)
    assert purge_expired_conversations(repo, datetime(2030, 1, 1, tzinfo=IST), days) == 0
    assert repo.get_messages("ancient") == []


def test_purging_never_touches_leads(tmp_path):
    from app.db.repositories import LeadRepository
    db, repo = repo_with_conversations(tmp_path)
    LeadRepository(db).upsert_for_conversation("ancient", name="Asha", email="a@x.com", phone=None, service_id=None,
                                               requirement="school app", consent_statement="agreed", now="2026-01-01T10:00:00+05:30")
    purge_expired_conversations(repo, datetime(2026, 12, 8, tzinfo=IST), 30)
    assert LeadRepository(db).get_by_conversation("ancient") is not None


class StopLoop(BaseException):
    pass


@pytest.mark.asyncio
async def test_loop_runs_immediately_then_on_every_interval():
    runs, sleeps = [], []

    async def fake_sleep(s):
        sleeps.append(s)
        if len(sleeps) == 3:
            raise StopLoop()

    with pytest.raises(StopLoop):
        await retention_loop(lambda: runs.append(1) or 0, 3600, fake_sleep)
    assert len(runs) == 3 and sleeps == [3600, 3600, 3600]


@pytest.mark.asyncio
async def test_a_failing_purge_is_logged_and_retried_not_fatal():
    attempts, sleeps = [], []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise sqlite3.OperationalError("database is locked")
        return 5

    async def fake_sleep(s):
        sleeps.append(s)
        if len(sleeps) == 2:
            raise StopLoop()

    with pytest.raises(StopLoop):
        await retention_loop(flaky, 60, fake_sleep)
    assert len(attempts) == 2                                    # it survived the first failure and tried again


@pytest.mark.asyncio
async def test_cancelling_the_loop_stops_it_cleanly():
    task = asyncio.create_task(retention_loop(lambda: 0, 3600))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


# ---------------- readiness ----------------
def test_ping_succeeds_on_a_healthy_migrated_database(tmp_path):
    db = Database(tmp_path / "ok.db"); db.migrate()
    db.ping()


def test_ping_fails_when_the_schema_was_never_migrated(tmp_path):
    with pytest.raises(RuntimeError) as exc:
        Database(tmp_path / "unmigrated.db").ping()
    assert "schema" in str(exc.value)


def test_ping_fails_when_the_database_is_not_a_database(tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"this is not sqlite" * 100)
    with pytest.raises(sqlite3.DatabaseError):
        Database(bad).ping()


# ---------------- logging ----------------
def test_log_records_carry_the_request_id():
    rec = logging.LogRecord("x", logging.INFO, "f", 1, "m", None, None)
    RequestIdFilter().filter(rec)
    assert rec.request_id == "-"
    token = request_id_var.set("req-abc12345")
    try:
        rec2 = logging.LogRecord("x", logging.INFO, "f", 1, "m", None, None)
        RequestIdFilter().filter(rec2)
        assert rec2.request_id == "req-abc12345"
    finally:
        request_id_var.reset(token)


def test_configure_logging_is_idempotent_and_formats_with_the_id():
    configure_logging("INFO"); configure_logging("INFO")
    root = logging.getLogger()
    assert len(root.handlers) == 1
    rec = logging.LogRecord("n", logging.INFO, "f", 1, "hello", None, None)
    root.handlers[0].filter(rec)
    assert "[-]" in root.handlers[0].format(rec)