"""Deletes old chat transcripts on a schedule. Leads are NOT touched: how long to keep them is a business and
legal decision, and they are stored without a link to the transcript for exactly this reason."""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from app.db.repositories import ConversationRepository

logger = logging.getLogger(__name__)


def purge_expired_conversations(repo: ConversationRepository, now: datetime, retention_days: int) -> int:
    """Delete conversations not updated for `retention_days`. 0 or less disables purging."""
    if retention_days <= 0:
        return 0
    # Timestamps are stored in the company timezone, and `now` uses that same zone, so comparing the ISO strings
    # orders them correctly. (Across a DST change this could be off by an hour or two: irrelevant for a 30-day window.)
    return repo.delete_older_than((now - timedelta(days=retention_days)).isoformat())


async def retention_loop(purge: Callable[[], int], interval_s: float,
                         sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
    """Runs `purge` now and then every `interval_s`. A failure is logged and retried next time, never fatal."""
    while True:
        try:
            removed = await asyncio.to_thread(purge)
            if removed:
                logger.info("Retention: deleted %d expired conversation(s)", removed)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Retention job failed; will retry at the next interval")
        await sleep(interval_s)