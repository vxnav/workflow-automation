"""
Tests for the runner (the engine that walks through steps).
These call the engine directly: no web server involved.
"""

from datetime import timedelta

from app.adapters import mock_channel
from app.database import utc_now
from app.engine.runner import run_execution
from app.models.workflow import Workflow
from app.services.execution_service import create_execution


def make_execution(db, steps, payload=None, entry_condition=None):
    """Helper: save a workflow, trigger it, and return the new execution."""
    workflow = Workflow(name="test", steps=steps, entry_condition=entry_condition)
    db.add(workflow)
    db.commit()
    return create_execution(db, workflow, payload or {})


def task(action="log", **params):
    return {"type": "task", "params": {"action": action, **params}}


def message(recipient="a@b.com", body="hello"):
    return {"type": "message", "params": {"recipient": recipient, "body": body}}


def wait(seconds):
    return {"type": "wait", "params": {"duration_seconds": seconds}}


def condition(field, op, value):
    return {"type": "condition", "params": {"field": field, "op": op, "value": value}}


def test_simple_workflow_completes(db):
    ex = make_execution(db, [task(), message()])
    run_execution(db, ex.id)

    assert ex.status == "completed"
    assert ex.current_step_index == 2
    assert [s.status for s in ex.step_runs] == ["completed", "completed"]
    assert len(mock_channel.SENT) == 1


def test_wait_pauses_then_resumes_from_the_bookmark(db):
    ex = make_execution(db, [task(), wait(60), message()])

    run_execution(db, ex.id)
    # Paused: bookmark is AFTER the wait step, and the wake-up time is saved.
    assert ex.status == "waiting"
    assert ex.current_step_index == 2
    assert timedelta(seconds=55) < ex.resume_at - utc_now() <= timedelta(seconds=60)
    assert len(mock_channel.SENT) == 0          # message not sent yet

    # Running it again (what the worker will do once the time passes)
    # continues from the bookmark. The task step is NOT repeated.
    run_execution(db, ex.id)
    assert ex.status == "completed"
    assert len(mock_channel.SENT) == 1
    assert [s.step_type for s in ex.step_runs] == ["task", "wait", "message"]
    assert all(s.attempt == 1 for s in ex.step_runs)


def test_false_condition_stops_early(db):
    ex = make_execution(db, [condition("score", ">", 10), message()], {"score": 3})
    run_execution(db, ex.id)

    assert ex.status == "stopped"
    assert len(mock_channel.SENT) == 0          # the message step never ran


def test_true_condition_continues(db):
    ex = make_execution(db, [condition("score", ">", 10), message()], {"score": 50})
    run_execution(db, ex.id)

    assert ex.status == "completed"
    assert len(mock_channel.SENT) == 1


def test_entry_condition_false_means_skipped(db):
    entry = {"field": "total", "op": ">", "value": 100}
    ex = make_execution(db, [message()], {"total": 5}, entry_condition=entry)

    assert ex.status == "skipped"
    run_execution(db, ex.id)                    # running a skipped one does nothing
    assert len(mock_channel.SENT) == 0


def test_unknown_task_action_fails_with_a_clear_error(db):
    ex = make_execution(db, [task("explode"), message()])
    run_execution(db, ex.id)

    assert ex.status == "failed"
    assert "Unknown task action" in ex.error
    assert ex.step_runs[0].status == "failed"
    assert len(mock_channel.SENT) == 0          # later steps did not run


def test_placeholders_use_trigger_data(db):
    ex = make_execution(
        db, [message("{{ user.email }}", "Order {{ order.id }} shipped")],
        {"user": {"email": "x@y.com"}, "order": {"id": 42}},
    )
    run_execution(db, ex.id)

    assert mock_channel.SENT == [{"recipient": "x@y.com", "body": "Order 42 shipped"}]


def test_set_variable_is_visible_to_later_steps(db):
    steps = [task("set_variable", name="vip", value=True), condition("vip", "==", True), message()]
    ex = make_execution(db, steps)
    run_execution(db, ex.id)

    assert ex.status == "completed"
    assert ex.context["vip"] is True


def test_running_a_finished_execution_again_does_nothing(db):
    ex = make_execution(db, [message()])
    run_execution(db, ex.id)
    run_execution(db, ex.id)

    assert len(mock_channel.SENT) == 1


def test_editing_the_workflow_does_not_change_a_running_execution(db):
    ex = make_execution(db, [wait(60), message(body="original")])
    run_execution(db, ex.id)                    # now waiting

    workflow = db.get(Workflow, ex.workflow_id)
    workflow.steps = [message(body="EDITED")]   # someone edits the workflow
    db.commit()

    run_execution(db, ex.id)
    assert mock_channel.SENT[0]["body"] == "original"


def test_crash_after_send_before_marking_sent_does_not_send_twice(db):
    ex = make_execution(db, [message("x@y.com", "hi")])

    # Pretend the first attempt delivered the message, then the process died
    # BEFORE the database was told "sent" (so the outbox row would not exist
    # or would still say "pending"). The channel has the key, the DB does not.
    mock_channel.send(f"{ex.id}:0", "x@y.com", "hi")

    # The retry runs the step again. The channel must ignore the repeat.
    run_execution(db, ex.id)

    assert ex.status == "completed"
    assert len(mock_channel.SENT) == 1          # still exactly one delivery


def test_channel_ignores_a_repeated_key():
    mock_channel.send("k1", "a@b.com", "one")
    mock_channel.send("k1", "a@b.com", "one")   # same key: skipped
    mock_channel.send("k2", "a@b.com", "two")   # new key: delivered

    assert len(mock_channel.SENT) == 2
