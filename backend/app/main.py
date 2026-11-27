"""
main.py - the entry point. Start the server with:

    uvicorn app.main:app --reload

It creates the app, creates the database tables, and plugs in the routers.
"""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import executions, workflows
from app.database import Base, SessionLocal, engine
from app.engine.worker import recover_after_restart, run_worker
from app.models import execution as _execution_model  # noqa: F401  (see note below)
from app.models import message as _message_model  # noqa: F401
from app.models import workflow as _workflow_model  # noqa: F401


logging.basicConfig(level=logging.INFO)  # so worker/task/message log lines are visible
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs once when the server starts.
    # The model import above is needed so SQLAlchemy "knows" the tables
    # before we ask it to create them. create_all only creates tables that
    # do not exist yet, so it is safe to run on every start.
    Base.metadata.create_all(bind=engine)

    # RESTART RECOVERY: hand back anything that was mid-run when we last died.
    db = SessionLocal()
    try:
        recovered = recover_after_restart(db)
    finally:
        db.close()
    if recovered:
        logger.info("Recovered %s interrupted execution(s)", recovered)

    # Start the background worker. It runs alongside the web server.
    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(run_worker(SessionLocal, stop_event))

    yield  # <- the server is running and handling requests here

    # SHUTDOWN: tell the worker to stop and let it finish its current steps.
    stop_event.set()
    await worker_task


app = FastAPI(title="Workflow Automation", lifespan=lifespan)
app.include_router(workflows.router)
app.include_router(executions.router)


@app.get("/health")
def health():
    """Quick check that the server is alive."""
    return {"status": "ok"}
