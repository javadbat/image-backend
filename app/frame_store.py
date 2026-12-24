"""Thread-safe state shared across the HTTP routes, WebSocket and WebRTC paths.

Keeps counters and last-known values (stream point 2 processing + stream point 1
recording) so the REST endpoints and ``stats`` messages can report them.
"""

import threading
import time


class FrameStore:
    """Counts and last-known values for processed/recorded frames."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        """Clear all counters and last-known values."""
        with self._lock:
            self.processed_frames = 0          # selective frames processed
            self.recorded_frames = 0           # frames written to disk
            self.last_dominant_color = None    # [r, g, b] of the last frame
            self.started_at = time.time()

    def on_frame_processed(self, color: list[int]) -> int:
        """Record one processed frame; returns its 1-based ``frame_id``."""
        with self._lock:
            self.processed_frames += 1
            self.last_dominant_color = list(color)
            return self.processed_frames

    def on_frame_recorded(self) -> None:
        """Record one frame that was written to disk."""
        with self._lock:
            self.recorded_frames += 1

    def snapshot(self) -> dict:
        """Return a JSON-serializable snapshot of the current state."""
        with self._lock:
            return {
                "processed_frames": self.processed_frames,
                "recorded_frames": self.recorded_frames,
                "last_dominant_color": self.last_dominant_color,
                "has_frame": self.processed_frames > 0,
                "uptime_s": round(time.time() - self.started_at, 3),
            }


# Single application-wide instance.
frame_store = FrameStore()
