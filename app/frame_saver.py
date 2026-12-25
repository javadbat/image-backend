"""Saving decoded frames to disk as images (stream point 2).

Every selective frame sent over the ``process`` role is saved as a JPEG in
``config.FRAMES_DIR`` so the server keeps a visual record of what it processed.
"""

import logging
from pathlib import Path

import numpy as np
from PIL import Image

from . import config

logger = logging.getLogger("video_backend.frame_saver")


def save_frame_image(rgb: np.ndarray, frame_id: int) -> Path:
    """Save an RGB uint8 array as a JPEG and return its path.

    ``frame_id`` is the same per-connection counter reported in the
    ``frame_processed`` message, so files and replies can be correlated.
    """
    config.FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    path = config.FRAMES_DIR / f"frame_{frame_id:06d}.jpg"
    image = Image.fromarray(rgb, "RGB")
    image.save(path, format="JPEG", quality=config.FRAME_IMAGE_QUALITY)
    logger.debug("saved frame %s", path)
    return path
