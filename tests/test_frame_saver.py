"""Tests for saving processed frames as JPEG images."""

import numpy as np
from PIL import Image

from app import config
from app.frame_saver import save_frame_image


def test_save_frame_image_writes_jpeg(tmp_path, monkeypatch):
    # Isolate the output directory so the test doesn't write into the repo.
    monkeypatch.setattr(config, "FRAMES_DIR", tmp_path)

    rgb = np.full((32, 32, 3), (255, 0, 0), dtype=np.uint8)
    path = save_frame_image(rgb, frame_id=7)

    assert path == tmp_path / "frame_000007.jpg"
    assert path.exists()

    # The file must be a real, decodable JPEG (lossy, so use a tolerance).
    with Image.open(path) as img:
        assert img.format == "JPEG"
        r, g, b = img.getpixel((0, 0))
        assert r > 250 and g < 10 and b < 10
