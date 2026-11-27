"""
models/message.py - the `messages` table (our "outbox").

Every message the system sends gets a row here BEFORE it is delivered.
The unique constraint means: one message per (execution, step). Even if a
bug or a crash makes the step run twice, the database refuses a second row.
"""

from datetime import datetime

from sqlalchemy import String, Text, UniqueConstraint # pyright: ignore[reportMissingImports, reportMissingModuleSource]
from sqlalchemy.orm import Mapped, mapped_column # pyright: ignore[reportMissingImports, reportMissingModuleSource]

from app.database import Base, UtcDateTime, utc_now


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("execution_id", "step_index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[int]
    step_index: Mapped[int]
    recipient: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending -> sent
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utc_now)
