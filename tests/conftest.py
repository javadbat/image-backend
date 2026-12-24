"""Shared pytest fixtures."""

import pytest

from app.frame_store import frame_store


@pytest.fixture(autouse=True)
def _reset_frame_store():
    """Reset the global frame store before and after each test for isolation."""
    frame_store.reset()
    yield
    frame_store.reset()
