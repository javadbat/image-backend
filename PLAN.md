# Video Frame Streaming Backend — Implementation Plan

> Status: **PLAN ONLY** — implementation happens in the next step.
> Last updated: 2026-12-24

---

## 1. Requirements (revised, agreed)

1. **WebSocket** is the *signaling / control / feedback* channel — it is **2-way**, but it does **not**
   carry video frames.
2. **Two stream points**, both carried over **WebRTC** (server side: `aiortc`):
   - **Stream point 1 — record:** stream webcam/camera **directly** to the server
     and **save it** (record to disk).
   - **Stream point 2 — process:** the client receives `VideoFrame`s (WebCodecs),
     **filters** them, and sends only the **selective** frames to the server.
3. The WebSocket must be genuinely 2-way:
   - Health check: `ping` → `pong`.
   - **Per-frame response**: for every selective frame the server processes, it
     sends back something clearly *about that frame* — for the test we use the
     frame's **dominant color**.
4. A **sample HTTP REST client** with one **GET** and one **POST**.
5. **CORS is disabled** on the backend (allow every origin).
6. Code must be commented; a `README.md` explains run / test / debug.
7. The user **already has their TS client**: the deliverable includes a **standard
   connection guide** (`docs/protocol.md`) so their client can plug in.

---

## 2. Architecture

```
 Browser (client)                                       Python backend (FastAPI + aiortc)
 ┌─────────────────────────────────────┐                ┌───────────────────────────────────────────┐
 │ getUserMedia → WebRTC track #1     │  WebRTC media  │  aiortc PC (role="record")                │
 │  (full webcam stream) ─────────────┼───────────────►│    └─ decode → SAVE to disk (MP4)         │
 │                                     │   (SRTP/UDP)   │                                           │
 │ VideoFrame filter → generator       │  WebRTC media  │  aiortc PC (role="process")               │
 │  track #2 (selective frames) ───────┼───────────────►│    └─ decode → dominant color             │
 │                                     │   (SRTP/UDP)   │                                           │
 │ WebSocket (signaling + control) ────┼───────────────►│  /ws       WebSocket (2-way)              │
 │ REST: GET /health, POST /sample ────┼───────────────►│  /health, /sample                        │
 └─────────────────────────────────────┘                └───────────────────────────────────────────┘
```

**Two stream points = two WebRTC roles**, both signaling over the **same** WebSocket:

- **`role: "record"`** — the raw camera track. The server decodes and **saves** it.
  Recording is controlled by `record_start` / `record_stop` and is **auto-finalized
  when the connection closes** (never left truncated).
- **`role: "process"`** — the client-side **filtered** frames (only selected
  `VideoFrame`s are enqueued). The server runs **sample processing** (dominant
  color) and pushes `frame_processed` over the WebSocket.
- **Control/data plane** → WebSocket (`/ws`): signaling, health pings, recording
  control, and per-frame `frame_processed` feedback.
- **Data plane** → WebRTC media: the actual frames (RTP/SRTP over UDP), decoded by
  `aiortc`.

---

## 3. Tech stack & dependencies

| Component | Choice | Notes |
|---|---|---|
| Web framework | **FastAPI** | async, native WebSocket support |
| ASGI server | **uvicorn[standard]** | `--reload` for dev |
| WebRTC | **aiortc** | server-side peer connection, decodes frames (depends on PyAV/`av`) |
| Recording | **PyAV (`av`)** | MP4/H.264 muxing of decoded frames |
| Image processing | **Pillow** | dominant color (downscale + histogram) |
| Numeric processing | **numpy** | frame → RGB conversion (ships with aiortc) |
| WebSocket client | **websockets** | Python-side signaling/test client |
| Tests | **pytest + httpx** | FastAPI `TestClient` |
| Browser demo | vanilla JS (`getUserMedia`, `RTCPeerConnection`, `MediaStreamTrackGenerator`) | reference only — you bring your own TS client |

### Python version risk (important)
`aiortc` depends on **PyAV (`av`)** and **`pylibsrtp`**, which ship prebuilt wheels
only for Python versions they have released wheels for. If the target interpreter
has no wheel (e.g. a very new Python), `pip install aiortc` would try a source build
and may fail.

**Mitigation:** prefer a Python version with published `av` wheels (3.11–3.13 are
safe bets). We verify in the implementation step and pin accordingly.

---

## 4. Communication channels

### 4.1 WebSocket `/ws` — signaling, control & feedback (2-way)

Used for (a) WebRTC signaling for both roles, (b) health checks, (c) recording
control, (d) per-frame feedback.

**Client → Server messages**

| `type` / `action` | Payload | Purpose |
|---|---|---|
| `ping` | `{}` | health check → server answers `pong` |
| `stats` | `{}` | request current counters |
| `clear` | `{}` | reset counters / clear last frame |
| `offer` | `{"type":"offer","role":"record"\|"process","sdp":"..."}` | WebRTC offer for one stream point |
| `ice` | `{"type":"ice","role":"...","candidate":"...","sdpMid":"...","sdpMLineIndex":0}` | WebRTC ICE candidate |
| `record_start` | `{}` | start saving the `record` stream |
| `record_stop` | `{}` | stop + finalize the recording |

**Server → Client messages**

| `type` | Payload | Purpose |
|---|---|---|
| `pong` | `{"ts": ...}` | health response |
| `stats` | `{"frame_count":..., "recorded_frames":..., "last_dominant_color":..., "uptime":...}` | counters |
| `answer` | `{"type":"answer","role":"...","sdp":"..."}` | WebRTC answer (contains all server ICE candidates) |
| `record_ready` | `{"type":"record_ready","ts":...}` | record stream is flowing — safe to `record_start` |
| `recording_started` | `{"path":"...","started_at":...}` | recording began |
| `recording_stopped` | `{"path":"...","frames":...,"duration_s":...}` | recording finalized |
| `frame_processed` | `{"type":"frame_processed","frame_id":...,"dominant_color":[r,g,b],"ts":...}` | **the per-frame response** |
| `error` | `{"detail":"..."}` | any protocol error |

> `frame_processed` is the key message: it is emitted for **every** processed
> selective frame and carries that frame's dominant color, proving the round-trip
> is frame-specific (`frame_id` lets the client correlate).

### 4.2 WebRTC — two stream points (`role` discriminator)

One WebSocket carries signaling for **two independent `aiortc` peer connections**,
distinguished by a `role` field on every signaling message.

**`role: "record"` — stream point 1 (save the camera)**
- Client: `getUserMedia({video:true})` → `pc.addTrack(videoTrack)`.
- Server: `on("track")` → decode each frame and, while recording is active, write
  it to disk (MP4/H.264 via PyAV; fallback to raw frames if no H.264 encoder).
- Control: `record_start` / `record_stop` over WS. **On disconnect (WS close, ICE
  failure, or peer close) the server auto-finalizes and saves the file**, so it is
  never left truncated.
- Output: `recordings/<timestamp>.mp4`.

**`role: "process"` — stream point 2 (selective frames)**
- Client: `VideoFrame`s from WebCodecs are filtered; only selected frames are
  written to a `MediaStreamTrackGenerator` (`kind:"video"`) added to the PC.
  - Fallback if the browser lacks `MediaStreamTrackGenerator`: draw the selected
    frame to a canvas and send `canvas.captureStream()`.
- Server: `on("track")` → decode each frame → **dominant color** → push
  `frame_processed` over WS.
- Each processed frame increments a per-connection `frame_id`, so the client can
  correlate each `frame_processed` with the frame it sent.

### 4.3 REST endpoints

| Method | Path | Purpose | Returns |
|---|---|---|---|
| `GET` | `/health` | health check + status | `{status, uptime, frame_count, recorded_frames, last_dominant_color, connections}` |
| `POST` | `/sample` | sample echo endpoint (demonstrates send+receive) | `{echo: <body>, received_at, server}` |

> The sample REST client uses `GET /health` and `POST /sample`.

---

## 5. Signaling + data flow (step by step)

1. Client opens `wss://…/ws` (or `ws://localhost:8000/ws`).
2. **record role:** `getUserMedia` → `pcRecord.addTrack(videoTrack)` → `createOffer`
   → send `{"type":"offer","role":"record","sdp":…}`.
   **process role:** create `MediaStreamTrackGenerator` → `pcProcess.addTrack(gen)`
   → `createOffer` → send `{"type":"offer","role":"process","sdp":…}`.
3. Server creates/updates the matching `aiortc.RTCPeerConnection`, sets the remote
   description, and replies `{"type":"answer","role":…,"sdp":…}`.
4. Both sides exchange `{"type":"ice","role":…,…}` until the connection is
   established.
5. Client sends `{"action":"record_start"}` → server replies `recording_started`
   and begins writing decoded frames to disk.
6. Client's filter loop writes only selected `VideoFrame`s to the generator track.
7. Server processes each selective frame → pushes `frame_processed` with the
   dominant color.
8. Client sends `{"action":"record_stop"}` (or simply disconnects) → server
   finalizes and saves the recording, replying `recording_stopped` (when
   `record_stop` was explicit).

---

## 6. Dominant color computation (`app/color.py`)

- Input: RGB image (numpy array / Pillow `Image`) from a decoded `VideoFrame`.
- Algorithm: downscale to small size, then take the most common color from a
  histogram (Pillow `Image.resize` + `getcolors` / `quantize`).
- Return: `[r, g, b]` ints.
- Deterministic and cheap enough to run per frame at webcam rates.

---

## 6b. Client integration guide (for the existing TS client)

> This is the "standard doc how to connect". Full reference lives in
> `docs/protocol.md` (created in the implementation step). Summary:

**1. WebSocket (control)** — connect to `ws://<host>:8000/ws`.

**2. Stream point 1 — record the camera:**
```ts
const pc = new RTCPeerConnection();
const stream = await navigator.mediaDevices.getUserMedia({ video: true });
pc.addTrack(stream.getVideoTracks()[0]);
const offer = await pc.createOffer();
await pc.setLocalDescription(offer);
ws.send(JSON.stringify({ type: "offer", role: "record", sdp: offer.sdp }));
// on answer:  pc.setRemoteDescription(new RTCSessionDescription({ type: "answer", sdp }))
// on ICE:     ws ↔ pc.addIceCandidate(...)
ws.send(JSON.stringify({ action: "record_start" }));
// ...
ws.send(JSON.stringify({ action: "record_stop" })); // or just disconnect → server finalizes
```

**3. Stream point 2 — send selective frames:**
```ts
const pc = new RTCPeerConnection();
const gen = new MediaStreamTrackGenerator({ kind: "video" }); // TS: VideoTrackGenerator
pc.addTrack(gen);
const writer = gen.writable.getWriter();
// … signal offer/answer/ICE with role: "process" …
// filter loop:
const selected: VideoFrame = filter(frame);
await writer.write(selected); // enqueue ONLY selected frames
selected.close();
```

**4. Read results over the WebSocket:**
```ts
ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.type === "frame_processed") console.log(msg.frame_id, msg.dominant_color);
  if (msg.type === "recording_stopped") console.log("saved:", msg.path);
};
```

**Key rules for the TS client:**
- Every signaling message carries `role: "record" | "process"`; keep a **separate
  `RTCPeerConnection` per role**.
- `MediaStreamTrackGenerator` requires Chromium (Chrome/Edge); fallback = draw the
  selected `VideoFrame` to a canvas and use `canvas.captureStream()`.
- `getUserMedia` requires a **secure context** (`localhost` or HTTPS).
- Send ICE candidates as they fire; queue them until `setRemoteDescription` is done.

---

## 7. Project structure

```
image-backend/
├── app/
│   ├── __init__.py
│   ├── main.py            # FastAPI app, CORS disabled, REST routes, /ws route
│   ├── config.py          # host, port, CORS, frame limits, throttle, STUN, recordings dir
│   ├── color.py           # dominant color from a decoded frame (numpy/Pillow)
│   ├── frame_store.py     # thread-safe counters + last frame + last color
│   ├── ws_manager.py      # WS connection registry + send helpers
│   ├── webrtc.py          # aiortc peer-connection factory + role wiring
│   └── recorder.py        # MP4/H.264 recording (PyAV) with auto-finalize
├── client/
│   ├── index.html         # browser demo (record + selective frames + WS)
│   ├── ws_client.py       # Python WS client (ping, stats, record control, frame_processed)
│   └── rest_client.py     # sample REST client (GET /health, POST /sample)
├── docs/
│   └── protocol.md        # STANDARD CONNECTION GUIDE for the existing TS client
├── tests/
│   ├── test_rest.py       # GET /health, POST /sample, CORS headers
│   ├── test_ws.py         # ping/pong, stats, clear, record_start/stop
│   └── test_color.py      # dominant color of known solid-color images
├── requirements.txt
├── README.md              # run / test / debug
├── .vscode/launch.json    # debugpy configs for backend + clients
└── PLAN.md                # this file
```

---

## 8. Implementation steps (next step)

1. Scaffold `app/` config + FastAPI with CORS disabled.
2. REST endpoints (`/health`, `/sample`) + sample REST client.
3. WebSocket endpoint: `ping/pong`, `stats`, `clear`, `record_start/stop` + WS client.
4. Dominant color module + tests.
5. WebRTC: `aiortc` peer connections per `role`; `record` → recorder (PyAV) with
   auto-finalize on disconnect; `process` → color → `frame_processed`.
6. Browser demo (`index.html`) exercising both roles.
7. `docs/protocol.md` — the standard connection guide for the existing TS client.
8. README (run/test/debug) + `.vscode/launch.json`.
9. Verify: pytest green + manual browser E2E (record a clip, see `frame_processed`).

---

## 9. Testing plan

- **Unit:** `test_color.py` — solid-color images return the expected `[r,g,b]`.
- **REST:** `test_rest.py` — status codes, `POST /sample` echo, CORS
  `access-control-allow-origin: *`.
- **WebSocket:** `test_ws.py` — `ping`→`pong`, `stats`, `clear`, `record_start` →
  `recording_started`, `record_stop` → `recording_stopped`.
- **Recording:** recorder produces a valid file header/trailer on start→stop **and**
  on forced disconnect (auto-finalize path).
- **WebRTC E2E (manual):** browser demo → record a short clip to `recordings/*.mp4`
  and watch `frame_processed` change as the camera moves. (Full automated WebRTC
  E2E is a stretch goal: aiortc↔aiortc headless test.)

---

## 10. Debugging plan

- `uvicorn app.main:app --reload` for hot reload.
- `GET /health` with `curl` / browser.
- VS Code `debugpy` launch configs for backend, WS client, REST client.
- Browser: Chrome DevTools → Console for WS messages, `chrome://webrtc-internals`
  for ICE/DTLS/RTCP diagnostics.
- Python WS client prints every `frame_processed` message it receives.
- Inspect `recordings/*.mp4` after recording to verify the file is valid.

---

## 11. Risks & mitigations

| Risk | Mitigation |
|---|---|
| `aiortc`/PyAV no wheel for the installed Python | pin Python with published wheels (3.11–3.13); verify first |
| WebRTC needs a secure context for `getUserMedia` | use `localhost` (treated secure) or HTTPS |
| `MediaStreamTrackGenerator` browser support | Chromium-based only (Safari recent, Firefox flag) — document canvas `captureStream` fallback |
| No H.264 encoder in PyAV | fallback to raw frame files, or install FFmpeg/libx264 |
| Recording left truncated on crash/disconnect | auto-finalize on connection close + explicit `record_stop` |
| NAT traversal for remote browsers | configure `STUN_URL` (off by default for fast local use); TURN if needed |
| High CPU decoding all frames | configurable processing throttle (every N frames / downscale) |
| ICE race conditions in signaling | serialize offer/answer and queue ICE candidates until remote description set |

---

## 12. Decisions made

- Video transport: **WebRTC (`aiortc`)**, two roles: `record` and `process`.
- Stream point 1: record raw camera → save to disk; **finalize on disconnect**.
- Stream point 2: client filters `VideoFrame`s, sends **selective** frames over a
  second WebRTC track; server processes → `frame_processed` (dominant color) over WS.
- Frame source: **browser webcam** (user's own TS client does the filtering).
- WebSocket = signaling + control + per-frame `frame_processed`.
- REST: `GET /health` + `POST /sample`.
- Deliverable includes `docs/protocol.md` — the standard connection guide for the
  existing TS client.
- CORS disabled.
