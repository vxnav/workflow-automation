# Handoff

Read this first. It is written so the next session can start working without re-reading the codebase.
Last updated: 2026-12-22.

## What this project is
A Python backend for user-defined workflows (trigger + optional condition + sequential steps).
Runs many workflows concurrently, survives server restarts, avoids duplicate actions (e.g. sending
the same message twice). Stack: Python 3.12, FastAPI, SQLAlchemy, SQLite, pytest.
Full detail: [README.md](README.md).

## Git state
- Branch `main`, in sync with `origin` (https://github.com/vxnav/workflow-automation).
- History: `Initial commit` -> `Code for automation workflow` -> `Merge remote initial commit`.
- Nothing uncommitted before this docs session.

## Done
- Workflow CRUD API (`/workflows`), validated with Pydantic. Delete refused (409) if runs are unfinished.
- Trigger API (`POST /workflows/{id}/trigger`) + inspection (`/executions`).
- Step types: `task` (actions `log`, `set_variable`), `wait`, `condition`, `message`.
- Entry condition (gate) as structured JSON `{field, op, value}`, no `eval()`.
- Background worker: atomic claim with lease, concurrency (semaphore, default 10), wait via `resume_at`
  (no sleeping), restart recovery (`running` -> `pending`).
- Duplicate protection: UNIQUE(execution_id, step_index) on `step_runs` and `messages`; outbox pattern.
- Tests: **52 passing** (`cd backend && .venv\Scripts\python -m pytest -q`, ~14s).

## Left to do (priority order)
1. **Close the duplicate-message window.** Crash after mock send but before marking the row `sent`
   causes a resend on retry. Fix: make `adapters/mock_channel.py` ignore repeated idempotency keys
   (execution_id + step_index), and add a test that crashes at exactly that moment.
2. **AI natural-language -> workflow generation.** Not started. Needs an API key in `.env` (already
   gitignored). The output must be validated by the existing `WorkflowCreate` schema before saving.
   Use model ID `claude-sonnet-5-5` unless told otherwise.
3. **React UI.** Not started. No frontend folder exists yet.
4. Smaller known gaps: no retries/backoff, no lease heartbeat, no Alembic migrations, no auth,
   single-process assumption. See README section 8.

## Where things are (so you don't have to search)
| Need | File |
|---|---|
| App start, worker startup/shutdown | `backend/app/main.py` |
| Worker settings (poll, lease, concurrency) | `backend/app/config.py` |
| Claim / lease / restart recovery | `backend/app/engine/worker.py` |
| Walks one execution through steps | `backend/app/engine/runner.py` |
| Step implementations + `STEP_FUNCTIONS` registry | `backend/app/engine/steps.py` |
| Condition evaluator | `backend/app/engine/conditions.py` |
| Request/response + workflow validation | `backend/app/schemas/` |
| Tables | `backend/app/models/` |
| Fake message sender | `backend/app/adapters/mock_channel.py` |
| Tests | `backend/tests/` (each test uses its own throwaway DB via `conftest.py`) |

## Gotchas
- Windows + PowerShell. venv lives at `backend/.venv` (gitignored). Run commands from `backend/`.
- No migrations: changing a column needs a manual `ALTER TABLE` or deleting the local `.db` file.
- A step's DB write and the bookmark move happen in ONE commit. Keep it that way.
- Executions copy the workflow's steps at trigger time (snapshot). Don't read steps from the workflow mid-run.
- Working style rules are in [INSTRUCTIONS.md](INSTRUCTIONS.md). Follow them.
