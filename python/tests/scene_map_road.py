"""Read recorded ETS2LA VisualizationSockets static geometry for an offline scene.

Publisher contract: ETS2LA/official-plugins a05484a, VisualizationSockets/Classes.cs.
Only isolated, straight roads with constant template lane offsets are projected.
The feed has no game, map-build, mod-order, lane-direction or session identity.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_road_reference
"""

from dataclasses import dataclass
import json
import math
from pathlib import Path

from ets2ap.telemetry import WorldPlacement


_MIB = 1024 * 1024
_MAX_MESSAGES = 16
_MAX_MESSAGE = 4 * _MIB
_MAX_STREAM = 16 * _MIB
_MAX_ITEMS = 8192
_MAX_UID = "18446744073709551615"
_KINDS = ("nodes", "roads", "prefabs", "models")
_LANE_RADIUS_M = 1.25
_HEIGHT_TOLERANCE_M = 1.5
_END_MARGIN_M = 6.0
_STRAIGHT_TOLERANCE_M = 0.05


def _uid(value) -> str:
    # Node.Uid.ToString() supplies a canonical UInt64 string, including "0".
    if (type(value) is not str or not 1 <= len(value) <= 20 or not value.isascii() or not value.isdecimal()
            or (len(value) > 1 and value[0] == "0") or (len(value) == 20 and value > _MAX_UID)):
        raise ValueError("invalid object UID")
    return value


def _number(value) -> float:
    if type(value) not in (int, float) or not -3.403e38 <= value <= 3.403e38:
        raise ValueError("invalid map component")
    return float(value)


def _vector(value, axes="XYZ") -> tuple:
    return tuple(_number(value[key]) for key in axes)


@dataclass(frozen=True, slots=True)
class _Node:
    position: tuple
    tangent: tuple

    @classmethod
    def parse(cls, key, record):
        if _uid(key) != _uid(record["id"]):
            raise ValueError("node dictionary key does not match its UID")
        x, y, z, w = _vector(record["rotation"], "XYZW")
        norm = math.hypot(x, y, z, w)
        if abs(norm - 1) > 0.001:
            raise ValueError("invalid node rotation")
        x, y, z, w = x / norm, y / norm, z / norm, w / norm
        # TruckLib's polyline Hermite tangents rotate local -Z at BOTH endpoints.
        tangent = (-2 * (x * z + w * y), 2 * (w * x - y * z), 2 * (x * x + y * y) - 1)
        return cls(_vector(record["position"]), tangent)


@dataclass(frozen=True, slots=True)
class _Road:
    start: str
    end: str
    length: float
    left_lanes: int
    start_offsets: tuple
    end_offsets: tuple

    @classmethod
    def parse(cls, record):
        left, right = record["leftLaneCount"], record["rightLaneCount"]
        a, b = record["laneOffsetsStart"], record["laneOffsetsEnd"]
        if (type(left) is not int or type(right) is not int or min(left, right) < 0 or left + right > 64
                or not isinstance(a, list) or not isinstance(b, list) or len(a) > 64 or len(b) != left + right):
            raise ValueError("invalid lane arrays")
        length = _number(record["length"])
        if length <= 0:
            raise ValueError("invalid road length")
        return cls(_uid(record["node"]), _uid(record["forwardNode"]), length, left,
                   tuple(map(_number, a)), tuple(map(_number, b)))


def _prefab_bounds(record):
    # Bound every navigation curve around the root, independent of prefab rotation.
    # A point along a curve can be no farther from its first endpoint than its length.
    segments = record["segments"]
    if not isinstance(segments, list) or len(segments) > 512:
        raise ValueError("invalid prefab segments")
    if not segments:
        return None  # The producer also sends empty segments for a missing descriptor.
    root, start = _vector(record["rootNodePosition"]), _vector(record["prefabStart"])
    local_origin = tuple(r - s for r, s in zip(root, start))
    radius = 0.0
    for segment in segments:
        a, b = _vector(segment["startPosition"]), _vector(segment["endPosition"])
        length = _number(segment["length"])
        if length < 0 or length + _STRAIGHT_TOLERANCE_M < math.dist(a, b):
            raise ValueError("invalid prefab curve")
        radius = max(radius, min(math.dist(a, local_origin), math.dist(b, local_origin)) + length)
    return root, radius


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _nonfinite(value):
    raise ValueError("non-finite JSON number")


def _read_map(path):
    nodes, roads, prefabs = {}, {}, {}
    total = count = 0
    with path.open("rb") as stream:
        while raw := stream.readline(_MAX_MESSAGE + 2):
            total += len(raw)
            count += 1
            if raw.endswith(b"\n"):
                raw = raw[:-1].removesuffix(b"\r")
            if count > _MAX_MESSAGES or total > _MAX_STREAM or len(raw) > _MAX_MESSAGE:
                raise ValueError("stream exceeds input limits")
            if raw.count(b"{") + raw.count(b"[") > 65536:
                raise ValueError("message exceeds geometry limits")
            message = json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=_nonfinite)
            if not isinstance(message, dict) or message.keys() != {"add", "remove"}:
                raise ValueError("unsupported static message")
            add, remove = message["add"], message["remove"]
            if not all(isinstance(change, dict) and change.keys() == set(_KINDS) for change in (add, remove)):
                raise ValueError("unsupported static geometry groups")
            if not isinstance(add["nodes"], dict) or not all(isinstance(add[k], list) for k in _KINDS[1:]):
                raise ValueError("invalid static additions")
            if not all(isinstance(remove[k], list) for k in _KINDS):
                raise ValueError("invalid static removals")
            if sum(len(change[k]) for change in (add, remove) for k in _KINDS) > _MAX_ITEMS:
                raise ValueError("too many changes in one message")

            for kind, state in (("nodes", nodes), ("roads", roads), ("prefabs", prefabs)):
                removed = {_uid(key) for key in remove[kind]}
                if len(removed) != len(remove[kind]):
                    raise ValueError("duplicate removal")
                updated = {}
                if kind == "nodes":
                    for key, record in add[kind].items():
                        updated[key] = _Node.parse(key, record)
                else:
                    for record in add[kind]:
                        key = _uid(record["id"])
                        if key in updated:
                            raise ValueError("duplicate addition")
                        updated[key] = _Road.parse(record) if kind == "roads" else _prefab_bounds(record)
                if removed.intersection(updated):
                    raise ValueError("conflicting static changes")
                for key in removed:
                    state.pop(key, None)
                state.update(updated)
            if len(nodes) + len(roads) + len(prefabs) > _MAX_ITEMS:
                raise ValueError("too many retained map objects")
    if not count:
        raise ValueError("empty stream")
    return nodes, roads, prefabs


def _unknown(reason):
    return {"status": "unknown", "reason": reason}


def _project(pose, nodes, roads, prefabs):
    x, y, z = pose.world_x_m, pose.world_y_m, pose.world_z_m
    for bounds in prefabs.values():
        if bounds is None:
            return _unknown("incomplete_prefab_geometry")
        root, radius = bounds
        if math.hypot(x - root[0], z - root[2]) <= radius + _END_MARGIN_M:
            return _unknown("near_prefab")
    candidates = []
    for uid, road in roads.items():
        start, end = nodes.get(road.start), nodes.get(road.end)
        if start is None or end is None:
            return _unknown("missing_road_node")
        ax, ay, az = start.position
        bx, by, bz = end.position
        dx, dy, dz = bx - ax, by - ay, bz - az
        chord, horizontal = math.dist(start.position, end.position), math.hypot(dx, dz)
        reach = max(map(abs, road.start_offsets + road.end_offsets), default=0.0) + _LANE_RADIUS_M
        # Include any possible bend within the length budget when testing ambiguity.
        # Test horizontal distance first so another deck cannot masquerade as a unique road.
        if math.hypot(x - ax, z - az) + math.hypot(x - bx, z - bz) > max(chord, road.length) + 2 * reach:
            continue
        if horizontal < 1 or abs(road.length - chord) > _STRAIGHT_TOLERANCE_M:
            return _unknown("near_unsupported_road")
        unit = (dx / chord, dy / chord, dz / chord)
        if any(math.dist(node.tangent, unit) * chord > _STRAIGHT_TOLERANCE_M for node in (start, end)):
            return _unknown("near_unsupported_road")
        ux, uz = dx / horizontal, dz / horizontal
        along = (x - ax) * ux + (z - az) * uz
        cross = -(x - ax) * uz + (z - az) * ux  # Right of the stored start-to-end direction.
        past_end = max(0.0, -along, along - horizontal)
        if math.hypot(cross, past_end) <= reach:
            if along <= _END_MARGIN_M or horizontal - along <= _END_MARGIN_M:
                return _unknown("near_road_endpoint")
            if road.start_offsets and road.start_offsets != road.end_offsets:
                return _unknown("changing_lane_offsets")
            if road.end_offsets and min(abs(cross + offset) for offset in road.end_offsets) > 2.5:
                continue  # A large or asymmetric template offset does not fill the intervening space.
            if candidates:
                return _unknown("overlapping_roads")
            height = ay + dy * along / horizontal
            candidates.append((uid, road, math.atan2(-ux, -uz) % math.tau, cross, height))
    if not candidates:
        return _unknown("no_nearby_road")
    uid, road, heading, cross, height = candidates[0]
    if abs(y - height) > _HEIGHT_TOLERANCE_M:
        return _unknown("different_elevation")
    angle = math.remainder(heading - pose.heading_rad, math.tau)
    if abs(angle) > math.radians(150):
        return _unknown("opposite_stored_node_direction")
    if abs(angle) > math.radians(25):
        return _unknown("unmatched_heading")
    # TruckLib forms a zero-roll yaw/pitch from the curve derivative. ETS2LA
    # subtracts the signed offset along that frame's horizontal right vector.
    # This is a template distance; the road surface banking is unobserved.
    matches = [(i, cross + offset) for i, offset in enumerate(road.end_offsets)
               if abs(cross + offset) <= _LANE_RADIUS_M]
    result = {"status": "projected", "road_uid": uid, "road_heading_ccw_from_north_rad": heading,
              "road_heading_left_of_truck_rad": angle, "lane_center": None}
    if len(matches) == 1:
        index, distance = matches[0]
        left = index < road.left_lanes
        result["lane_center"] = {"template_group": "left" if left else "right",
                                 "index_in_group": index if left else index - road.left_lanes,
                                 "truck_right_of_center_m": distance}
    return result


def map_road(pose: WorldPlacement, path: Path) -> dict:
    try:
        result = _project(pose, *_read_map(path))
    except OSError:
        result = _unknown("map_stream_unavailable")
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        result = _unknown("invalid_map_stream")
    return {**result, "geometry_scope": "straight roads with constant template lane offsets",
            "map_identity_verified": False, "lane_identity_verified": False}
