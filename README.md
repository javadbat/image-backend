# Video Frame Streaming Backend

A Python (FastAPI + aiortc) backend that receives video over **WebRTC** and uses a
**WebSocket** only for signaling, control and results — it never carries video.
CORS is disabled.

## What it does

Two stream points, both carried over **WebRTC** and negotiated over the same
WebSocket (`/ws`):

| Stream point | Role | Client → server | Server does |
|---|---|---|---|
| 1 — record | `record` | raw webcam stream (WebRTC) | decode → **save to `recordings/*.mp4`** |
| 2 — process | `process` | only *selective* frames via WebRTC (client filters `VideoFrame`s) | decode → **dominant color** + **save JPEG to `frames/`** → push `frame_processed` over WS |

The WebSocket is genuinely 2-way, but it only carries **signaling + control +
results** (health checks `ping`/`pong`, recording control, and the per-frame
`frame_processed` feedback). **Video frames always travel over WebRTC (SRTP/UDP),
never over the WebSocket.**

> **Connecting your own TS client?** See [docs/protocol.md](docs/protocol.md).

## Architecture

```
 Browser / TS client                              Python backend (FastAPI + aiortc)
 ┌──────────────────────────┐                     ┌──────────────────────────────────┐
 │ getUserMedia ──► PC#1 ───┼── WebRTC (record) ─►│ decode → SAVE recordings/*.mp4   │
 │ VideoFrame filter        │                     │                                  │
 │   ──► generator ──► PC#2 ┼── WebRTC (process) ─►│ decode → dominant color + save JPEG│
 │                          │                     │                                  │
 │ WebSocket (signaling) ───┼─────────────────────►│ /ws  (2-way: ping/pong, results)│
 │ REST GET/POST ───────────┼─────────────────────►│ /health, /sample                │
 └──────────────────────────┘                     └──────────────────────────────────┘
```

 **Transport split (important):**
 - **Video frames** → WebRTC only (RTP/SRTP over UDP, direct browser ↔ backend).
 - **WebSocket** → only SDP offers/answers, ICE, recording control, and result
   messages (`frame_processed`). No frame data.

## Requirements

- [**uv**](https://docs.astral.sh/uv/) — the project is configured in
  [pyproject.toml](pyproject.toml) and pins Python **3.12** via
  [.python-version](.python-version). `uv` installs Python and dependencies
  automatically.
- `aiortc`/PyAV wheels are available for Python 3.12–3.14, hence
  `requires-python = ">=3.12,<3.15"`.

## Setup

```powershell
# Installs the pinned Python (if needed) and all dependencies into .venv
uv sync
```

That's it — no manual venv or `pip install` required. If you prefer pip, a
compatible [requirements.txt](requirements.txt) is also provided.

## Run

```powershell
uv run python run.py
# or, without the reloader wrapper:
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

The server is then available at:

- `http://localhost:8000/` — landing payload
- `http://localhost:8000/health` — health + counters
- `http://localhost:8000/sample` — sample POST echo
- `http://localhost:8000/docs` — interactive OpenAPI docs (FastAPI Swagger UI)
- `ws://localhost:8000/ws` — WebSocket endpoint

## Test

```powershell
uv run pytest
```

The suite covers:

- **REST** — `/health`, `/sample` echo, CORS header (`access-control-allow-origin: *`).
- **WebSocket** — `ping`/`pong`, `stats`, `clear`, error handling, and
  `record_start` without a stream.
- **Dominant color** — solid-color and majority-color cases.

## Verify the control channel manually

Terminal 1 — start the server. Terminal 2:

```powershell
# REST (one GET + one POST)
uv run python client\rest_client.py

# WebSocket (ping/stats + listen for pushes)
uv run python client\ws_client.py ping stats --listen 5
```

## End-to-end check with a real browser

The browser does the WebRTC work. Minimal JS (full guide in
[docs/protocol.md](docs/protocol.md)):

1. Open `ws://localhost:8000/ws`.
2. Send `{"type":"offer","role":"record","sdp":…}` for the camera stream and
   `{"type":"offer","role":"process","sdp":…}` for your filtered track
   (`MediaStreamTrackGenerator`).
3. Exchange `ice` messages until connected.
4. Wait for `{"type":"record_ready"}` — then send `{"action":"record_start"}` →
   the server writes `recordings/*.mp4`.
5. Watch `{"type":"frame_processed","frame_id":…,"dominant_color":[…],…}` messages
   arrive for every selective frame you enqueue.
6. Send `{"action":"record_stop"}` (or just disconnect) → the server finalizes and
   saves the recording.

## Debug

- **Hot reload:** `uv run python run.py` (or `--reload`) restarts on file changes.
- **VS Code:** use the launch configs in [.vscode/launch.json](.vscode/launch.json)
  (Backend, WS client, REST client, pytest).
- **Browser:** Chrome DevTools → Console for WS messages; `chrome://webrtc-internals`
  for ICE/DTLS/RTCP diagnostics.
- **Logging:** server logs each `record`/`process` track attach/detach.
- **Recording output:** inspect `recordings/*.mp4` after a session — the file is
  finalized (valid trailer) even if the client disconnects abruptly.
- **Processed frames:** every selective frame is also saved as a JPEG in
  `frames/frame_<id>.jpg` (the `frame_processed` reply reports `saved_path`).

## Configuration

All settings are in [app/config.py](app/config.py), overridable via environment
variables:

| Variable | Default | Meaning |
|---|---|---|
| `HOST` / `PORT` | `0.0.0.0` / `8000` | bind address / port |
| `RECORDINGS_DIR` | `recordings` | where MP4 files are saved |
| `RECORD_FPS` | `30` | assumed frame rate for the MP4 |
| `RECORD_CODEC` | *(auto)* | preferred codec (`libx264`/`h264`/`mpeg4` fallback) |
| `FRAMES_DIR` | `frames` | where processed-frame JPEGs are saved |
| `FRAME_IMAGE_QUALITY` | `90` | JPEG quality for saved frames (1–100) |
| `STUN_URL` | *(empty = off)* | STUN server for ICE (set it for clients behind NAT) |

## Project layout

```
app/
  main.py        FastAPI app, CORS disabled, REST routes, /ws route
  config.py      settings
  color.py       dominant-color computation
  frame_store.py thread-safe counters + last values
  ws_manager.py  WebSocket registry + send helper
  webrtc.py      aiortc peer connections + track handling
  recorder.py    MP4 recording (PyAV) with auto-finalize
  frame_saver.py save processed frames as JPEG images
client/
  ws_client.py   manual WebSocket control client
  rest_client.py sample REST client (GET + POST)
docs/
  protocol.md    connection guide for a TypeScript client
tests/           pytest suite
pyproject.toml   uv project config + dependencies
uv.lock          locked dependency resolution (uv)
.python-version  pins Python 3.12 for uv
requirements.txt pip-compatible dependency list
```

## Notes / limitations

- Recording encodes on the event loop (fine for a demo); move to a thread pool for
  heavy multi-stream use.
- MP4 frame rate is fixed at `RECORD_FPS` (frames carry no reliable timestamps here).
- `MediaStreamTrackGenerator` (used by the *client*) is Chromium-based; see the
  canvas fallback in [docs/protocol.md](docs/protocol.md).
