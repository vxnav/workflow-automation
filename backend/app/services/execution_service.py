"""
services/execution_service.py - "what happens when a workflow is triggered".

Creating an execution is separate from running it:
  * creating = write a row into the database (fast, safe)
  * running  = done by the engine (runner.py)
"""

from sqlalchemy.orm import Session

from app.database import utc_now
from app.engine.conditions import evaluate_condition
from app.models.execution import Execution
from app.models.workflow import Workflow


def create_execution(db: Session, workflow: Workflow, payload: dict) -> Execution:
    # The optional "gate" on the workflow. No gate = always passes.
    passes = workflow.entry_condition is None or evaluate_condition(
        workflow.entry_condition, payload
    )

    execution = Execution(
        workflow_id=workflow.id,
        status="pending" if passes else "skipped",
        context=payload,
        steps=workflow.steps,  # the snapshot (a copy of the steps right now)
        finished_at=None if passes else utc_now(),
    )
    db.add(execution)
    db.commit()
    db.refresh(execution)
    return execution
