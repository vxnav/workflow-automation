# CLAUDE.md

Workflow automation backend (FastAPI + SQLAlchemy + SQLite). Durable, concurrent, duplicate-safe workflow runs.

## Read these, in this order
1. [HANDOFF.md](HANDOFF.md) - current status, what's done, what's next, file map. Start here.
2. [INSTRUCTIONS.md](INSTRUCTIONS.md) - how to behave: simple code, line-by-line comments, small commits. **Mandatory.**
3. [README.md](README.md) - full design: architecture, decisions, edge cases, known gaps. Open only when needed.

## Commands (run from `backend/`, Windows)
```
python -m venv .venv ; .venv\Scripts\activate ; pip install -r requirements.txt
uvicorn app.main:app --reload      # server + worker, docs at http://127.0.0.1:8000/docs
python -m pytest -q                # 54 tests, should all pass
```

## Architecture in five lines
- API and worker never talk directly; they communicate only through the database.
- `executions` row is the "save game": `current_step_index`, `context`, `steps` snapshot, `resume_at`, lease.
- Waits never sleep; they store `resume_at`.
- Duplicates are prevented by UNIQUE(execution_id, step_index) on `step_runs` and `messages`.
- Conditions are structured JSON, never `eval()`.

## Rules for changes
- Follow [INSTRUCTIONS.md](INSTRUCTIONS.md): simplest working code, detailed comments, one small commit per step.
- Keep "step done + bookmark move" in a single commit.
- New step type: add function in `engine/steps.py`, register in `STEP_FUNCTIONS`, extend `schemas/workflow.py`, add tests.
- Real message provider: replace only `adapters/mock_channel.py`.
- Secrets go in `.env` (gitignored). Never commit them.
- Update HANDOFF.md at the end of each session.
