"""
conftest.py - shared test setup. pytest loads this file automatically.

Every test gets:
  * its OWN fresh temporary database  (so tests never affect each other)
  * an empty "sent messages" list     (so delivery counts start at zero)
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.adapters import mock_channel
from app.database import Base, get_db
from app.main import app


@pytest.fixture
def session_factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)  # all models are imported by app.main
    return sessionmaker(bind=engine, autoflush=False)


@pytest.fixture
def db(session_factory):
    """A database session for tests that call the engine code directly."""
    session = session_factory()
    yield session
    session.close()


@pytest.fixture
def client(session_factory):
    """A fake web browser for tests that call the API."""

    def override_get_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def clear_sent_messages():
    mock_channel.SENT.clear()
    mock_channel._SEEN_KEYS.clear()  # forget old keys so tests stay independent
