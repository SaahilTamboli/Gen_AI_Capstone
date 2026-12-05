import json
import logging

from fastapi.testclient import TestClient

from msme_saathi.api import app

client = TestClient(app)


def test_health():
    assert client.get("/health/live").json() == {"status": "live"}
    assert client.get("/health/ready").json()["mode"] == "stub"


def test_chat_correlates_without_logging_prompt(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.request")
    response = client.post(
        "/api/chat", json={"message": "Private GSTIN example", "request_id": "demo-42"}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "stub"
    assert response.json()["request_id"] == response.headers["X-Request-ID"] == "demo-42"
    assert "Private GSTIN example" not in caplog.text
    assert json.loads(caplog.records[0].message)["request_id"] == "demo-42"


def test_invalid_chat_has_safe_errors(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.request")
    for payload in ({}, {"message": 123}, {"message": "  "}, {"message": "x" * 4001}):
        response = client.post("/api/chat", json=payload)
        assert response.status_code == 422
        assert response.json() == {
            "code": "invalid_request",
            "request_id": response.headers["X-Request-ID"],
        }
    assert client.post("/api/chat", content="{", headers={"Content-Type": "application/json"}).status_code == 422
    assert client.post("/api/chat", json={"message": "x" * 33000}).status_code == 413
    assert client.post("/api/chat", content="text").status_code == 415
    response = client.post("/api/chat", json={"token": "private-unexpected-token"})
    assert response.status_code == 422
    assert "private-unexpected-token" not in response.text
    assert "private-unexpected-token" not in caplog.text


def test_ui_status_cache_headers_and_assistant_qa():
    home = client.get("/")
    assert home.status_code == 200
    assert home.headers.get("Cache-Control") == "no-store"

    status = client.get("/api/ui-status")
    assert status.status_code == 200
    assert status.json()["ok"] is True
    assert status.json()["curated_schemes"] == 42

    greeting = client.post("/api/assistant", json={"message": "hi", "locale": "en"})
    assert greeting.status_code == 200
    assert "MSME-Incentive Saathi" in greeting.json()["answer"]

    qa = client.post("/api/assistant", json={"message": "What is Biotechnology Ignition Grant?", "locale": "en"})
    assert qa.status_code == 200
    assert qa.json()["guardrail_blocked"] is False
    assert any(s["policy_id"] == "MYSCHEME-BIG" for s in qa.json()["sources"])

    fraud = client.post("/api/assistant", json={"message": "Please under-report turnover", "locale": "en"})
    assert fraud.status_code == 200
    assert fraud.json()["guardrail_blocked"] is True
