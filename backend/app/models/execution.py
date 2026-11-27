"""
models/execution.py - the `executions` and `step_runs` tables.

    Workflow  = the recipe       (one row, reused many times)
    Execution = one cooking run  (a new row every time the workflow triggers)
    StepRun   = the diary entry for one step of one run

The Execution row is the "save game": everything needed to continue a run
after a crash lives in it (which step we are on, the data, when to wake up).
"""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint# pyright: ignore[reportMissingImports, reportMissingModuleSource]
from sqlalchemy.orm import Mapped, mapped_column, relationship  # pyright: ignore[reportMissingImports, reportMissingModuleSource]

from app.database import Base, UtcDateTime, utc_now

# All the states an execution can be in:
#   pending   - created, waiting for the engine to start it
#   running   - the engine is working on it right now
#   waiting   - paused on a "wait" step until resume_at
#   completed - every step finished
#   stopped   - a "condition" step was false, so we ended early (not an error)
#   skipped   - the workflow's entry condition was false, so it never started
#   failed    - a step raised an error
UNFINISHED_STATUSES = ("pending", "running", "waiting")
FINISHED_STATUSES = ("completed", "stopped", "skipped", "failed")


class Execution(Base):
    __tablename__ = "executions"
    # An index is like the index of a book: it lets the worker find "which
    # executions are ready?" quickly, even with thousands of rows.
    __table_args__ = (Index("ix_executions_status_resume_at", "status", "resume_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_id: Mapped[int] = mapped_column(ForeignKey("workflows.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending")

    # The "bookmark": which step to do next (0 = the first step).
    # THIS is what makes resuming after a restart possible.
    current_step_index: Mapped[int] = mapped_column(default=0)

    # The data the workflow works with. Starts as the trigger payload
    # and can be changed by steps (e.g. "set_variable").
    context: Mapped[dict] = mapped_column(JSON, default=dict)

    # A COPY of the workflow's steps taken at trigger time. If someone edits
    # the workflow later, runs already in progress are not affected.
    steps: Mapped[list] = mapped_column(JSON, default=list)

    # For "waiting": the moment to continue. Saved in the DB (not a timer in
    # memory), so it survives a restart.
    resume_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)

    # The "lock" (really a lease). When a worker picks this execution up it
    # writes its own name here plus an expiry time. Others see it is taken and
    # leave it alone. If the worker dies, the lease runs out and the execution
    # becomes available again.
    locked_by: Mapped[str | None] = mapped_column(String(100), default=None)
    lock_expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)

    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)

    # Lets us write execution.step_runs to get the diary, in step order.
    step_runs: Mapped[list["StepRun"]] = relationship(
        order_by="StepRun.step_index", cascade="all, delete-orphan"
    )


class StepRun(Base):
    __tablename__ = "step_runs"
    # A step can only have ONE diary entry per execution. The database itself
    # enforces this, so a bug can never create two records for the same step.
    __table_args__ = (UniqueConstraint("execution_id", "step_index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[int] = mapped_column(ForeignKey("executions.id"))
    step_index: Mapped[int]
    step_type: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="running")  # running/completed/failed
    attempt: Mapped[int] = mapped_column(default=0)
    output: Mapped[dict | None] = mapped_column(JSON, default=None)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime, default=None)
