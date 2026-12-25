"""Central configuration for the backend.

All tunable values live here so they are easy to find and override via
environment variables.
"""

import os
from pathlib import Path

# --- Network -----------------------------------------------------------------
# Bind to all interfaces so other machines on the network can reach the server.
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8000"))

# --- CORS (disabled) ---------------------------------------------------------
# The cross-origin policy is disabled by allowing every origin, method and
# header. allow_credentials must stay False while origins are "*".
ALLOW_ORIGINS = ["*"]
ALLOW_METHODS = ["*"]
ALLOW_HEADERS = ["*"]
ALLOW_CREDENTIALS = False

# --- Recording ---------------------------------------------------------------
# Directory where recordings are written (created automatically on demand).
RECORDINGS_DIR = Path(os.environ.get("RECORDINGS_DIR", "recordings"))
# Assumed frame rate for the MP4 container (frames carry no reliable timestamps
# in this demo, so we use a fixed rate).
RECORD_FPS = int(os.environ.get("RECORD_FPS", "30"))

# --- Processed frames --------------------------------------------------------
# Every selective frame sent over the 'process' role is also saved here as a
# JPEG image (stream point 2), in addition to its dominant-color reply.
FRAMES_DIR = Path(os.environ.get("FRAMES_DIR", "frames"))
FRAME_IMAGE_QUALITY = int(os.environ.get("FRAME_IMAGE_QUALITY", "90"))

# --- Dominant color ----------------------------------------------------------
# Frames are downscaled to this size before building the color histogram, so
# the computation stays cheap even for high-resolution webcams.
COLOR_SAMPLE_SIZE = (64, 64)

# --- WebRTC ------------------------------------------------------------------
# STUN servers used for NAT traversal during ICE. Empty by default for fast
# local/LAN development; set STUN_URL (e.g. stun:stun.l.google.com:19302) when
# clients connect from behind NAT. Gathering server-reflexive candidates adds a
# noticeable delay to SDP answers, which is why it is off for local use.
STUN_URL = os.environ.get("STUN_URL", "")
ICE_SERVERS = [{"urls": [STUN_URL]}] if STUN_URL else []
