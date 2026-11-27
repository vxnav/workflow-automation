"""
Tests for workflow CRUD. Run from the backend folder with:  pytest -v

Each test gets its OWN fresh temporary database, so tests never affect
each other or our real workflow.db file.
"""

import pytest  # noqa: F401  (the `client` fixture now lives in conftest.py)


# A valid example workflow reused by several tests.
VALID = {
    "name": "Order alert",
    "trigger_type": "manual",
    "entry_condition": {"field": "order.total", "op": ">", "value": 100},
    "steps": [
        {"type": "task", "params": {"action": "log"}},
        {"type": "wait", "params": {"duration_seconds": 60}},
        {"type": "message", "params": {"recipient": "a@b.com", "body": "Hi"}},
    ],
}


def test_create_and_read(client):
    created = client.post("/workflows", json=VALID)
    assert created.status_code == 201
    wf_id = created.json()["id"]

    fetched = client.get(f"/workflows/{wf_id}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Order alert"
    assert len(fetched.json()["steps"]) == 3


def test_list(client):
    client.post("/workflows", json=VALID)
    client.post("/workflows", json={**VALID, "name": "Second"})
    assert len(client.get("/workflows").json()) == 2


def test_update(client):
    wf_id = client.post("/workflows", json=VALID).json()["id"]
    updated = client.put(f"/workflows/{wf_id}", json={**VALID, "name": "Renamed"})
    assert updated.status_code == 200
    assert updated.json()["name"] == "Renamed"


def test_delete(client):
    wf_id = client.post("/workflows", json=VALID).json()["id"]
    assert client.delete(f"/workflows/{wf_id}").status_code == 204
    assert client.get(f"/workflows/{wf_id}").status_code == 404


def test_missing_workflow_returns_404(client):
    assert client.get("/workflows/999").status_code == 404


# ---- validation: bad input must be rejected with 422 ----

def test_rejects_empty_steps(client):
    assert client.post("/workflows", json={**VALID, "steps": []}).status_code == 422


def test_rejects_unknown_step_type(client):
    bad = {**VALID, "steps": [{"type": "explode", "params": {}}]}
    assert client.post("/workflows", json=bad).status_code == 422


def test_rejects_wait_without_duration(client):
    bad = {**VALID, "steps": [{"type": "wait", "params": {}}]}
    assert client.post("/workflows", json=bad).status_code == 422


def test_rejects_message_without_body(client):
    bad = {**VALID, "steps": [{"type": "message", "params": {"recipient": "x"}}]}
    assert client.post("/workflows", json=bad).status_code == 422


def test_rejects_unknown_operator(client):
    bad = {**VALID, "entry_condition": {"field": "a", "op": "DROP TABLE", "value": 1}}
    assert client.post("/workflows", json=bad).status_code == 422
