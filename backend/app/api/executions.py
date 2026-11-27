"""
api/executions.py - trigger a workflow and look at its runs.

    POST /workflows/{id}/trigger  -> start a new execution
    GET  /executions              -> list executions
    GET  /executions/{id}         -> one execution with its step-by-step diary
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.execution import Execution
from app.models.workflow import Workflow
from app.schemas.execution import ExecutionOut, TriggerRequest
from app.services.execution_service import create_execution

router = APIRouter(tags=["executions"])


@router.post(
    "/workflows/{workflow_id}/trigger",
    response_model=ExecutionOut,
    status_code=status.HTTP_201_CREATED,
)
def trigger_workflow(
    workflow_id: int, body: TriggerRequest = TriggerRequest(), db: Session = Depends(get_db)
):
    workflow = db.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")

    # The API only CREATES the execution (status "pending") and answers
    # straight away. The background worker notices the new row and runs it.
    return create_execution(db, workflow, body.payload)


@router.get("/executions", response_model=list[ExecutionOut])
def list_executions(db: Session = Depends(get_db)):
    return db.scalars(select(Execution).order_by(Execution.id.desc())).all()


@router.get("/executions/{execution_id}", response_model=ExecutionOut)
def read_execution(execution_id: int, db: Session = Depends(get_db)):
    execution = db.get(Execution, execution_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="Execution not found")
    return execution
