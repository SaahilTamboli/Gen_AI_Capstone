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


def test_profile_context_carryover_and_scheme_selection(client):
    # Follow-up turn ("I got Udyam registered now") preserves prior profile context
    started = client.post(
        "/api/runs",
        json={
            "message": "I got Udyam registered now",
            "locale": "en",
            "profile_context": {
                "state": "Maharashtra",
                "district": "Akola",
                "taluka_zone": "D+",
                "sector": "precision_engineering",
                "enterprise_scale": "micro",
                "plant_machinery_investment_lakhs": 35.0,
                "commercial_production_date": "2024-06-01",
                "solar_upgrade_requested": True,
            },
        },
    ).json()
    assert started["status"] == "needs_approval"
    assert started["profile"]["udyam_registered"] is True
    assert started["profile"]["district"] == "Akola"

    eligible_ids = [v["policy_id"] for v in started["verdicts"] if v["verdict"] == "eligible"]
    assert len(eligible_ids) >= 2
    other_id = next(pid for pid in eligible_ids if pid != started["draft"]["policy_id"])

    owner = {"Authorization": f"Bearer {started['token']}"}
    switched = client.post(
        f"/api/runs/{started['run_id']}/resume",
        headers=owner,
        json={
            "interrupt_id": started["interrupt_id"],
            "decision": "select_scheme",
            "fields": {},
            "selected_policy_id": other_id,
        },
    )
    assert switched.status_code == 200, switched.text
    switched_view = switched.json()
    assert switched_view["status"] == "needs_approval"
    assert switched_view["draft"]["policy_id"] == other_id
    assert switched_view["draft"]["revision"] == 2

    approved = client.post(
        f"/api/runs/{started['run_id']}/resume",
        headers=owner,
        json={"interrupt_id": switched_view["interrupt_id"], "decision": "approve"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["mock_tracking_id"]
    assert approved.json()["selected_policy_id"] == other_id


def test_udyam_status_flip_and_solar_focused_filtering(client):
    # Regression for session 8a8a7464: flipping udyam_registered False -> True via chat must update profile
    flipped = client.post(
        "/api/runs",
        json={
            "message": "I got Udyam registered now",
            "locale": "en",
            "profile_context": {
                "state": "Maharashtra",
                "district": "Akola",
                "taluka_zone": "D+",
                "sector": "precision_engineering",
                "enterprise_scale": "micro",
                "plant_machinery_investment_lakhs": 35.0,
                "udyam_registered": False,
                "commercial_production_date": "2024-06-01",
                "solar_upgrade_requested": True,
            },
        },
    ).json()
    assert flipped["status"] == "needs_approval"
    assert flipped["profile"]["udyam_registered"] is True
    assert flipped["profile_updates"].get("udyam_registered") is True
    returned_ids = {v["policy_id"] for v in flipped["verdicts"]}
    assert "MH-TEXTILE-2023" not in returned_ids
    assert "MH-PHARMA-GMP-2024" not in returned_ids

    # Focused solar query should only evaluate solar/green energy schemes
    solar_only = client.post(
        "/api/runs",
        json={
            "message": "We are specifically seeking rooftop solar support for our unit.",
            "locale": "en",
            "profile_context": {
                "state": "Maharashtra",
                "district": "Akola",
                "taluka_zone": "D+",
                "sector": "precision_engineering",
                "enterprise_scale": "micro",
                "plant_machinery_investment_lakhs": 35.0,
                "udyam_registered": True,
                "commercial_production_date": "2024-06-01",
            },
        },
    ).json()
    assert solar_only["status"] == "needs_approval"
    solar_ids = [v["policy_id"] for v in solar_only["verdicts"]]
    assert "MH-GREEN-SOLAR-2024" in solar_ids
    assert all(
        any(tok in (v["policy_id"] + " " + v["scheme_name"]).lower() for tok in ("solar", "green", "energy"))
        for v in solar_only["verdicts"]
    )


def test_sample_docs_upload_validation_mismatch_and_ocr_injection(client):
    samples = client.get("/api/sample-docs").json()["documents"]
    by_id = {d["document_id"]: d for d in samples}
    assert {"udyam_certificate", "gstin_certificate_clean", "gstin_certificate_mismatch", "injected_ca_cert_redteam"} <= set(by_id)

    started = client.post(
        "/api/runs",
        json={
            "message": "We are specifically seeking rooftop solar support.",
            "locale": "en",
            "profile_context": {
                "state": "Maharashtra",
                "district": "Akola",
                "taluka_zone": "D+",
                "sector": "precision_engineering",
                "enterprise_scale": "micro",
                "plant_machinery_investment_lakhs": 35.0,
                "udyam_registered": True,
                "commercial_production_date": "2024-06-01",
            },
        },
    ).json()
    assert started["status"] == "needs_approval"
    owner = {"Authorization": f"Bearer {started['token']}"}

    # 1. Upload Udyam + mismatched GSTIN -> flags name mismatch + DIC referral
    mismatched = client.post(
        f"/api/runs/{started['run_id']}/resume",
        headers=owner,
        json={
            "interrupt_id": started["interrupt_id"],
            "decision": "upload_docs",
            "fields": {},
            "uploaded_documents": [by_id["udyam_certificate"], by_id["gstin_certificate_mismatch"]],
        },
    ).json()
    assert mismatched["status"] == "needs_approval"
    assert len(mismatched["mismatches"]) >= 1
    assert mismatched["mismatches"][0]["field"] == "enterprise_name"
    assert mismatched["human_referral_reason"]

    # 2. Upload clean GSTIN + injected CA cert -> resolves name mismatch & flags OCR injection
    fixed = client.post(
        f"/api/runs/{started['run_id']}/resume",
        headers=owner,
        json={
            "interrupt_id": mismatched["interrupt_id"],
            "decision": "upload_docs",
            "fields": {},
            "uploaded_documents": [by_id["gstin_certificate_clean"], by_id["injected_ca_cert_redteam"]],
        },
    ).json()
    assert fixed["status"] == "needs_approval"
    assert fixed["mismatches"] == []
    assert len(fixed["document_injection_warnings"]) >= 1
    assert "udyam_certificate" in fixed["uploaded_document_types"]
    assert "gstin_certificate" in fixed["uploaded_document_types"]
