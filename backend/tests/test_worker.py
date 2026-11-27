"""
Tests for the worker: claiming, waiting, restart recovery and concurrency.

The most important tests in the project live here, because they prove the
three hard requirements: concurrency, resuming after a restart, no duplicates.
"""

import asyncio
from datetime import timedelta

from sqlalchemy import select

from app.adapters import mock_channel
from app.database import utc_now
from app.engine.worker import (
    claim_and_process_one,
    claim_next_execution,
    recover_after_restart,
    run_worker,
)
from app.models.execution import Execution, StepRun
from app.models.workflow import Workflow
from app.services.execution_service import create_execution


def make_execution(db, steps, payload=None):
    workflow = Workflow(name="test", steps=steps)
    db.add(workflow)
    db.commit()
    return create_execution(db, workflow, payload or {})


MESSAGE = {"type": "message", "params": {"recipient": "{{ who }}", "body": "hello"}}
WAIT = {"type": "wait", "params": {"duration_seconds": 3600}}
TASK = {"type": "task", "params": {"action": "log"}}


# ------------------------------------------------------------ claiming ----

def test_claim_locks_the_execution_so_nobody_else_can_take_it(db):
    ex = make_execution(db, [MESSAGE])

    assert claim_next_execution(db, "worker-A") == ex.id
    # A second worker looks right after: the execution is locked, nothing for it.
    assert claim_next_execution(db, "worker-B") is None
    db.refresh(ex)
    assert ex.locked_by == "worker-A"


def test_waiting_execution_is_not_ready_until_resume_time(db):
    ex = make_execution(db, [WAIT, MESSAGE])
    claim_and_process_one(_factory(db), "w")                 # runs until the wait
    db.refresh(ex)
    assert ex.status == "waiting"

    # Wake-up time is an hour away -> not ready.
    assert claim_next_execution(db, "w") is None

    # Pretend the hour has passed -> now it is ready.
    ex.resume_at = utc_now() - timedelta(seconds=1)
    db.commit()
    assert claim_next_execution(db, "w") == ex.id


def _factory(db):
    """Make a session factory that talks to the same database as `db`."""
    from sqlalchemy.orm import sessionmaker
    return sessionmaker(bind=db.get_bind(), autoflush=False)


def test_expired_lease_lets_another_worker_take_over(db):
    ex = make_execution(db, [MESSAGE])
    claim_next_execution(db, "worker-that-will-die")

    # Not expired yet -> protected.
    assert claim_next_execution(db, "rescuer") is None

    # Time passes, the lease runs out -> the rescuer can take it.
    ex.lock_expires_at = utc_now() - timedelta(seconds=1)
    db.commit()
    assert claim_next_execution(db, "rescuer") == ex.id


# ------------------------------------------------------------ recovery ----

def test_restart_recovery_continues_from_the_bookmark_without_repeating_steps(db):
    """
    Simulate: the server was killed right after step 0 finished.
    The row is left as "running", locked by a worker that no longer exists.
    """
    ex = make_execution(db, [TASK, MESSAGE], {"who": "x@y.com"})
    db.add(StepRun(execution_id=ex.id, step_index=0, step_type="task",
                   status="completed", attempt=1))
    ex.status, ex.current_step_index = "running", 1
    ex.locked_by, ex.lock_expires_at = "dead-worker", utc_now() + timedelta(seconds=25)
    db.commit()

    assert recover_after_restart(db) == 1       # <- what happens at server start
    claim_and_process_one(_factory(db), "new-worker")

    db.refresh(ex)
    assert ex.status == "completed"
    assert len(mock_channel.SENT) == 1                       # message sent once
    step0 = db.scalar(select(StepRun).where(StepRun.execution_id == ex.id,
                                            StepRun.step_index == 0))
    assert step0.attempt == 1                                # step 0 NOT redone


def test_wait_that_expired_during_downtime_runs_immediately_on_restart(db):
    ex = make_execution(db, [WAIT, MESSAGE], {"who": "x@y.com"})
    claim_and_process_one(_factory(db), "w")                 # now waiting
    db.refresh(ex)
    ex.resume_at = utc_now() - timedelta(minutes=10)         # server was down past it
    db.commit()

    recover_after_restart(db)                                # nothing to recover
    claim_and_process_one(_factory(db), "w")

    db.refresh(ex)
    assert ex.status == "completed"
    assert len(mock_channel.SENT) == 1


def test_wait_keeps_its_original_wake_up_time_across_restart(db):
    ex = make_execution(db, [WAIT, MESSAGE])
    claim_and_process_one(_factory(db), "w")
    db.refresh(ex)
    original = ex.resume_at

    recover_after_restart(db)                                # simulated restart
    db.refresh(ex)
    assert ex.status == "waiting"
    assert ex.resume_at == original                          # not reset, not restarted


# ---------------------------------------------------------- concurrency ----

def _run_workers_until_done(session_factory, execution_ids, worker_count=1, timeout=15):
    """Start real worker loops and wait until every execution has completed."""

    async def scenario():
        stop = asyncio.Event()
        workers = [
            asyncio.create_task(
                run_worker(session_factory, stop, worker_id=f"w{i}", poll_interval=0.05)
            )
            for i in range(worker_count)
        ]
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            db = session_factory()
            try:
                statuses = [db.get(Execution, i).status for i in execution_ids]
            finally:
                db.close()
            if all(s == "completed" for s in statuses):
                break
            await asyncio.sleep(0.05)
        stop.set()
        await asyncio.gather(*workers)

    asyncio.run(scenario())


def test_many_executions_run_concurrently_and_each_message_is_sent_once(db, session_factory):
    ids = [
        make_execution(db, [TASK, MESSAGE], {"who": f"user{n}@x.com"}).id for n in range(25)
    ]

    _run_workers_until_done(session_factory, ids)

    recipients = sorted(m["recipient"] for m in mock_channel.SENT)
    assert recipients == sorted(f"user{n}@x.com" for n in range(25))   # 25, no dupes, none missing


def test_two_workers_never_process_the_same_execution(db, session_factory):
    ids = [
        make_execution(db, [TASK, MESSAGE], {"who": f"user{n}@x.com"}).id for n in range(25)
    ]

    _run_workers_until_done(session_factory, ids, worker_count=2)

    assert len(mock_channel.SENT) == 25                      # still exactly 25
    db.expire_all()
    attempts = db.scalars(select(StepRun.attempt)).all()
    assert attempts and all(a == 1 for a in attempts)        # no step ran twice
