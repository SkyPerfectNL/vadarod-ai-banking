from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

def test_confirmation_fails_closed():
    response = client.post("/api/v1/payments/demo/confirm")
    assert response.status_code == 501
