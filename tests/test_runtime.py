from fastapi.testclient import TestClient
import sqlite3
import pytest

from msme_saathi.api import app
from msme_saathi.runtime import DemoRunner


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setitem(app.state._state, "runner", DemoRunner(tmp_path / "demo.sqlite"))
    return TestClient(app)


def test_session_ownership_resume_and_delete(client):
    assert client.get("/").status_code == 200
    assert client.get("/assets/app.js").status_code == 200
    initial = client.post("/api/runs", json={"message": "Akola unit with 35 lakhs investment"}).json()
    root = f"/api/runs/{initial['run_id']}"
    owner = {"Authorization": f"Bearer {initial['token']}"}
    assert client.get(root).status_code == 401
    assert client.get(root, headers={"Authorization": "Bearer stranger"}).status_code == 404
    assert client.get(root, headers=owner).json()["status"] == "needs_input"
    for _ in range(3):
        view = client.get(root, headers=owner).json()
        if view["status"] != "needs_input":
            break
        values = {"udyam_registered": True, "enterprise_scale": "micro", "commercial_production_date": "2024-06-01"}
        response = client.post(root + "/resume", headers=owner, json={
            "interrupt_id": view["interrupt_id"], "fields": {key: values[key] for key in view["fields"]},
        })
        assert response.status_code == 200, response.text
    assert view["status"] == "needs_approval"
    assert "challenge" not in view
    request = {"interrupt_id": view["interrupt_id"], "decision": "approve"}
    assert client.post(root + "/resume", headers={"Authorization": "Bearer stranger"}, json=request).status_code == 404
    completed = client.post(root + "/resume", headers=owner, json=request)
    assert completed.status_code == 200, completed.text
    assert completed.json()["mock_tracking_id"]
    with sqlite3.connect(app.state.runner.path) as conn:
        assert conn.execute("SELECT count(*) FROM demo_submissions").fetchone() == (1,)
    assert client.post(root + "/resume", headers=owner, json=request).status_code == 409
    assert client.delete(root, headers=owner).json() == {"status": "deleted"}
    assert client.get(root, headers=owner).status_code == 404
    with sqlite3.connect(app.state.runner.path) as conn:
        assert conn.execute("SELECT count(*) FROM demo_submissions").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM checkpoints").fetchone() == (0,)
    assert "saathi_operations_total" in client.get("/metrics").text


def test_runner_uses_registered_adapter_and_rejects_write_adapter(tmp_path):
    captured = []

    def search(**arguments):
        captured.append(arguments["query"])
        return []

    path = tmp_path / "demo.sqlite"
    runner = DemoRunner(path, adapters={"msme-policies-kb.search_policies": search})
    assert runner.start("Synthetic enterprise", "en")["status"] == "completed"
    assert captured == ["Synthetic enterprise", "Synthetic enterprise"]
    with pytest.raises(ValueError):
        DemoRunner(path, adapters={"mock-portal.submit_application": search})
