"""Dominant-color extraction from decoded video frames.

Used by stream point 2: every selective frame the client sends is decoded and
its dominant color is computed, then returned to the client over the WebSocket.
"""

import numpy as np
from PIL import Image

from . import config


def dominant_color_from_ndarray(frame: np.ndarray) -> list[int]:
    """Return the dominant ``[r, g, b]`` color of an RGB uint8 array (H x W x 3).

    Steps:
      1. Wrap the array in a Pillow image and downscale it (cheap histogram).
      2. Quantize to a small palette so similar colors collapse into buckets.
      3. Pick the bucket with the highest pixel count.
    """
    img = Image.fromarray(frame, "RGB").resize(config.COLOR_SAMPLE_SIZE)

    # Reduce to at most 32 representative colors; getcolors() then returns a
    # list of (count, color) pairs, with the most frequent color first.
    quantized = img.quantize(colors=32).convert("RGB")
    counts = quantized.getcolors(maxcolors=32)

    if not counts:
        # Empty image edge case: fall back to the top-left pixel.
        return list(img.getpixel((0, 0)))

    _, color = max(counts, key=lambda item: item[0])
    return list(color)


def dominant_color_from_video_frame(video_frame) -> list[int]:
    """Adapter: convert an aiortc ``VideoFrame`` to ``[r, g, b]``."""
    # aiortc frames arrive as YUV planes; to_ndarray("rgb24") converts to RGB.
    rgb = video_frame.to_ndarray(format="rgb24")
    return dominant_color_from_ndarray(rgb)
