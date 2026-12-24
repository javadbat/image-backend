"""Manual WebSocket client for exercising the control channel.

This client sends control actions (ping/stats/record_start/record_stop) and
prints every server message it receives — including ``frame_processed`` and
``recording_stopped`` that the WebRTC pipeline pushes back.
"""

import argparse
import asyncio
import json
import time

from websockets.asyncio.client import connect

WS_URL = "ws://localhost:8000/ws"


async def run(actions: list[str], listen_seconds: float) -> None:
    async with connect(WS_URL) as ws:
        print(f"connected to {WS_URL}")
        for action in actions:
            await ws.send(json.dumps({"action": action}))
            print(">", action)

        # Listen for server messages for a while, then exit.
        deadline = time.monotonic() + listen_seconds
        while time.monotonic() < deadline:
            try:
                message = await asyncio.wait_for(ws.recv(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            print("<", message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "actions",
        nargs="*",
        default=["ping"],
        help="actions to send, e.g. ping stats record_start record_stop",
    )
    parser.add_argument("--listen", type=float, default=10.0,
                        help="seconds to keep listening for replies (default 10)")
    args = parser.parse_args()

    try:
        asyncio.run(run(args.actions, args.listen))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
