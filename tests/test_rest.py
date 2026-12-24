"""Tests for the REST endpoints and CORS headers."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "processed_frames" in body
    assert "recorded_frames" in body


def test_sample_post_echo():
    payload = {"hello": "world"}
    response = client.post("/sample", json=payload)
    assert response.status_code == 200
    assert response.json()["echo"] == payload


def test_cors_allows_any_origin():
    response = client.get("/health", headers={"Origin": "http://example.com"})
    assert response.status_code == 200
    # With allow_origins=["*"], the header must be "*".
    assert response.headers["access-control-allow-origin"] == "*"
