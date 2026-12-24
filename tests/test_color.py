"""Tests for the dominant-color computation."""

import numpy as np

from app.color import dominant_color_from_ndarray


def test_solid_red():
    frame = np.full((64, 64, 3), (255, 0, 0), dtype=np.uint8)
    assert dominant_color_from_ndarray(frame) == [255, 0, 0]


def test_solid_green():
    frame = np.full((64, 64, 3), (0, 255, 0), dtype=np.uint8)
    assert dominant_color_from_ndarray(frame) == [0, 255, 0]


def test_solid_blue():
    frame = np.full((64, 64, 3), (0, 0, 255), dtype=np.uint8)
    assert dominant_color_from_ndarray(frame) == [0, 0, 255]


def test_majority_color_wins():
    # Blue covers 3/4 of the image, red only 1/4 -> dominant color is blue.
    frame = np.full((64, 64, 3), (0, 0, 255), dtype=np.uint8)
    frame[:, :16] = (255, 0, 0)
    assert dominant_color_from_ndarray(frame) == [0, 0, 255]
