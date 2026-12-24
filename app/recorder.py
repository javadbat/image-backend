"""Recording of decoded video frames to disk (stream point 1).

Uses PyAV (the ``av`` package, already a dependency of aiortc) to encode the
decoded frames into an MP4 file. The codec list falls back gracefully because
not every FFmpeg build ships libx264.
"""

import logging
import os
import time
from pathlib import Path

import av

from . import config

logger = logging.getLogger("video_backend.recorder")

# Codecs to try, in order. libx264 is the most compatible H.264 encoder; mpeg4
# is a widely available fallback that also muxes into MP4.
DEFAULT_CODECS = ["libx264", "h264", "mpeg4"]


def _codec_candidates() -> list[str]:
    """Return the codec list, honoring an optional RECORD_CODEC override."""
    override = os.environ.get("RECORD_CODEC")
    candidates = [override] if override else []
    candidates += [codec for codec in DEFAULT_CODECS if codec not in candidates]
    return candidates


class Recorder:
    """Encodes aiortc frames and muxes them into an MP4 file."""

    def __init__(self, output_path: Path, width: int, height: int) -> None:
        self.output_path = output_path
        self.width = width
        self.height = height
        self.frames = 0
        self.started_at = time.time()
        self.closed = False

        self.container = av.open(str(output_path), mode="w")

        # Try each codec until one is accepted by this FFmpeg build.
        self.stream = None
        last_error = None
        for codec in _codec_candidates():
            try:
                self.stream = self.container.add_stream(codec, rate=config.RECORD_FPS)
                self.codec = codec
                break
            except Exception as exc:  # codec not available
                last_error = exc

        if self.stream is None:
            self.container.close()
            raise RuntimeError(f"no usable MP4 codec in {_codec_candidates()}: {last_error}")

        self.stream.width = width
        self.stream.height = height
        self.stream.pix_fmt = "yuv420p"
        logger.info("recording to %s with codec=%s", output_path, self.codec)

    def add_frame(self, video_frame) -> None:
        """Convert one aiortc frame to an av frame, encode and mux it."""
        rgb = video_frame.to_ndarray(format="rgb24")
        av_frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
        # Frames carry no reliable timestamps here, so use a sequential PTS at
        # the configured frame rate.
        av_frame.pts = self.frames
        for packet in self.stream.encode(av_frame):
            self.container.mux(packet)
        self.frames += 1

    def finalize(self) -> dict:
        """Flush the encoder and close the file; safe to call repeatedly."""
        if self.closed:
            return self._summary()
        # Flush buffered packets and write the end-of-stream trailer so the file
        # is valid even if the client disconnected abruptly.
        for packet in self.stream.encode(None):
            self.container.mux(packet)
        self.container.close()
        self.closed = True
        logger.info("recording finalized: %s", self.output_path)
        return self._summary()

    def _summary(self) -> dict:
        return {
            "path": str(self.output_path),
            "frames": self.frames,
            "duration_s": round(time.time() - self.started_at, 3),
        }


def create_recorder(output_path: Path, width: int, height: int) -> Recorder:
    """Factory: build a Recorder, surfacing a clear error if no codec works."""
    return Recorder(output_path, width, height)
