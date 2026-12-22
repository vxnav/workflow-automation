"""
engine/steps.py - what each kind of step actually DOES.

Every step is one small function with the same shape:

    function(db, execution, step_index, step)  ->  StepResult

The step does its job and returns a StepResult that tells the runner what to
do next: carry on, pause until a time, or stop. The step functions never
move the bookmark (current_step_index) themselves. Only the runner does that,
in one place, so it is easy to reason about.
"""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters import mock_channel
from app.database import utc_now
from app.engine.conditions import _MISSING, evaluate_condition, get_field
from app.models.execution import Execution
from app.models.message import Message

logger = logging.getLogger(__name__)


@dataclass
class StepResult:
    """What a step reports back to the runner."""
    output: dict = field(default_factory=dict)  # saved in the step's diary entry
    context: dict | None = None                 # a NEW context, if the step changed it
    wait_until: datetime | None = None          # "pause until this time"
    stop: bool = False                          # "end the workflow here"


# ---------------------------------------------------------------- task ----

def _action_log(params: dict, context: dict) -> dict:
    logger.info("TASK log: %s", params.get("message", ""))
    return {"logged": params.get("message", "")}


def _action_set_variable(params: dict, context: dict) -> dict:
    # Stores a value in the context so LATER steps can use it.
    context[params["name"]] = params.get("value")
    return {"set": params["name"]}


# The list of things a "task" step is allowed to do.
# To add a new action, write a function above and add it here.
TASK_ACTIONS = {"log": _action_log, "set_variable": _action_set_variable}


def run_task(db: Session, execution: Execution, step_index: int, step: dict) -> StepResult:
    params = step["params"]
    action = TASK_ACTIONS.get(params["action"])
    if action is None:
        raise ValueError(f"Unknown task action: {params['action']!r}")

    # We work on a COPY of the context. SQLAlchemy does not notice changes made
    # inside a JSON value, but it DOES notice when we assign a whole new dict.
    new_context = dict(execution.context)
    output = action(params, new_context)
    return StepResult(output=output, context=new_context)


# ---------------------------------------------------------------- wait ----

def run_wait(db: Session, execution: Execution, step_index: int, step: dict) -> StepResult:
    # We do NOT sleep. Sleeping would lose the wait if the server restarts.
    # We only compute the wake-up time; the runner saves it in the database.
    wake_up_at = utc_now() + timedelta(seconds=step["params"]["duration_seconds"])
    return StepResult(output={"resume_at": wake_up_at.isoformat()}, wait_until=wake_up_at)


# ----------------------------------------------------------- condition ----

def run_condition(db: Session, execution: Execution, step_index: int, step: dict) -> StepResult:
    passed = evaluate_condition(step["params"], execution.context)
    # False is not an error: the workflow simply ends early ("stopped").
    return StepResult(output={"passed": passed}, stop=not passed)


# ------------------------------------------------------------- message ----

def _fill_placeholders(text: str, context: dict) -> str:
    """Replace {{ order.id }} with the real value from the context."""
    def replace(match):
        value = get_field(context, match.group(1))
        return "" if value is _MISSING else str(value)

    return re.sub(r"\{\{\s*([\w.]+)\s*\}\}", replace, text)


def run_message(db: Session, execution: Execution, step_index: int, step: dict) -> StepResult:
    params = step["params"]

    # Is there already a message for THIS step of THIS execution?
    # (There would be if we crashed and are now re-running the step.)
    message = db.scalar(
        select(Message).where(
            Message.execution_id == execution.id, Message.step_index == step_index
        )
    )

    if message is None:
        # 1) Write the message to the outbox FIRST and save it.
        message = Message(
            execution_id=execution.id,
            step_index=step_index,
            recipient=_fill_placeholders(params["recipient"], execution.context),
            body=_fill_placeholders(params["body"], execution.context),
            status="pending",
        )
        db.add(message)
        db.commit()

    if message.status != "sent":
        # 2) Only then deliver it, and 3) mark it as sent.
        # The key is unique per (execution, step). If we crash after this call
        # and re-run the step, the channel sees the same key and ignores it.
        key = f"{execution.id}:{step_index}"
        mock_channel.send(key, message.recipient, message.body)
        message.status = "sent"
        # (committed by the runner together with the rest of the step)

    return StepResult(output={"recipient": message.recipient, "body": message.body})


# ------------------------------------------------------------ dispatch ----

STEP_FUNCTIONS = {
    "task": run_task,
    "wait": run_wait,
    "condition": run_condition,
    "message": run_message,
}


def run_step(db: Session, execution: Execution, step_index: int, step: dict) -> StepResult:
    """Pick the right function for this step's type and run it."""
    return STEP_FUNCTIONS[step["type"]](db, execution, step_index, step)
