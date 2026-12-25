"""WebRTC plumbing: one aiortc peer connection per stream point.

The backend implements two stream points, both signaled over the same WebSocket
and distinguished by a ``role`` field on every signaling message:

  * ``record``  — the raw camera stream is decoded and saved to disk (MP4).
  * ``process`` — the client sends only *selective* frames; each one is decoded,
                  its dominant color is computed and pushed back over the
                  WebSocket as ``frame_processed``.

Everything runs on the FastAPI/uvicorn event loop (the peer connections are
created inside the WebSocket handler), so no extra threads are required.
"""

import asyncio
import json
import logging
import time

from aiortc import (
    RTCConfiguration,
    RTCIceServer,
    RTCPeerConnection,
    RTCSessionDescription,
)
from aiortc.sdp import candidate_from_sdp
from fastapi import WebSocket, WebSocketDisconnect

from . import config
from .color import dominant_color_from_ndarray
from .frame_saver import save_frame_image
from .frame_store import frame_store
from .recorder import create_recorder
from .ws_manager import manager

logger = logging.getLogger("video_backend.webrtc")


def _make_peer_connection() -> RTCPeerConnection:
    """Create an aiortc peer connection using the configured ICE/STUN servers."""
    ice_servers = [RTCIceServer(urls=server["urls"]) for server in config.ICE_SERVERS]
    return RTCPeerConnection(configuration=RTCConfiguration(iceServers=ice_servers))


class StreamSession:
    """Holds all WebRTC state for one connected client."""

    def __init__(self, websocket: WebSocket) -> None:
        self.websocket = websocket
        self.pcs: dict[str, RTCPeerConnection] = {}  # role -> peer connection
        self.recording = False                       # record_start was issued
        self.record_ready = False                    # record stream is actually flowing
        self.recorder = None                         # Recorder (created lazily)
        self.recorder_path = None
        self.recording_started_at = None
        # ICE candidates can arrive before the remote description is set; queue
        # them per role and flush once setRemoteDescription completes.
        self._ice_queue: dict[str, list] = {"record": [], "process": []}

    async def close(self) -> None:
        """Close everything and finalize any in-progress recording.

        Called when the WebSocket disconnects, so a recording is never left
        truncated (the file gets a proper trailer and is saved).
        """
        if self.recorder is not None:
            try:
                summary = self.recorder.finalize()
                await manager.send_json(self.websocket, {"type": "recording_stopped", **summary})
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("failed to finalize recording: %s", exc)
            self.recorder = None
        self.recording = False
        for pc in self.pcs.values():
            try:
                await pc.close()
            except Exception:  # pragma: no cover
                pass
        self.pcs.clear()


async def handle_websocket(websocket: WebSocket) -> None:
    """Entry point called from the FastAPI ``/ws`` route."""
    session = StreamSession(websocket)
    await manager.connect(websocket)
    try:
        await _signaling_loop(session)
    except WebSocketDisconnect:
        # Client went away; the finally block finalizes any recording.
        pass
    finally:
        await session.close()
        await manager.disconnect(websocket)


async def _signaling_loop(session: StreamSession) -> None:
    """Receive and dispatch messages until the client disconnects."""
    while True:
        message = await session.websocket.receive()
        if message["type"] == "websocket.disconnect":
            return
        if message.get("text") is None:
            continue
        try:
            payload = json.loads(message["text"])
        except json.JSONDecodeError:
            await manager.send_json(session.websocket, {"type": "error", "detail": "invalid JSON"})
            continue
        await _dispatch(session, payload)


async def _dispatch(session: StreamSession, payload: dict) -> None:
    """Route one incoming message by its ``type`` or ``action``."""
    kind = payload.get("type") or payload.get("action")

    if kind == "ping":
        await manager.send_json(session.websocket, {"type": "pong", "ts": time.time()})
    elif kind == "stats":
        await manager.send_json(session.websocket, {"type": "stats", **frame_store.snapshot()})
    elif kind == "clear":
        frame_store.reset()
        await manager.send_json(session.websocket, {"type": "cleared"})
    elif kind == "record_start":
        await _start_recording(session)
    elif kind == "record_stop":
        await _stop_recording(session, notify=True)
    elif kind == "offer":
        await _handle_offer(session, payload)
    elif kind == "ice":
        await _handle_ice(session, payload)
    else:
        await manager.send_json(session.websocket, {"type": "error", "detail": f"unknown type: {kind}"})


def _get_or_create_peer_connection(session: StreamSession, role: str) -> RTCPeerConnection:
    """Return (or create) the peer connection for a role, wiring its handlers."""
    if role in session.pcs:
        return session.pcs[role]

    pc = _make_peer_connection()

    @pc.on("track")
    async def on_track(track):
        # Log so "track attached" is visible in the server console even if the
        # processing loop below exits immediately on an error.
        logger.info("track attached (role=%s, kind=%s)", role, track.kind)
        if role == "record":
            await _record_loop(session, track)
        else:
            await _process_loop(session, track)

    @pc.on("connectionstatechange")
    async def on_connection_state_change():
        # Log state transitions so media-phase failures are visible in the
        # server console ("connected" means ICE + DTLS both completed).
        logger.info(
            "connection state (role=%s): %s (ice=%s)",
            role, pc.connectionState, pc.iceConnectionState,
        )
        # Auto-finalize recording when the media connection goes away.
        if role == "record" and pc.connectionState in ("failed", "closed"):
            await _stop_recording(session, notify=False)

    session.pcs[role] = pc
    return pc


async def _handle_offer(session: StreamSession, payload: dict) -> None:
    """Handle an SDP offer for one of the two roles."""
    role = payload.get("role")
    if role not in ("record", "process"):
        await manager.send_json(
            session.websocket,
            {"type": "error", "detail": "role must be 'record' or 'process'"},
        )
        return

    pc = _get_or_create_peer_connection(session, role)
    logger.info("offer received (role=%s)", role)
    offer = RTCSessionDescription(sdp=payload["sdp"], type="offer")
    await pc.setRemoteDescription(offer)
    answer = await pc.createAnswer()
    # aiortc gathers all ICE candidates into the answer SDP (non-trickle ICE),
    # so the answer already carries the server's candidates to the browser.
    await pc.setLocalDescription(answer)
    logger.info("answer sent (role=%s)", role)
    await manager.send_json(session.websocket, {
        "type": "answer",
        "role": role,
        "sdp": pc.localDescription.sdp,
    })
    # Flush any ICE candidates that arrived while we were creating the answer.
    for candidate in session._ice_queue[role]:
        await pc.addIceCandidate(candidate)
    session._ice_queue[role].clear()


async def _handle_ice(session: StreamSession, payload: dict) -> None:
    """Handle a trickled ICE candidate from the browser."""
    role = payload.get("role")
    pc = session.pcs.get(role)
    if pc is None:
        return  # ignore ICE for a role we haven't negotiated yet

    candidate_text = payload.get("candidate")
    if not candidate_text:
        return

    # Browser candidates arrive as "candidate:..."; candidate_from_sdp parses
    # the part after the "candidate:" prefix.
    try:
        candidate = candidate_from_sdp(candidate_text.split(":", 1)[1])
    except (IndexError, ValueError) as exc:
        logger.warning("bad ICE candidate: %s (%s)", candidate_text, exc)
        return
    candidate.sdpMid = payload.get("sdpMid")
    candidate.sdpMLineIndex = payload.get("sdpMLineIndex")

    if pc.remoteDescription is None:
        session._ice_queue[role].append(candidate)
    else:
        await pc.addIceCandidate(candidate)


async def _start_recording(session: StreamSession) -> None:
    """Start saving the 'record' stream to disk (stream point 1)."""
    if session.pcs.get("record") is None:
        await manager.send_json(
            session.websocket,
            {"type": "error", "detail": "no 'record' stream; send a 'record' offer first"},
        )
        return
    if session.recording:
        await manager.send_json(session.websocket, {"type": "error", "detail": "already recording"})
        return
    if not session.record_ready:
        # The SDP handshake may be done, but no frame has arrived yet. The client
        # must wait for the "record_ready" message before calling record_start.
        await manager.send_json(
            session.websocket,
            {"type": "error", "detail": "record stream not ready yet; wait for 'record_ready'"},
        )
        return

    config.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    session.recorder_path = config.RECORDINGS_DIR / f"recording_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
    session.recording_started_at = time.time()
    session.recording = True
    await manager.send_json(session.websocket, {
        "type": "recording_started",
        "path": str(session.recorder_path),
        "started_at": session.recording_started_at,
    })


async def _stop_recording(session: StreamSession, notify: bool) -> None:
    """Finalize and save the current recording (idempotent)."""
    summary = None
    if session.recorder is not None:
        summary = session.recorder.finalize()
        session.recorder = None
    elif session.recording:
        # Recording was requested but no frames arrived yet.
        summary = {
            "path": str(session.recorder_path) if session.recorder_path else None,
            "frames": 0,
            "duration_s": 0.0,
        }
    session.recording = False
    if notify and summary:
        await manager.send_json(session.websocket, {"type": "recording_stopped", **summary})


async def _record_loop(session: StreamSession, track) -> None:
    """Decode frames from the 'record' track and write them to disk."""
    logger.info("record track attached")
    try:
        while True:
            frame = await track.recv()
            if frame is None:
                break
            if not session.record_ready:
                # First decoded frame = the media path is truly established.
                # Tell the client it is now safe to call record_start.
                session.record_ready = True
                await manager.send_json(session.websocket, {"type": "record_ready", "ts": time.time()})
                logger.info("record stream ready")
            if not session.recording:
                continue  # discard frames while not recording
            if session.recorder is None:
                # Lazily create the recorder now that we know the frame size.
                session.recorder = create_recorder(session.recorder_path, frame.width, frame.height)
                logger.info("recorder created: %sx%s", frame.width, frame.height)
            session.recorder.add_frame(frame)
            frame_store.on_frame_recorded()
    except Exception as exc:  # track ended or client went away
        logger.info("record track ended: %s", exc)
    finally:
        if session.recording:
            await _stop_recording(session, notify=False)


async def _process_loop(session: StreamSession, track) -> None:
    """Decode selective frames and push their dominant color to the client."""
    logger.info("process track attached")
    frames_received = 0
    try:
        while True:
            frame = await track.recv()
            if frame is None:
                break
            frames_received += 1
            if frames_received == 1:
                logger.info("process first frame received: %sx%s", frame.width, frame.height)
            # Decode once, then compute the color AND save the frame image.
            rgb = frame.to_ndarray(format="rgb24")
            color = dominant_color_from_ndarray(rgb)
            frame_id = frame_store.on_frame_processed(color)
            saved_path = save_frame_image(rgb, frame_id)
            await manager.send_json(session.websocket, {
                "type": "frame_processed",
                "frame_id": frame_id,
                "dominant_color": color,
                "saved_path": str(saved_path),
                "ts": time.time(),
            })
    except Exception as exc:
        logger.info("process track ended: %s", exc)
