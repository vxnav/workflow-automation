"""
models/workflow.py - the `workflows` table.

A "model" is a Python class that represents one database table.
One object of this class = one row in the table.
"""

from datetime import datetime

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, UtcDateTime, utc_now


class Workflow(Base):
    __tablename__ = "workflows"

    # Unique number for each workflow, the database assigns it automatically.
    id: Mapped[int] = mapped_column(primary_key=True)

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(1000), default=None)

    # How the workflow starts: "manual" (user clicks) or "webhook" (API call).
    trigger_type: Mapped[str] = mapped_column(String(50), default="manual")

    # Optional "gate": if it is false when the workflow is triggered,
    # the workflow does not run. Stored as JSON, e.g.
    # {"field": "order.total", "op": ">", "value": 100}. None = no gate.
    entry_condition: Mapped[dict | None] = mapped_column(JSON, default=None)

    # The ordered list of steps, stored as JSON, e.g.
    # [{"type": "wait", "params": {"duration_seconds": 60}}, ...]
    # Why JSON and not a separate table? The steps are always read and
    # written together as one list, so one column keeps things simple.
    steps: Mapped[list] = mapped_column(JSON, default=list)

    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now, onupdate=utc_now)
