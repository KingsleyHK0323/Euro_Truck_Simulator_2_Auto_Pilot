"""Exercise the recorded-map option through the scene comparison CLI.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_road_reference
"""

from contextlib import redirect_stdout
import io
import json
import math
from pathlib import Path
import unittest
from unittest.mock import patch

from compare_scene_road import main
from test_compare_scene_road import archive_bytes, read_cli_report, scene
from test_driver_assist import _frame


_START = "0"
_END = "18446744073709551615"
_ROAD = "18446744073709551614"


def message():
    return {"add": {"nodes": {}, "roads": [], "prefabs": [], "models": []},
            "remove": {"nodes": [], "roads": [], "prefabs": [], "models": []}}


def vector(x, y, z):
    return {"X": x, "Y": y, "Z": z}


def node(uid, x, y, z, heading):
    # A zero yaw quaternion points north. Ninety degrees about +Y points west.
    return {"id": uid, "position": vector(x, y, z),
            "rotation": {"X": 0, "Y": math.sin(heading / 2), "Z": 0, "W": math.cos(heading / 2),
                         "IsIdentity": heading == 0}}


def add_road(change, a, b, uid=_ROAD, length=40, offsets=(-2.25, 2.25)):
    change["add"]["nodes"].update({item["id"]: item for item in (a, b)})
    road = {"id": uid, "node": a["id"], "forwardNode": b["id"], "length": length, "laneOffsetsStart": [],
            "laneOffsetsEnd": list(offsets), "leftLaneCount": 1, "rightLaneCount": len(offsets) - 1}
    change["add"]["roads"].append(road)
    return road


def north():
    change = message()
    add_road(change, node(_START, 0, 0, 10, 0), node(_END, 0, 0, -30, 0))
    return change


def report(steps=(), *, x=2.6, z=-10, y=0, heading=0, raw=None, missing=False, references=False):
    payload = archive_bytes(scene(x, z, 20, y=y, heading=heading, pixels=_frame()))
    files = {"target.zip": payload}
    if not missing:
        files["stream.jsonl"] = raw if raw is not None else b"".join(json.dumps(s).encode() + b"\n" for s in steps)
    argv = ["target.zip", "--map-stream", "stream.jsonl"]
    if references:
        files["one.zip"] = archive_bytes(scene(x, 0, 1))
        files["two.zip"] = archive_bytes(scene(x, -20, 2))
        argv += ["one.zip", "two.zip"]

    def opened(path, *args):
        if path.name not in files:
            raise FileNotFoundError(path.name)
        return io.BytesIO(files[path.name])

    stdout = io.StringIO()
    with patch.object(Path, "open", opened), redirect_stdout(stdout):
        main(argv)
    return json.loads(stdout.getvalue())


class MapSceneChecks(unittest.TestCase):
    def test_recorded_map_and_camera_and_manual_track_share_one_report(self):
        data = report([north()], references=True)
        road = data["map_road"]
        self.assertEqual(data["available_directions"], ["image_lane", "reference_track", "map_road"])
        self.assertIs(data["same_game_process_verified"], False)
        self.assertIs(road["map_identity_verified"], False)
        self.assertIs(road["lane_identity_verified"], False)
        self.assertEqual(road["road_uid"], _ROAD)
        self.assertEqual(road["status"], "projected")
        self.assertAlmostEqual(road["road_heading_ccw_from_north_rad"], 0)
        self.assertAlmostEqual(road["lane_center"]["truck_right_of_center_m"], 0.35)
        self.assertEqual(road["lane_center"]["template_group"], "left")
        west_side = report([north()], x=-2.7)["map_road"]["lane_center"]
        self.assertEqual(west_side["template_group"], "right")
        self.assertAlmostEqual(west_side["truck_right_of_center_m"], -0.45)
        self.assertIsNone(report([north()], x=0)["map_road"]["lane_center"])
        self.assertNotIn("map_road", read_cli_report(archive_bytes(scene(2.6, -10, 20))))
        far_offsets = north()
        far_offsets["add"]["roads"][0]["laneOffsetsEnd"] = [-30, 30]
        self.assertEqual(report([far_offsets])["map_road"]["reason"], "no_nearby_road")

    def test_node_roll_does_not_rotate_the_horizontal_template_offset(self):
        data = north()
        for point in data["add"]["nodes"].values():
            point["rotation"].update(Z=math.sin(math.pi / 8), W=math.cos(math.pi / 8), IsIdentity=False)
        self.assertEqual(report([data])["map_road"], report([north()])["map_road"])

    def test_rotated_road_and_opposite_stored_direction(self):
        east = message()
        add_road(east, node(_START, -10, 0, 0, -math.pi / 2), node(_END, 30, 0, 0, -math.pi / 2))
        road = report([east], x=10, z=-2.1, heading=1.5 * math.pi)["map_road"]
        self.assertAlmostEqual(road["road_heading_ccw_from_north_rad"], 1.5 * math.pi)
        self.assertAlmostEqual(road["lane_center"]["truck_right_of_center_m"], 0.15)
        self.assertEqual(road["lane_center"]["template_group"], "right")
        self.assertEqual(report([north()], heading=math.pi)["map_road"]["reason"], "opposite_stored_node_direction")
        self.assertEqual(report([north()], heading=math.pi / 3)["map_road"]["reason"], "unmatched_heading")

    def test_node_and_road_removal_updates_and_source_independence(self):
        remove = message()
        remove["remove"]["nodes"].append(_END)
        self.assertEqual(report([north(), remove])["map_road"]["reason"], "missing_road_node")
        remove["remove"]["roads"].append(_ROAD)
        data = report([north(), remove], references=True)
        self.assertEqual(data["available_directions"], ["image_lane", "reference_track"])
        self.assertEqual(data["map_road"]["reason"], "no_nearby_road")
        self.assertEqual(report([north(), remove, north()])["map_road"]["status"], "projected")
        update = message()
        update["add"]["roads"].append({**north()["add"]["roads"][0], "laneOffsetsEnd": [-3, 3]})
        adjusted = report([north(), update])["map_road"]
        self.assertAlmostEqual(adjusted["lane_center"]["truck_right_of_center_m"], -0.4)
        update["add"]["nodes"][_END] = node(_END, 0, 0, -30, math.pi / 2)
        self.assertEqual(report([north(), update])["map_road"]["reason"], "near_unsupported_road")

    def test_crossings_stacked_decks_endpoints_and_curves_stay_unknown(self):
        for height in (0, 8):
            crossing = north()
            add_road(crossing, node("3", -20, height, -10, -math.pi / 2),
                     node("4", 20, height, -10, -math.pi / 2), uid="2")
            self.assertEqual(report([crossing])["map_road"]["reason"], "overlapping_roads")
        self.assertEqual(report([north()], y=8)["map_road"]["reason"], "different_elevation")
        self.assertEqual(report([north()], z=8)["map_road"]["reason"], "near_road_endpoint")
        for change in ("longer", "wrong_start", "wrong_end", "changing_offsets"):
            data = north()
            if change == "longer":
                data["add"]["roads"][0]["length"] = 46
            elif change == "changing_offsets":
                data["add"]["roads"][0]["laneOffsetsStart"] = [-2, 2]
            else:
                key = _START if change == "wrong_start" else _END
                data["add"]["nodes"][key]["rotation"] = node(key, 0, 0, 0, 0.20)["rotation"]
            self.assertEqual(report([data])["map_road"]["status"], "unknown")

    def test_prefab_curve_extent_and_unavailable_descriptor(self):
        data = north()
        segment = {"startPosition": vector(28, 0, 0), "endPosition": vector(30, 0, 0), "length": 2}
        prefab = {"id": "7", "rootNodePosition": vector(25, 0, -10), "prefabStart": vector(25, 0, -10),
                  "segments": [segment]}
        data["add"]["prefabs"].append(prefab)
        self.assertEqual(report([data])["map_road"]["reason"], "near_prefab")
        prefab.update(rootNodePosition=vector(300, 0, -10), prefabStart=vector(300, 0, -10))
        self.assertEqual(report([data])["map_road"]["status"], "projected")
        prefab["segments"] = []
        self.assertEqual(report([data])["map_road"]["reason"], "incomplete_prefab_geometry")
        drop = message()
        drop["remove"]["prefabs"].append("7")
        self.assertEqual(report([data, drop])["map_road"]["status"], "projected")

    def test_input_limits_malformed_and_missing_files_preserve_camera(self):
        change = north()
        raw = json.dumps(change).encode()
        encoded = json.dumps(message()).encode()
        mib = 1024 * 1024
        limit_line = encoded.ljust(4 * mib - 1) + b"\n"
        self.assertEqual(report(raw=limit_line * 4)["map_road"]["reason"], "no_nearby_road")
        self.assertEqual(report(raw=raw + b"\r\n")["map_road"]["status"], "projected")
        for bad in (b"", b"\xff", b"\xef\xbb\xbf" + raw, b'{"add":{},"add":{}}',
                    raw.replace(b'"' + _END.encode() + b'"', b'"18446744073709551616"'),
                    raw.replace(b'"forwardNode": "' + _END.encode() + b'"', b'"forwardNode": 18446744073709551615'),
                    raw.replace(b'"leftLaneCount": 1', b'"leftLaneCount": true'), raw.replace(b'"length": 40', b'"length": NaN'),
                    (encoded + b"\n") * 17, encoded.ljust(4 * mib + 1) + b"\n", limit_line * 4 + b"{}"):
            with self.subTest(size=len(bad)):
                result = report(raw=bad)
                self.assertEqual(result["map_road"]["reason"], "invalid_map_stream")
                self.assertIn("image_lane", result["available_directions"])
        result = report(missing=True)
        self.assertEqual(result["map_road"]["reason"], "map_stream_unavailable")
        self.assertIn("image_lane", result["available_directions"])
