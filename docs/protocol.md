# Backend Connection Protocol — for a TypeScript client

This is the **standard connection guide** for connecting a custom TypeScript
client (browser or Node) to the Python backend. It covers the WebSocket control
protocol and the two WebRTC stream points.

## 1. Endpoints

| Endpoint | Protocol | Purpose |
|---|---|---|
| `/ws` | WebSocket | signaling + control + per-frame feedback (no video) |
| `/health` | HTTP GET | health/status |
| `/sample` | HTTP POST | sample echo |

**Transport split — read this first:**

- **Video frames** travel only over **WebRTC** (RTP/SRTP over UDP, direct
  browser ↔ backend). They never touch the WebSocket.
- **WebSocket** carries only the *metadata*: SDP offers/answers, ICE candidates,
  recording control (`record_start`/`record_stop`), health checks, and result
  messages such as `frame_processed`. The word "data" in this doc always means
  JSON control/feedback messages, **never** frame bytes.

CORS is disabled, so browser clients may connect from any origin.

> **The two roles are independent.** `record_start` / `record_stop` control only
> the `record` role (saving the camera to MP4). The `process` role has **no**
> start/stop — the server replies `frame_processed` for **every** selective frame
> it receives on the `process` track, regardless of whether recording is active.

## 2. WebSocket protocol

Connect to `ws://<host>:8000/ws`.

### 2.1 Client → Server

| Message | Example | Purpose |
|---|---|---|
| `ping` | `{"action":"ping"}` | health check → `pong` |
| `stats` | `{"action":"stats"}` | request counters |
| `clear` | `{"action":"clear"}` | reset counters |
| `record_start` | `{"action":"record_start"}` | start saving the `record` stream |
| `record_stop` | `{"action":"record_stop"}` | stop + finalize the recording |
| `offer` | `{"type":"offer","role":"record","sdp":"..."}` | SDP offer for one role |
| `ice` | `{"type":"ice","role":"record","candidate":"candidate:...","sdpMid":"0","sdpMLineIndex":0}` | trickled ICE candidate |

### 2.2 Server → Client

| Message | Example | Purpose |
|---|---|---|
| `pong` | `{"type":"pong","ts":...}` | health response |
| `stats` | `{"type":"stats","processed_frames":...,"recorded_frames":...,"last_dominant_color":...}` | counters |
| `answer` | `{"type":"answer","role":"record","sdp":"..."}` | SDP answer (contains all server ICE candidates) |
| `record_ready` | `{"type":"record_ready","ts":...}` | **the record stream is flowing — now safe to send `record_start`** |
| `recording_started` | `{"type":"recording_started","path":"recordings/....mp4","started_at":...}` | recording began |
| `recording_stopped` | `{"type":"recording_stopped","path":"...","frames":...,"duration_s":...}` | recording finalized |
| `frame_processed` | `{"type":"frame_processed","frame_id":12,"dominant_color":[210,80,15],"saved_path":"frames/frame_000012.jpg","ts":...}` | **result for one processed frame** |
| `error` | `{"type":"error","detail":"..."}` | protocol error |

> The server uses **non-trickle ICE**: all of its candidates are already embedded
> in the `answer` SDP, so it never sends separate `ice` messages.

`frame_processed` is the **2-way proof**: it is emitted for every selective frame
you send over the `process` stream and carries that frame's dominant color.
`frame_id` is a per-connection counter you can use to correlate, and
`saved_path` is the JPEG file where the server also saved that frame
(`frames/frame_<id>.jpg`).

## 3. Stream point 1 — `role: "record"` (save the camera)

The raw camera stream is sent **over WebRTC**; the server decodes and saves it to
`recordings/*.mp4`. The WebSocket below only exchanges the SDP offer/answer and ICE
— the media itself goes peer-to-peer over UDP.

```ts
const ws = new WebSocket("ws://localhost:8000/ws");

const pc = new RTCPeerConnection();
const stream = await navigator.mediaDevices.getUserMedia({ video: true });
pc.addTrack(stream.getVideoTracks()[0]);

pc.onicecandidate = (ev) => {
  if (ev.candidate) {
    ws.send(JSON.stringify({
      type: "ice",
      role: "record",
      candidate: ev.candidate.candidate,
      sdpMid: ev.candidate.sdpMid,
      sdpMLineIndex: ev.candidate.sdpMLineIndex,
    }));
  }
};

const offer = await pc.createOffer();
await pc.setLocalDescription(offer);
ws.send(JSON.stringify({ type: "offer", role: "record", sdp: offer.sdp }));

ws.onmessage = async (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.type === "answer" && msg.role === "record") {
    await pc.setRemoteDescription(new RTCSessionDescription({ type: "answer", sdp: msg.sdp }));
  } else if (msg.type === "ice" && msg.role === "record") {
    await pc.addIceCandidate({ candidate: msg.candidate, sdpMid: msg.sdpMid, sdpMLineIndex: msg.sdpMLineIndex });
  } else if (msg.type === "record_ready") {
    // The server's first decoded frame arrived: the media path is established.
    // ONLY NOW is it safe to start recording.
    ws.send(JSON.stringify({ action: "record_start" }));
  } else if (msg.type === "recording_started") {
    console.log("recording ->", msg.path);
  } else if (msg.type === "recording_stopped") {
    console.log("saved ->", msg.path, msg.frames, "frames");
  }
};

// Stop saving whenever you're done:
// ws.send(JSON.stringify({ action: "record_stop" }));
// If you just close the WebSocket (or the PC dies), the server auto-finalizes
// and saves the file so it is never truncated.
```

## 4. Stream point 2 — `role: "process"` (send selective frames)

Your client gets `VideoFrame`s (WebCodecs), filters them, and sends **only the
selected** ones over **WebRTC** using a `MediaStreamTrackGenerator` as the source
track (the frames travel as RTP media, not over the WebSocket).

```ts
const pc = new RTCPeerConnection();
const generator = new MediaStreamTrackGenerator({ kind: "video" });
pc.addTrack(generator);
const writer = generator.writable.getWriter();

pc.onicecandidate = (ev) => {
  if (ev.candidate) {
    ws.send(JSON.stringify({
      type: "ice", role: "process",
      candidate: ev.candidate.candidate,
      sdpMid: ev.candidate.sdpMid,
      sdpMLineIndex: ev.candidate.sdpMLineIndex,
    }));
  }
};

const offer = await pc.createOffer();
await pc.setLocalDescription(offer);
ws.send(JSON.stringify({ type: "offer", role: "process", sdp: offer.sdp }));

// ... handle answer/ice as above, filtered by msg.role === "process" ...

ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.type === "frame_processed") {
    console.log("frame", msg.frame_id, "dominant color", msg.dominant_color, "saved", msg.saved_path);
  }
};

// In your filter loop, enqueue ONLY selected frames:
function onFrame(frame: VideoFrame) {
  if (shouldKeep(frame)) {            // <-- your filter
    await writer.write(frame);        // enqueue the selected frame
  }
  frame.close();                      // always close VideoFrames you own
}
```

> `MediaStreamTrackGenerator` is Chromium-based (Chrome/Edge). If your target
> browser lacks it, fall back to drawing the selected `VideoFrame` onto a canvas
> and adding `canvas.captureStream().getVideoTracks()[0]` instead.

## 5. Rules & gotchas

1. Keep a **separate `RTCPeerConnection` per role**; tag every signaling message
   with the matching `role` (`"record"` or `"process"`).
2. `getUserMedia` requires a **secure context** — use `localhost` or HTTPS.
3. Send ICE candidates as they fire (the *client* side is trickle ICE). The
   server queues any that arrive before the SDP answer, so order is not fatal.
   The *server* side is non-trickle: its candidates arrive inside the `answer`
   SDP, so you won't receive `ice` messages from the server.
4. The `candidate` field is the full browser string (`"candidate:... <typ host>"`),
   i.e. exactly `ev.candidate.candidate`.
5. **Wait for `record_ready` before `record_start`.** `record_start` before the
   `record` offer exists, or before the first frame arrives, returns an `error`
   (`"no 'record' stream…"` / `"record stream not ready yet; wait for 'record_ready'"`).
   `record_ready` is the server's signal that media is actually flowing.
6. If you close the WebSocket, the server closes both peer connections and
   finalizes any recording in progress.

## 6. Manual smoke test (no browser needed)

```powershell
uv run python client\ws_client.py ping stats --listen 5
uv run python client\rest_client.py
```
