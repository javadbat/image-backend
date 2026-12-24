"""FastAPI application entry point.

Wire-up:
  * CORS middleware (cross-origin policy disabled),
  * REST endpoints (``/health``, ``/sample``),
  * the ``/ws`` WebSocket endpoint (signaling + control + per-frame feedback).
"""

import logging

from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware


def _configure_logging() -> None:
    """Attach a console handler to the ``video_backend`` logger.

    Uvicorn configures its own loggers; this makes our application logs visible
    in the same console without interfering with them.
    """
    logger = logging.getLogger("video_backend")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


_configure_logging()

from . import config
from .frame_store import frame_store
from .webrtc import handle_websocket
from .ws_manager import manager

app = FastAPI(
    title="Video Frame Streaming Backend",
    description=(
        "Receives video frames over WebRTC: a 'record' stream that is saved to "
        "disk and a 'process' stream of selective frames whose dominant color is "
        "returned over WebSocket."
    ),
    version="0.1.0",
)

# --- Disable CORS ------------------------------------------------------------
# Allow every origin, method and header so any web page can call this backend.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOW_ORIGINS,
    allow_credentials=config.ALLOW_CREDENTIALS,
    allow_methods=config.ALLOW_METHODS,
    allow_headers=config.ALLOW_HEADERS,
)


@app.get("/")
async def root():
    """Simple landing payload so a browser hit on ``/`` shows something useful."""
    return {
        "service": "video-frame-backend",
        "websocket": "/ws",
        "health": "/health",
        "docs": "/docs",
    }


@app.get("/health")
async def health():
    """Health check + live counters (used by the sample REST client)."""
    return {"status": "ok", "connections": manager.count, **frame_store.snapshot()}


@app.post("/sample")
async def sample(request: Request):
    """Sample POST endpoint: echoes back whatever JSON the client sent."""
    try:
        body = await request.json()
    except Exception:
        body = None
    return {"echo": body, "server": "video-frame-backend", "ok": True}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket entry point: signaling + control + per-frame feedback."""
    await websocket.accept()
    await handle_websocket(websocket)
