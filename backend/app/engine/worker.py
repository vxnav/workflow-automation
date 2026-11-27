"""
engine/worker.py - the background worker.

Its whole job, in one sentence:
    "Every second, look in the database for executions that are READY,
     take one, run it, repeat."

READY means one of:
    * status "pending"                         - new, never started
    * status "waiting" and resume_at has passed - the wait is over
    * status "running" but its lease expired   - the worker that had it died

The API and the worker never talk to each other directly. The API writes a
"pending" row; the worker finds it. The database is the meeting point, which
is why nothing is lost when the server restarts.
"""

import asyncio
import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.database import utc_now
from app.engine.runner import run_execution
from app.models.execution import Execution

logger = logging.getLogger(__name__)


# ------------------------------------------------------------ claiming ----

def _is_ready(now: datetime):
    """The SQL condition for 'this execution may be picked up right now'."""
    not_locked = or_(Execution.locked_by.is_(None), Execution.lock_expires_at < now)
    needs_work = or_(
        Execution.status == "pending",
        and_(Execution.status == "waiting", Execution.resume_at <= now),
        Execution.status == "running",  # only reachable if the lease expired (see not_locked)
    )
    return and_(not_locked, needs_work)


def claim_next_execution(db: Session, worker_id: str) -> int | None:
    """
    Find a ready execution and claim it. Returns its id, or None if nothing is ready.

    THE IMPORTANT PART: claiming is ONE atomic UPDATE that repeats the
    "is it ready?" check. If two workers both see the same execution, both
    send an UPDATE, but the database runs them one after the other. The first
    one locks it; for the second, the check no longer passes, so it changes
    0 rows and knows it lost. No two workers can ever own the same execution.
    """
    now = utc_now()
    candidate_ids = db.scalars(
        select(Execution.id).where(_is_ready(now)).order_by(Execution.id).limit(5)
    ).all()

    for execution_id in candidate_ids:
        result = db.execute(
            update(Execution)
            .where(Execution.id == execution_id, _is_ready(now))
            .values(
                locked_by=worker_id,
                lock_expires_at=now + timedelta(seconds=config.LEASE_SECONDS),
            )
        )
        db.commit()
        if result.rowcount == 1:   # we changed 1 row = we won the claim
            return execution_id
    return None


def release_lock(db: Session, execution_id: int, worker_id: str) -> None:
    """Give the execution back (only if we are still the owner)."""
    db.execute(
        update(Execution)
        .where(Execution.id == execution_id, Execution.locked_by == worker_id)
        .values(locked_by=None, lock_expires_at=None)
    )
    db.commit()


# ------------------------------------------------------------- running ----

def process_execution(session_factory: sessionmaker, worker_id: str, execution_id: int) -> None:
    """Run one claimed execution (with its own database session)."""
    db = session_factory()
    try:
        run_execution(db, execution_id)
        release_lock(db, execution_id, worker_id)
    except Exception:
        # Something unexpected (e.g. the database itself failed). We do NOT
        # release the lock: it expires after LEASE_SECONDS and the execution
        # is retried later. That acts as a natural "back off and try again".
        db.rollback()
        logger.exception("Worker %s crashed on execution %s", worker_id, execution_id)
    finally:
        db.close()


def claim_and_process_one(session_factory: sessionmaker, worker_id: str) -> bool:
    """Claim + run one execution. Returns False if there was nothing to do."""
    execution_id = _claim_only(session_factory, worker_id)
    if execution_id is None:
        return False
    process_execution(session_factory, worker_id, execution_id)
    return True


# ------------------------------------------------------------ recovery ----

def recover_after_restart(db: Session) -> int:
    """
    Run once when the server starts.

    If the server was killed mid-run, some executions are stuck as "running"
    with a lock that belongs to a worker that no longer exists. We hand them
    back as "pending". Their bookmark (current_step_index) is untouched, so
    they continue from where they stopped.

    Executions that are "waiting" need NO special treatment: their wake-up
    time is in the database, so the worker handles them like normal. If the
    wake-up time passed while the server was down, they simply run immediately.

    Assumption: ONE server process. (With several servers you could not tell
    "dead" from "busy" this way and would rely only on lease expiry.)
    """
    result = db.execute(
        update(Execution)
        .where(Execution.status == "running")
        .values(status="pending", locked_by=None, lock_expires_at=None)
    )
    db.commit()
    return result.rowcount


# --------------------------------------------------------- the main loop ----

async def run_worker(
    session_factory: sessionmaker,
    stop_event: asyncio.Event,
    worker_id: str | None = None,
    poll_interval: float = config.POLL_INTERVAL_SECONDS,
    max_concurrent: int = config.MAX_CONCURRENT_EXECUTIONS,
) -> None:
    """
    The loop that runs for as long as the server is up.

    The database code is "blocking" (it waits for the disk), so each execution
    is run in a separate thread with asyncio.to_thread. That is what lets many
    executions progress at the same time without freezing the web server.
    """
    worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
    slots = asyncio.Semaphore(max_concurrent)  # at most N executions at once
    running_tasks: set[asyncio.Task] = set()
    logger.info("Worker %s started", worker_id)

    while not stop_event.is_set():
        await slots.acquire()  # wait for a free slot

        # Ask the DB for work (in a thread, because it is blocking).
        execution_id = await asyncio.to_thread(_claim_only, session_factory, worker_id)

        if execution_id is None:
            slots.release()
            # Nothing to do: sleep, but wake instantly if we are told to stop.
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=poll_interval)
            except asyncio.TimeoutError:
                pass
            continue

        # Got one: start it in the background and immediately look for more.
        task = asyncio.create_task(
            asyncio.to_thread(process_execution, session_factory, worker_id, execution_id)
        )
        running_tasks.add(task)
        task.add_done_callback(lambda t: (running_tasks.discard(t), slots.release()))

    # Shutting down: let executions that are mid-step finish cleanly.
    await asyncio.gather(*running_tasks, return_exceptions=True)
    logger.info("Worker %s stopped", worker_id)


def _claim_only(session_factory: sessionmaker, worker_id: str) -> int | None:
    db = session_factory()
    try:
        return claim_next_execution(db, worker_id)
    finally:
        db.close()
