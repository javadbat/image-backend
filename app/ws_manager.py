"""WebSocket connection registry and safe send helper."""

import asyncio
import json
import logging
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger("video_backend.ws_manager")


class ConnectionManager:
    """Tracks live WebSocket clients and sends JSON messages to them."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.add(websocket)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)

    @property
    def count(self) -> int:
        return len(self._connections)

    @staticmethod
    async def send_json(websocket: WebSocket, message: dict[str, Any]) -> None:
        """Send a JSON message, logging (not raising) if the client left."""
        try:
            await websocket.send_text(json.dumps(message))
        except Exception as exc:
            logger.warning("send_json failed: %s", exc)


# Single application-wide connection registry.
manager = ConnectionManager()
