"""Tests for the 2-way WebSocket control protocol."""

from fastapi.testclient import TestClient

from app.frame_store import frame_store
from app.main import app

client = TestClient(app)


def test_ping_pong():
    with client.websocket_connect("/ws") as ws:
        ws.send_text('{"action":"ping"}')
        message = ws.receive_json()
        assert message["type"] == "pong"
        assert "ts" in message


def test_stats_and_clear():
    frame_store.on_frame_processed([1, 2, 3])  # seed some state
    with client.websocket_connect("/ws") as ws:
        ws.send_text('{"action":"stats"}')
        stats = ws.receive_json()
        assert stats["type"] == "stats"
        assert stats["processed_frames"] == 1

        ws.send_text('{"action":"clear"}')
        cleared = ws.receive_json()
        assert cleared["type"] == "cleared"

        ws.send_text('{"action":"stats"}')
        stats = ws.receive_json()
        assert stats["processed_frames"] == 0


def test_unknown_action_returns_error():
    with client.websocket_connect("/ws") as ws:
        ws.send_text('{"action":"nope"}')
        message = ws.receive_json()
        assert message["type"] == "error"


def test_invalid_json_returns_error():
    with client.websocket_connect("/ws") as ws:
        ws.send_text("not-json")
        message = ws.receive_json()
        assert message["type"] == "error"


def test_record_start_without_stream_errors():
    # Starting a recording before any 'record' offer should fail clearly.
    with client.websocket_connect("/ws") as ws:
        ws.send_text('{"action":"record_start"}')
        message = ws.receive_json()
        assert message["type"] == "error"
        assert "record" in message["detail"].lower()


def test_frame_store_processed_counter():
    frame_store.reset()
    frame_id = frame_store.on_frame_processed([10, 20, 30])
    assert frame_id == 1
    snapshot = frame_store.snapshot()
    assert snapshot["processed_frames"] == 1
    assert snapshot["last_dominant_color"] == [10, 20, 30]
