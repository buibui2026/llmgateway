"""Keep active attempts fresh and close abandoned attempts in the background."""

import asyncio
import logging
from contextlib import suppress

from fastapi.concurrency import run_in_threadpool
logger = logging.getLogger(__name__)


async def heartbeat_loop(store, attempt_id: str, interval: float = 30):
    while True:
        await asyncio.sleep(interval)
        try:
            if not await run_in_threadpool(store.heartbeat_attempt, attempt_id):
                return
        except Exception:
            logger.exception("Attempt heartbeat failed: attempt_id=%s", attempt_id)


def start_heartbeat(store, attempt_id: str):
    return asyncio.create_task(heartbeat_loop(store, attempt_id))


async def stop_heartbeat(task):
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def recovery_loop(store, interval: float = 30, stale_after: int = 300):
    while True:
        try:
            recovered = await run_in_threadpool(store.recover_abandoned_attempts, stale_after)
            if recovered:
                logger.warning("Recovered %d abandoned gateway attempts", len(recovered))
        except Exception:
            logger.exception("Attempt recovery scan failed")
        await asyncio.sleep(interval)
