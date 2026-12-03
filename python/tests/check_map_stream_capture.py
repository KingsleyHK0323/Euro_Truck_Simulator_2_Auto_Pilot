"""Exercise the map capture CLI on an isolated GitHub-hosted Windows worker.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_traffic_display
"""

import base64
import hashlib
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import Mock, patch

import sample_game_frame
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame, PIXEL_BYTES
from ets2ap.telemetry import TelemetrySummary, WorldPlacement


HERE = Path(__file__).resolve().parent
ENDPOINT = ("127.0.0.1", 37526)
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def static_message(node_id, *, remove=False):
    """Build the add/remove envelopes used by ETS2LA VisualizationSockets."""
    node = {"id": node_id, "position": {"X": 0.0, "Y": 0.0, "Z": -8.0},
            "rotation": {"X": 0.0, "Y": 0.0, "Z": 0.0, "W": 1.0, "IsIdentity": True}}
    additions = {"nodes": {} if remove else {node_id: node}, "roads": [], "prefabs": [], "models": []}
    removals = {"nodes": [node_id] if remove else [], "roads": [], "prefabs": [], "models": []}
    return json.dumps({"add": additions, "remove": removals}).encode("utf-8")


def ws_frame(opcode, payload, *, final=True):
    size = len(payload)
    length = bytes([size]) if size < 126 else b"\x7e" + struct.pack("!H", size)
    return bytes([opcode | (0x80 if final else 0)]) + length + payload


class MapConnection(BaseHTTPRequestHandler):
    """Upgrade exactly one accepted connection and send the scripted server frames."""

    def __init__(self, sock, address, frames):
        self.frames = frames
        self.upgraded = False
        super().__init__(sock, address, None)

    def do_GET(self):
        if self.path != "/" or self.headers.get("Upgrade", "").lower() != "websocket":
            raise AssertionError("The capture did not request a WebSocket at the map endpoint root.")
        key = self.headers["Sec-WebSocket-Key"]
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        self.protocol_version = "HTTP/1.1"
        self.send_response_only(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.upgraded = True
        self.wfile.write(self.frames)
        self.close_connection = True


def capture(target, listener, frames, *, optional_connection=False):
    command = ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-File",
               str(HERE / "capture_map_stream.ps1"), "-OutputPath", str(target), "-MessageCount", "2"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace") as process:
        try:
            deadline = monotonic() + 25
            connected = False
            while process.poll() is None and not connected:
                if monotonic() >= deadline:
                    raise TimeoutError("Timed out waiting for the capture to connect.")
                if not select.select([listener], [], [], 0.1)[0]:
                    continue
                conn, address = listener.accept()
                with conn:
                    conn.settimeout(8)
                    connected = MapConnection(conn, address, frames).upgraded
                    if not connected:
                        raise AssertionError("The capture did not complete the WebSocket handshake.")
            output, _ = process.communicate(timeout=25)
            if not connected and not optional_connection:
                raise AssertionError(f"The capture exited before connecting: {output}")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    return process.returncode, output


def compare_scene(directory, stream):
    # Use the scene producer itself with synthetic observations, avoiding Windows game mappings.
    stamp = 1_000_000_000
    image = PerceptionFrame(2, stamp, FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED, bytes(PIXEL_BYTES))
    pose = WorldPlacement(0, 0, 0, 0, 0, 0)
    telemetry = TelemetrySummary(0, 20, None, 0, False, snapshot_timestamp_ns=stamp,
                                 world_placement=pose, moving_backward=False)
    scene = directory / "scene.zip"
    with patch.object(sample_game_frame.time, "perf_counter_ns", return_value=stamp):
        sample_game_frame.capture(Mock(read=lambda: image), scene, telemetry_reader=Mock(read=lambda: telemetry))
    result = subprocess.run([sys.executable, "-B", str(HERE / "compare_scene_road.py"), str(scene),
                             "--map-stream", str(stream)], capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise AssertionError(f"The captured map could not be compared with a scene: {result.stderr}")
    report = json.loads(result.stdout)
    road = report["map_road"]
    if road["status"] != "unknown" or road["reason"] != "no_nearby_road":
        raise AssertionError(f"The valid node-only map did not reach projection: {road}")
    if (report["same_game_process_verified"] is not False or road["map_identity_verified"] is not False
            or road["lane_identity_verified"] is not False):
        raise AssertionError("An unverified map stream acquired positive game, map or lane identity.")


def main():
    if (sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or os.environ.get("RUNNER_OS") != "Windows" or
            not os.environ.get("RUNNER_TEMP")):
        raise SystemExit("This check requires a GitHub-hosted Windows worker.")
    node_id = "9007199254740993"  # One greater than 2**53, represented as an upstream decimal UID string.
    added = static_message(node_id)
    removed = static_message(node_id, remove=True)
    split = added.index(node_id.encode("ascii")) + 7
    fragmented = ws_frame(1, added[:split], final=False) + ws_frame(0, added[split:])
    close = ws_frame(8, struct.pack("!H", 1000))
    with TemporaryDirectory(prefix="ets2ap-map-", dir=os.environ["RUNNER_TEMP"]) as temp:
        directory = Path(temp)
        stream = directory / "map.jsonl"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(ENDPOINT)
            listener.listen(1)
            listener.settimeout(15)
            code, output = capture(stream, listener=listener, frames=fragmented + ws_frame(1, removed) + close)
            if code or stream.read_bytes().splitlines() != [added, removed]:
                raise AssertionError(f"Capture failed to preserve the two ordered UTF-8 messages: {output}")
            original = stream.read_bytes()
            code, output = capture(stream, listener, ws_frame(1, removed) + ws_frame(1, added) + close,
                                   optional_connection=True)
            if code == 0 or stream.read_bytes() != original:
                raise AssertionError(f"The existing capture was replaced or accepted as new: {output}")
            for label, tail in (("short", close), ("truncated", ws_frame(1, removed)[:-3])):
                incomplete = directory / (label + ".jsonl")
                code, output = capture(incomplete, listener=listener, frames=fragmented + tail)
                if code == 0 or incomplete.exists():
                    raise AssertionError(f"The {label} capture published an incomplete map: {output}")
        compare_scene(directory, stream)
    print("Map capture, short and truncated messages, existing file protection and scene comparison passed.")


if __name__ == "__main__":
    main()
