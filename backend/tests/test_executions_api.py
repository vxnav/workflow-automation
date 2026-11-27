"""
Tests for the trigger / execution endpoints, end to end through the API.

Note: the API only CREATES executions now. The background worker (which is not
running inside these tests) does the running, so we call the worker's
functions by hand where we want that to happen.
"""

from app.engine.worker import claim_and_process_one

WORKFLOW = {
    "name": "Order alert",
    "steps": [
        {"type": "task", "params": {"action": "log", "message": "start"}},
        {"type": "wait", "params": {"duration_seconds": 60}},
        {"type": "message", "params": {"recipient": "a@b.com", "body": "Hi {{ name }}"}},
    ],
}


def test_trigger_only_creates_a_pending_execution(client):
    wf_id = client.post("/workflows", json=WORKFLOW).json()["id"]

    response = client.post(f"/workflows/{wf_id}/trigger", json={"payload": {"name": "Asha"}})
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"      # nothing has run yet
    assert body["step_runs"] == []
    assert body["context"] == {"name": "Asha"}


def test_worker_then_moves_it_to_waiting(client, session_factory):
    wf_id = client.post("/workflows", json=WORKFLOW).json()["id"]
    ex_id = client.post(f"/workflows/{wf_id}/trigger").json()["id"]

    claim_and_process_one(session_factory, "test-worker")   # what the worker loop does

    body = client.get(f"/executions/{ex_id}").json()
    assert body["status"] == "waiting"
    assert body["resume_at"] is not None
    assert [s["step_type"] for s in body["step_runs"]] == ["task", "wait"]


def test_read_and_list_executions(client):
    wf_id = client.post("/workflows", json=WORKFLOW).json()["id"]
    ex_id = client.post(f"/workflows/{wf_id}/trigger").json()["id"]

    assert client.get(f"/executions/{ex_id}").json()["id"] == ex_id
    assert len(client.get("/executions").json()) == 1
    assert client.get("/executions/999").status_code == 404


def test_trigger_unknown_workflow_is_404(client):
    assert client.post("/workflows/999/trigger").status_code == 404


def test_cannot_delete_workflow_with_unfinished_execution(client):
    wf_id = client.post("/workflows", json=WORKFLOW).json()["id"]
    client.post(f"/workflows/{wf_id}/trigger")          # leaves it "pending"

    assert client.delete(f"/workflows/{wf_id}").status_code == 409
