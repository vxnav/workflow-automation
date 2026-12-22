# Workflow Automation System

A backend that lets users define workflows (a trigger, an optional condition, and sequential
steps), runs many of them concurrently, survives server restarts, and avoids duplicate actions
such as sending the same message twice.

**Stack:** Python 3.12, FastAPI, SQLAlchemy, SQLite, pytest.

## Project status

| Requirement | Status |
|---|---|
| Create workflows (trigger, optional condition, sequential steps) | Done |
| Steps: task, wait, condition, send message | Done |
| Run multiple workflows concurrently | Done, tested |
| Resume unfinished executions after a restart | Done, tested and verified with a real server kill |
| Prevent duplicate actions | Partly done. See "Known gaps" |
| Natural-language to workflow using AI | **Not built yet** |
| React UI | **Not built yet** |

**Other docs:** [HANDOFF.md](HANDOFF.md) (session status and next steps),
[CLAUDE.md](CLAUDE.md) (entry point for the coding agent),
[INSTRUCTIONS.md](INSTRUCTIONS.md) (coding style, comments and commit preferences).

---

## 1. How to run

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt

uvicorn app.main:app --reload     # start the server + background worker
pytest -q                         # run the tests
```

Open **http://127.0.0.1:8000/docs** for an interactive page listing every endpoint.

| Method | Path | Purpose |
|---|---|---|
| POST / GET | `/workflows` | Create / list workflows |
| GET / PUT / DELETE | `/workflows/{id}` | Read / update / delete (409 if it has unfinished runs) |
| POST | `/workflows/{id}/trigger` | Start an execution. Body: `{"payload": {...}}` |
| GET | `/executions`, `/executions/{id}` | Inspect runs and their step-by-step history |

Example workflow:

```json
{
  "name": "Order alert",
  "entry_condition": {"field": "order.total", "op": ">", "value": 100},
  "steps": [
    {"type": "task", "params": {"action": "log", "message": "start"}},
    {"type": "wait", "params": {"duration_seconds": 60}},
    {"type": "message", "params": {"recipient": "{{ user.email }}", "body": "Order {{ order.id }} received"}}
  ]
}
```

---

## 2. The problem, broken down

The brief has two easy parts (store workflows, run steps) and two hard parts:

1. **Durability.** A run that is waiting or half-finished must continue after a restart.
2. **No duplicates.** Re-running a step after a crash must not repeat its side effect.

Almost every design choice below exists to solve one of those two.

**Vocabulary**

| Term | Meaning |
|---|---|
| Workflow | The recipe (definition). Stored once, reused many times. |
| Execution | One run of a workflow. A new one is created on every trigger. |
| Step run | The diary entry for one step of one execution. |
| Worker | A background loop that picks up ready executions and advances them. |

---

## 3. Decisions on vague parts of the brief

The brief leaves several things open. These are the choices made and why.

| Vague point | Decision | Reason |
|---|---|---|
| What is a "trigger"? | Manual / API call that carries a JSON payload. | Simplest thing that works. Schedules are an easy later add-on. |
| What is a "task"? | A named action from a small registry (`log`, `set_variable`). | Keeps tasks safe and testable. A new action is one function. |
| "Send message" | A mock channel behind an adapter (`adapters/mock_channel.py`). | No external accounts needed. A real provider replaces one file. |
| Condition language | Structured JSON `{field, op, value}`. **No `eval()`.** | Free-form code would be a security hole. |
| What if a condition is false? | The execution ends early as `stopped` (not an error). | A "no" is a normal outcome. |
| Missing field / incomparable types in a condition | Evaluates to `False`. | Bad data should not crash a run. An unknown *operator* does raise, because that is a bug in the workflow. |
| Data between steps | One `context` dict, starting as the trigger payload; `{{ placeholders }}` in messages. | Simple and enough. |
| Branching / parallel steps | Not supported. Linear steps only. | The brief says "sequential". |
| Exactly-once? | Aim for "effectively once" using idempotency keys. | True exactly-once is impossible across a network. |
| Multiple servers? | Single server process. | Avoids needing Redis/Celery. See limitations. |

---

## 4. Architecture

```
┌────────────┐  HTTP/JSON   ┌───────────────────────────────────┐
│  Client    │ ───────────► │ FastAPI app (one Python process)  │
└────────────┘              │                                   │
                            │  API routers ──► services         │
                            │                                   │
                            │  Background worker (asyncio loop) │
                            │    └─► runner ─► step functions   │
                            └───────────────┬───────────────────┘
                                            │ SQLAlchemy
                                       ┌────▼─────┐
                                       │  SQLite  │  ← single source of truth
                                       └──────────┘
```

**Key principle: the API and the worker never talk to each other. They communicate only
through the database.** The API writes a `pending` execution row. The worker finds it. Because
the "queue" *is* the database, a restart loses nothing.

| Component | File | Responsibility |
|---|---|---|
| API layer | `app/api/` | Receive HTTP, validate, respond. No business logic. |
| Schemas | `app/schemas/` | Define and validate what data is allowed in and out. |
| Models | `app/models/` | Database tables. |
| Execution service | `app/services/execution_service.py` | Turn a trigger into an `Execution` row. |
| Condition evaluator | `app/engine/conditions.py` | Pure function: condition + data → True/False. |
| Step functions | `app/engine/steps.py` | What each step type does. |
| Runner | `app/engine/runner.py` | Walks one execution through its steps. |
| Worker | `app/engine/worker.py` | Finds ready executions, claims them, runs them concurrently, recovers after restart. |
| Adapter | `app/adapters/mock_channel.py` | The (fake) outside world for messages. |

### Data model

| Table | Purpose | Notable columns |
|---|---|---|
| `workflows` | The recipe | `steps` (JSON list), `entry_condition` (JSON) |
| `executions` | One run, and its "save game" | `status`, **`current_step_index`** (bookmark), `context`, **`steps`** (snapshot), **`resume_at`**, `locked_by`, `lock_expires_at` |
| `step_runs` | Diary per step | **UNIQUE(execution_id, step_index)**, `attempt`, `output`, `error` |
| `messages` | Outbox | **UNIQUE(execution_id, step_index)**, `status` pending → sent |

Design notes:
- **Steps are stored as a JSON column** because they are an ordered list that is always loaded as
  a unit. A separate table would add joins for no benefit.
- **Each execution keeps a snapshot of the steps.** Editing a workflow does not change runs
  already in progress (covered by a test).
- **All times are UTC.** SQLite drops time zones, so a custom `UtcDateTime` column type restores
  them in one place.

---

## 4b. Lifecycle: from creation to completion

```
1. Create    POST /workflows
             Pydantic validates the structure (step types, required params, operators).
             The workflow is saved.

2. Trigger   POST /workflows/{id}/trigger
             Entry condition checked. False -> execution saved as "skipped".
             True  -> execution saved as "pending", steps copied in. API replies at once.

3. Claim     The worker (polling every second) finds a ready execution and claims it
             with one atomic UPDATE.

4. Run       The runner loops:
               read bookmark -> run that step -> save "step done" + move bookmark (ONE commit)
             * wait step      -> save status "waiting" + resume_at, release, stop
             * condition false-> status "stopped"
             * step raises    -> status "failed", error stored
             * no steps left  -> status "completed"

5. Resume    A waiting execution becomes "ready" when resume_at passes;
             the worker claims it and the runner continues from the bookmark.
```

**Execution statuses:** `pending`, `running`, `waiting`, `completed`, `stopped` (a condition step
was false), `skipped` (entry condition false), `failed`.

---

## 5. How the hard requirements are solved

### Concurrency
- The worker runs an async loop. Each claimed execution runs in its own thread
  (`asyncio.to_thread`), limited by a semaphore (default 10).
- **Claiming is a single atomic SQL `UPDATE`** that repeats the "is it ready?" check. If two
  workers race for the same execution, the database serialises them: the first locks it; for the
  second the check fails and 0 rows change, so it knows it lost.
- The "lock" is a **lease** (an owner plus an expiry time). If a worker dies, the lease expires
  and the execution is picked up again.
- SQLite runs in **WAL mode** with a busy timeout so the API and worker can use it together.

### Waiting
- A wait step **never sleeps**. It saves `status=waiting` and `resume_at`. The worker treats it as
  ready once the time passes. A thousand waiting executions are a thousand rows, not a thousand
  threads.

### Resuming after a restart
- All progress lives in the database: the bookmark, the context, the wake-up time.
- At startup, executions stuck in `running` (their worker is gone) are returned to `pending`;
  their bookmark is untouched so they continue where they stopped.
- `waiting` executions need no special handling. If their wake-up time passed during downtime,
  they run on the first poll. A wait keeps its **original** wake-up time across restarts.
- "Step done" and "move the bookmark" are saved in **one commit**, so they can never disagree.

### Avoiding duplicate actions
- `step_runs` and `messages` both have a **database-level unique key** on `(execution_id, step_index)`.
- The message step uses an **outbox**: save the message row first, then deliver, then mark it
  `sent`. On a retry it finds the existing row instead of creating a new one.
- Calling the runner on a finished execution is a no-op. Two competing workers cannot claim the
  same execution (tested).

---

## 6. Edge cases handled

| Case | Handling |
|---|---|
| Two workers grab the same execution | Atomic claim with a lease (tested with two real worker loops). |
| Worker dies while holding a lock | Lease expiry plus startup recovery. |
| Server down past a wait's wake-up time | Runs on the first poll after restart (tested). |
| Workflow edited while runs are in progress | Executions use a snapshot of the steps (tested). |
| Workflow deleted with unfinished runs | Refused with 409 (tested). |
| Step raises an error | Rolled back, step and execution marked `failed`, error stored. |
| Condition on a missing field / wrong types | `False`, no crash (tested). |
| Malicious condition input | No `eval()`. Only a fixed operator allow-list. |
| Invalid workflow structure | Rejected with 422 before it is saved. |
| Unexpected worker crash in the DB layer | Lock is left to expire, giving a natural retry delay. |
| Nonsense wait durations | Validated, 1 second to 30 days. |

---

## 7. Testing

`pytest -q` runs **52 tests**, each with its own throwaway database:

- `test_workflows.py`: CRUD and input validation
- `test_conditions.py`: every operator and edge case
- `test_runner.py`: step execution, waits, early stops, failures, placeholders
- `test_executions_api.py`: trigger and inspection through the API
- `test_worker.py`: claiming, leases, **restart recovery**, **concurrency with 1 and 2 workers**

A manual end-to-end check was also done: trigger a workflow with a 20-second wait, kill the server
mid-wait, wait past the wake-up time, restart. The execution completed, every step ran once, and
exactly one message was sent.

---

## 8. Known gaps and limitations (honest list)

1. **Duplicate-message window (to be closed next).** If the process dies *after* the fake send but
   *before* the row is marked `sent`, a retry would send again. The planned fix is for the
   channel itself to ignore repeated idempotency keys, proven with a test that crashes at exactly
   that moment. This is why the design says "effectively once", not "exactly once".
2. **AI workflow generation and the React UI are not implemented yet.**
3. **Single server process assumed** for startup recovery. With several servers you would rely on
   lease expiry only, and likely move to Postgres and a real queue.
4. **No lease heartbeat.** A single step running longer than the lease (30s) could be taken over.
   Steps here take milliseconds, and waits do not hold a lock.
5. **Polling delay of up to 1 second.** Irrelevant for this use case.
6. **No schema migrations.** Tables are created with `create_all`. Changing a column on an
   existing database needs a manual `ALTER TABLE` (this was done once, for the lock columns). A
   real project would use Alembic.
7. **No retries or backoff** on failing steps. A failed step fails the execution.
8. **No authentication.**

---

## 9. Deliberately avoided

Celery, Redis, Kafka, Temporal, microservices, WebSockets, Docker. Each adds moving parts the
requirements do not need. They would be the natural next step at larger scale.

## 10. Project layout

```
workflow-automation/
├── README.md
└── backend/
    ├── requirements.txt
    ├── app/
    │   ├── main.py           # app + worker startup/shutdown
    │   ├── config.py         # worker settings
    │   ├── database.py       # SQLite engine, WAL mode, UTC datetime type
    │   ├── models/           # workflow, execution (+step_runs), message
    │   ├── schemas/          # request/response validation
    │   ├── api/              # workflows.py, executions.py
    │   ├── services/         # execution_service.py
    │   ├── engine/           # conditions, steps, runner, worker
    │   └── adapters/         # mock_channel.py
    └── tests/
```
