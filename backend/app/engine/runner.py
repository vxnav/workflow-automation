"""
engine/runner.py - walks ONE execution through its steps.

The idea in plain words:

    repeat:
        look at the bookmark (current_step_index)
        do that step
        save "step done" + move the bookmark  <- ONE database save
        if the step says wait / stop, or something failed: leave
    when the bookmark passes the last step: mark the execution completed

Because the bookmark lives in the database, if the server dies at any point,
running this function again simply continues from the saved bookmark.
"""

from sqlalchemy.orm import Session

from app.database import utc_now
from app.engine.steps import run_step
from app.models.execution import FINISHED_STATUSES, Execution, StepRun


def _finish(execution: Execution, status: str) -> None:
    execution.status = status
    execution.finished_at = utc_now()


def run_execution(db: Session, execution_id: int) -> Execution:
    execution = db.get(Execution, execution_id)
    if execution is None:
        raise ValueError(f"Execution {execution_id} does not exist")

    # Already done? Do nothing. This makes calling us twice harmless.
    if execution.status in FINISHED_STATUSES:
        return execution

    execution.status = "running"
    execution.resume_at = None
    db.commit()

    while True:
        index = execution.current_step_index

        # --- No steps left: we are finished. ---
        if index >= len(execution.steps):
            _finish(execution, "completed")
            db.commit()
            return execution

        step = execution.steps[index]

        # --- Open (or re-open) this step's diary entry and save it. ---
        # Saving it BEFORE running means a crash leaves proof that the step
        # was started. If we are retrying, the same entry is reused.
        step_run = next((s for s in execution.step_runs if s.step_index == index), None)
        if step_run is None:
            # attempt=0 is set explicitly: a column "default" is only applied when
            # the row is saved, so until then the value would be None.
            step_run = StepRun(
                execution_id=execution.id, step_index=index, step_type=step["type"], attempt=0
            )
            db.add(step_run)
        step_run.status = "running"
        step_run.attempt += 1
        db.commit()

        # --- Run the step. ---
        try:
            result = run_step(db, execution, index, step)
        except Exception as error:
            # Throw away any half-finished changes, then record the failure.
            db.rollback()
            step_run.status = "failed"
            step_run.error = str(error)
            step_run.finished_at = utc_now()
            execution.error = f"Step {index} ({step['type']}) failed: {error}"
            _finish(execution, "failed")
            db.commit()
            return execution

        # --- Record success AND move the bookmark in ONE save. ---
        # All-or-nothing: either both happen or neither does. So the bookmark
        # can never say "step done" without the diary agreeing.
        step_run.status = "completed"
        step_run.output = result.output
        step_run.finished_at = utc_now()
        if result.context is not None:
            execution.context = result.context
        execution.current_step_index = index + 1

        if result.stop:
            _finish(execution, "stopped")
            db.commit()
            return execution

        if result.wait_until is not None:
            # Pause. The wake-up time is saved in the DB; a worker (next
            # build step) will pick this execution up again when it passes.
            execution.status = "waiting"
            execution.resume_at = result.wait_until
            db.commit()
            return execution

        db.commit()
        # ...and loop around to the next step.
