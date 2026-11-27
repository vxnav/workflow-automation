"""
schemas/workflow.py - the SHAPE of data going in and out of our API.

Models (models/) describe database tables.
Schemas (here) describe what a user is allowed to SEND and what we SEND BACK.
Pydantic checks the incoming data automatically. If it is wrong, FastAPI
replies with a clear 422 error before our code even runs.

This validation will be reused later to check what the AI generates,
so the AI can never save a broken workflow.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The only comparisons a condition may use. We deliberately do NOT let users
# type Python code (eval) - that would be a security hole.
Operator = Literal["==", "!=", ">", "<", ">=", "<=", "contains"]

# 30 days in seconds. Stops silly values like "wait 100 years".
MAX_WAIT_SECONDS = 30 * 24 * 60 * 60


class Condition(BaseModel):
    """A simple yes/no test, e.g.  order.total > 100"""
    field: str            # where to look in the trigger data, e.g. "order.total"
    op: Operator
    value: Any            # what to compare against


class Step(BaseModel):
    """One step of a workflow."""
    type: Literal["task", "wait", "condition", "message"]
    name: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_params_match_type(self):
        """Each step type needs different settings. Check they are present."""
        p = self.params

        if self.type == "task":
            if not p.get("action"):
                raise ValueError("a 'task' step needs params.action")

        elif self.type == "wait":
            seconds = p.get("duration_seconds")
            if not isinstance(seconds, int) or isinstance(seconds, bool):
                raise ValueError("a 'wait' step needs params.duration_seconds (a whole number)")
            if not 1 <= seconds <= MAX_WAIT_SECONDS:
                raise ValueError(f"duration_seconds must be between 1 and {MAX_WAIT_SECONDS}")

        elif self.type == "message":
            if not p.get("recipient") or not p.get("body"):
                raise ValueError("a 'message' step needs params.recipient and params.body")

        elif self.type == "condition":
            # Re-use the Condition schema above to validate field/op/value.
            Condition(**p)

        return self


class WorkflowBase(BaseModel):
    """Fields the user provides when creating or updating a workflow."""
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    trigger_type: Literal["manual", "webhook"] = "manual"
    entry_condition: Condition | None = None
    steps: list[Step] = Field(min_length=1)   # at least one step


class WorkflowCreate(WorkflowBase):
    """Body of POST /workflows."""
    pass


class WorkflowUpdate(WorkflowBase):
    """Body of PUT /workflows/{id}. Same shape: we replace the whole workflow."""
    pass


class WorkflowOut(WorkflowBase):
    """What we send back. Same as the input plus the fields the DB adds."""
    # from_attributes lets Pydantic read directly from a database object.
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime
