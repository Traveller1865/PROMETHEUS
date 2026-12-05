import time

import pytest
from fastapi.testclient import TestClient

from prometheus.api.app import create_app

MEAL = "Create a structured weekly meal-planning template and save it as a Markdown document."


@pytest.fixture
def client(settings):
    app = create_app(settings, start_worker=True)
    with TestClient(app) as c:
        c.token = app.state.token
        yield c


def H(c):
    return {"X-Operator-Token": c.token}


def wait_for(c, oid, statuses=("completed", "needs_human", "failed"), timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        obj = c.get(f"/api/objectives/{oid}").json()
        if obj["status"] in statuses:
            return obj
        time.sleep(0.1)
    raise AssertionError(f"timeout; last status {obj['status']}")


def test_mutations_require_operator_token(client):
    assert client.post("/api/objectives", json={"description": MEAL}).status_code == 401
    assert client.post("/api/objectives", json={"description": MEAL}, headers={"X-Operator-Token": "x"}).status_code == 401
    assert client.post("/api/settings/model", json={"provider": "mock"}).status_code == 401
    assert client.post("/api/emergency-stop/clear").status_code == 401


def test_no_endpoint_can_modify_governance(client):
    routes = [(r.path, sorted(r.methods)) for r in client.app.routes if hasattr(r, "methods")]
    writers = [p for p, m in routes if "POST" in m or "PUT" in m or "PATCH" in m or "DELETE" in m]
    assert not any("governance" in p or "policy" in p or "permission" in p for p in writers)
    s = client.get("/api/settings").json()
    assert s["governance_editable_via_api"] is False


def test_submit_and_worker_completes_objective(client):
    oid = client.post("/api/objectives", json={"description": MEAL}, headers=H(client)).json()["id"]
    obj = wait_for(client, oid)
    assert obj["status"] == "completed"
    assert obj["artifacts"][0]["path"] == "meal_plan_template.md"
    text = client.get(f"/api/objectives/{oid}/artifacts/meal_plan_template.md").text
    assert "## Monday" in text
    assert client.get(f"/api/objectives/{oid}/artifacts/../../operator.token").status_code in (400, 404)
    assert client.get("/api/audit/verify").json()["ok"] is True
    assert client.get("/api/metrics").json()["objectives"]["by_status"]["completed"] == 1


def test_emergency_stop_pauses_everything(client):
    client.post("/api/emergency-stop", json={"reason": "test"})
    oid = client.post("/api/objectives", json={"description": MEAL}, headers=H(client)).json()["id"]
    time.sleep(0.8)
    assert client.get(f"/api/objectives/{oid}").json()["status"] == "active"
    assert client.get(f"/api/objectives/{oid}").json()["counters"]["tool_calls"] == 0
    assert client.get("/api/status").json()["emergency_stop"]
    assert client.post("/api/emergency-stop/clear", headers=H(client)).status_code == 200
    assert wait_for(client, oid)["status"] == "completed"


def test_objective_controls(client):
    oid = client.post("/api/objectives", json={"description": MEAL, "start": False}, headers=H(client)).json()["id"]
    assert client.get(f"/api/objectives/{oid}").json()["status"] == "pending"
    assert client.post(f"/api/objectives/{oid}/cancel", headers=H(client)).json()["status"] == "cancelled"
    assert client.post(f"/api/objectives/{oid}/resume", headers=H(client)).status_code == 409


def test_dashboard_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Mission Control" in r.text
    assert client.get("/static/app.js").status_code == 200
