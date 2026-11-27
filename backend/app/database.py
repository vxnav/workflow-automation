"""
database.py - everything needed to talk to the database.

Think of this file as "the phone line to the database".
Other files ask it for a session (a conversation with the DB) and use it.
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.types import TypeDecorator

# SQLite stores everything in one normal file next to our code.
DATABASE_URL = "sqlite:///./workflow.db"

# The "engine" is the actual connection to the database.
# check_same_thread=False is needed because FastAPI may use the DB from
# different threads, and SQLite blocks that by default.
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})


@event.listens_for(engine, "connect")
def set_sqlite_options(dbapi_connection, connection_record):
    """Runs every time a new DB connection opens. We switch on two settings."""
    cursor = dbapi_connection.cursor()
    # WAL mode lets one writer and several readers work at the same time.
    # We need this later, when the background worker and the API both use the DB.
    cursor.execute("PRAGMA journal_mode=WAL")
    # If the DB is busy, wait up to 5 seconds instead of failing instantly
    # with "database is locked".
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.close()


# A "session" is one short conversation with the database
# (open it, read/write, commit, close it).
SessionLocal = sessionmaker(bind=engine, autoflush=False)


def utc_now():
    """Current time in UTC. We ALWAYS use UTC so time zones never confuse us."""
    return datetime.now(timezone.utc)


class UtcDateTime(TypeDecorator):
    """
    A date/time column that always comes back as UTC.

    Why we need it: SQLite quietly throws away the time-zone part when saving.
    Later we compare "wake-up time" with "now", and mixing time-zone-aware and
    plain times crashes Python. This column type fixes that in one place:
      * going IN to the DB  -> convert to UTC
      * coming OUT of the DB -> mark it as UTC again
    """
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            if value.tzinfo is None:
                raise ValueError("Please use timezone-aware datetimes (use utc_now())")
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            value = value.replace(tzinfo=timezone.utc)
        return value


class Base(DeclarativeBase):
    """Every table class we write will inherit from this."""
    pass


def get_db():
    """
    FastAPI calls this for every request that needs the database.
    We open a session, hand it to the endpoint, and ALWAYS close it afterwards
    (the `finally` part), even if the endpoint crashed.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
