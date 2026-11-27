"""
schemas/execution.py - the shape of execution data sent over the API.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TriggerRequest(BaseModel):
    """Body of POST /workflows/{id}/trigger. `payload` is the trigger's data."""
    payload: dict[str, Any] = Field(default_factory=dict)


class StepRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    step_index: int
    step_type: str
    status: str
    attempt: int
    output: dict | None
    error: str | None
    started_at: datetime
    finished_at: datetime | None


class ExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    workflow_id: int
    status: str
    current_step_index: int
    context: dict
    resume_at: datetime | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    step_runs: list[StepRunOut]
