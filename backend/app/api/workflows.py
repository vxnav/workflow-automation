"""
api/workflows.py - the web addresses (endpoints) for workflows.

CRUD = Create, Read, Update, Delete. Each one is an HTTP request:

    POST   /workflows        -> create
    GET    /workflows        -> list all
    GET    /workflows/{id}   -> read one
    PUT    /workflows/{id}   -> update
    DELETE /workflows/{id}   -> delete

This file only handles HTTP. It stays thin on purpose: no complicated logic.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.execution import UNFINISHED_STATUSES, Execution
from app.models.workflow import Workflow
from app.schemas.workflow import WorkflowCreate, WorkflowOut, WorkflowUpdate

router = APIRouter(prefix="/workflows", tags=["workflows"])


def get_workflow_or_404(db: Session, workflow_id: int) -> Workflow:
    """Small helper used by several endpoints: find the workflow or return 404."""
    workflow = db.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return workflow


@router.post("", response_model=WorkflowOut, status_code=status.HTTP_201_CREATED)
def create_workflow(data: WorkflowCreate, db: Session = Depends(get_db)):
    # `data` has already been validated by Pydantic.
    # model_dump() turns it back into plain dicts/lists, which the JSON
    # columns in the database can store.
    workflow = Workflow(**data.model_dump())
    db.add(workflow)
    db.commit()           # commit = actually save to disk
    db.refresh(workflow)  # reload so we get the id and timestamps the DB set
    return workflow


@router.get("", response_model=list[WorkflowOut])
def list_workflows(db: Session = Depends(get_db)):
    return db.scalars(select(Workflow).order_by(Workflow.id)).all()


@router.get("/{workflow_id}", response_model=WorkflowOut)
def read_workflow(workflow_id: int, db: Session = Depends(get_db)):
    return get_workflow_or_404(db, workflow_id)


@router.put("/{workflow_id}", response_model=WorkflowOut)
def update_workflow(workflow_id: int, data: WorkflowUpdate, db: Session = Depends(get_db)):
    workflow = get_workflow_or_404(db, workflow_id)
    # Copy each new value onto the existing row.
    for key, value in data.model_dump().items():
        setattr(workflow, key, value)
    db.commit()
    db.refresh(workflow)
    return workflow


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workflow(workflow_id: int, db: Session = Depends(get_db)):
    workflow = get_workflow_or_404(db, workflow_id)

    # Don't delete a workflow while runs of it are still in progress.
    unfinished = db.scalar(
        select(func.count())
        .select_from(Execution)
        .where(Execution.workflow_id == workflow_id, Execution.status.in_(UNFINISHED_STATUSES))
    )
    if unfinished:
        raise HTTPException(
            status_code=409, detail=f"{unfinished} execution(s) still in progress"
        )

    db.delete(workflow)
    db.commit()
