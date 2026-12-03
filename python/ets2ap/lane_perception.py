"""Conservative RGB lane-marking estimator used by the supervised assist prototype.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class LaneEstimate:
    """Image-relative lane estimate; offset is positive when lane center is right."""

    offset: float | None
    heading_rad: float | None
    confidence: float
    center_x: float | None = None
    far_corridor: tuple[int, int, int, int] | None = None


_SCAN_FRACTIONS = (0.56, 0.61, 0.66, 0.71, 0.76, 0.81, 0.86)
_MIN_MARKING_LUMA = 150


def _is_marking(red: int, green: int, blue: int) -> bool:
    luma = (red * 299 + green * 587 + blue * 114) // 1000
    white = luma >= _MIN_MARKING_LUMA and max(red, green, blue) - min(red, green, blue) <= 90
    yellow = red >= 145 and green >= 90 and blue <= 125 and red > green
    return white or yellow


def _runs(rgb: bytes, width: int, y: int, start: int, end: int) -> list[tuple[float, float]]:
    row = y * width * 3
    runs: list[tuple[float, float]] = []
    active: list[int] = []
    for x in range(start, end):
        pixel = row + x * 3
        if _is_marking(rgb[pixel], rgb[pixel + 1], rgb[pixel + 2]):
            active.append(x)
        elif active:
            if len(active) <= 8:
                luma = sum((rgb[row + index * 3] * 299 + rgb[row + index * 3 + 1] * 587 +
                            rgb[row + index * 3 + 2] * 114) // 1000 for index in active)
                runs.append(((active[0] + active[-1]) / 2, luma / (255 * len(active))))
            active.clear()
    if active and len(active) <= 8:
        luma = sum((rgb[row + index * 3] * 299 + rgb[row + index * 3 + 1] * 587 +
                    rgb[row + index * 3 + 2] * 114) // 1000 for index in active)
        runs.append(((active[0] + active[-1]) / 2, luma / (255 * len(active))))
    return runs


def _best_boundary(candidates: list[tuple[float, float]], expected: float,
                   max_distance: float, width: int) -> tuple[float, float] | None:
    eligible = [(x, score) for x, score in candidates if abs(x - expected) <= max_distance]
    if not eligible:
        return None
    x, brightness = max(eligible, key=lambda candidate: candidate[1] -
                        abs(candidate[0] - expected) / width)
    return x, brightness


def _expected_half_width(width: int, fraction: float) -> float:
    progress = (fraction - _SCAN_FRACTIONS[0]) / (_SCAN_FRACTIONS[-1] - _SCAN_FRACTIONS[0])
    return width * (0.07 + 0.22 * progress)


def _dashed_position(rgb: bytes, width: int, height: int, *, dashed_left: bool) -> LaneEstimate | None:
    """Require two visible dashes beside one continuous marking in the measured strip."""
    rows: list[tuple[int, list[float], list[float]]] = []
    center = width / 2
    # At most 28 rows, at approximately one-row resolution in a 160 x 90 frame.
    for i in range(28):
        fraction = _SCAN_FRACTIONS[0] + (_SCAN_FRACTIONS[-1] - _SCAN_FRACTIONS[0]) * i / 27
        y = round(height * fraction)
        if rows and y == rows[-1][0]:
            continue
        half = _expected_half_width(width, fraction)
        runs = _runs(rgb, width, y, 0, width)
        left = [x for x, _ in runs if x < center - 3 and abs(x - (center - half)) <= width * 0.13]
        right = [x for x, _ in runs if x > center + 3 and abs(x - (center + half)) <= width * 0.13]
        rows.append((y, left, right))

    pairs = [(i, y, left[0], right[0]) for i, (y, left, right) in enumerate(rows)
             if len(left) == len(right) == 1 and width * 0.12 <= right[0] - left[0] <= width * 0.72]
    if len(pairs) < 6:
        return None
    first, far_y, far_left, far_right = pairs[0]
    last, near_y, near_left, near_right = pairs[-1]
    span = near_y - far_y
    if span < height * 0.10 or min(far_left - near_left, near_right - far_right) < width * 0.04:
        return None

    streak = dashes = 0
    last_dash_end = None
    for i, (y, left, right) in enumerate(rows[first:last + 1]):
        solid, dashed = (right, left) if dashed_left else (left, right)
        if len(solid) != 1 or len(dashed) > 1:
            return None
        # Interpolation only checks agreement. No missing pixel contributes a position.
        t = (y - far_y) / span
        if ((left and abs(left[0] - (far_left + t * (near_left - far_left))) > width * 0.015) or
                (right and abs(right[0] - (far_right + t * (near_right - far_right))) > width * 0.015)):
            return None
        if dashed:
            if not width * 0.12 <= right[0] - left[0] <= width * 0.72:
                return None
            streak += 1
            # A one-row dropout in a stripe does not establish a separate dash.
            if streak == 2 and (last_dash_end is None or i - 1 - last_dash_end > 2):
                dashes += 1
            if streak >= 2:
                last_dash_end = i
        else:
            streak = 0
    if dashes < 2:
        return None
    center_x = sum((left + right) / 2 for _, _, left, right in pairs) / len(pairs)
    half_width = sum((right - left) / 2 for _, _, left, right in pairs) / len(pairs)
    offset = (center_x - width / 2) / half_width
    if abs(offset) > 1.5:
        return None
    heading = math.atan2((far_left + far_right - near_left - near_right) / 2, span)
    # Diagnostic only: no far corridor and at most 0.5 confidence.
    return LaneEstimate(offset, heading, 0.5 * len(pairs) / len(rows), center_x)


def detect_lane(rgb: bytes, *, width: int, height: int) -> LaneEstimate:
    """Estimate lane alignment from a tightly packed RGB24 frame.

    The detector intentionally returns low confidence for dark, obscured, or
    ambiguous markings; callers must keep outputs neutral below 0.70.
    """
    if (type(width) is not int or type(height) is not int or
            not 80 <= width <= 640 or not 60 <= height <= 360 or
            not isinstance(rgb, bytes) or len(rgb) != width * height * 3):
        raise ValueError("invalid RGB frame dimensions or payload")

    center = width / 2
    left_points: list[tuple[int, float, float]] = []
    right_points: list[tuple[int, float, float]] = []
    for fraction in _SCAN_FRACTIONS:
        y = round(height * fraction)
        expected_half_width = _expected_half_width(width, fraction)
        max_distance = width * 0.13
        row = _runs(rgb, width, y, 0, width)
        left = _best_boundary([(x, score) for x, score in row if x < center - 3],
                              center - expected_half_width, max_distance, width)
        right = _best_boundary([(x, score) for x, score in row if x > center + 3],
                               center + expected_half_width, max_distance, width)
        if left is not None:
            left_points.append((y, left[0], left[1]))
        if right is not None:
            right_points.append((y, right[0], right[1]))

    right_by_y = {y: (right_x, score) for y, right_x, score in right_points}
    valid: list[tuple[int, float, float, float]] = []
    for y, left_x, left_score in left_points:
        right = right_by_y.get(y)
        if right is None:
            continue
        right_x, right_score = right
        if left_x < right_x:
            valid.append((y, left_x, right_x, (left_score + right_score) / 2))
    if len(valid) < 5:
        if (len(left_points) >= 5) != (len(right_points) >= 5):
            diagnostic = _dashed_position(rgb, width, height, dashed_left=len(left_points) < 5)
            if diagnostic is not None:
                return diagnostic
        return LaneEstimate(None, None, len(valid) / len(_SCAN_FRACTIONS) * 0.5)

    widths = [right_x - left_x for _, left_x, right_x, _ in valid]
    if any(not width * 0.12 <= lane_width <= width * 0.72 for lane_width in widths):
        return LaneEstimate(None, None, 0.0)
    # At this camera orientation a usable lane must widen toward the vehicle.
    if widths[-1] <= widths[0]:
        return LaneEstimate(None, None, 0.0)

    centers = [(y, (left_x + right_x) / 2) for y, left_x, right_x, _ in valid]
    weighted_center = sum(center_x for _, center_x in centers) / len(centers)
    mean_lane_width = sum(widths) / len(widths)
    offset = (weighted_center - center) / (mean_lane_width / 2)
    if not math.isfinite(offset) or abs(offset) > 1.5:
        return LaneEstimate(None, None, 0.0)

    far_y, far_center = centers[0]
    near_y, near_center = centers[-1]
    # Image y increases downward; forward travel runs from the near row to the far row.
    heading = math.atan2(far_center - near_center, near_y - far_y)
    monotonic = sum(later >= earlier for earlier, later in zip(widths, widths[1:]))
    width_progress = monotonic / max(1, len(widths) - 1)
    brightness = sum(score for _, _, _, score in valid) / len(valid)
    coverage = len(valid) / len(_SCAN_FRACTIONS)
    confidence = min(1.0, 0.55 * coverage + 0.25 * width_progress + 0.20 * brightness)
    # Edited by: OpenAI-Codex_driver_authorization
    # Intersect the first three measured cross-sections. Stay five pixels
    # inside each marking center (accepted marking runs span up to eight).
    far_rows = valid[:3]
    far_corridor = None
    if all(row[0] == round(height * fraction)
           for row, fraction in zip(far_rows, _SCAN_FRACTIONS[:3])):
        start = math.ceil(max(row[1] for row in far_rows) + 5)
        end = math.floor(min(row[2] for row in far_rows) - 5) + 1
        if end - start >= 5:
            far_corridor = (start, end, far_rows[0][0], far_rows[-1][0] + 1)
    return LaneEstimate(offset, heading, confidence, weighted_center, far_corridor)


def detect_front_clear(rgb: bytes, *, width: int, height: int,
                       lane_confidence: float, lane_center_x: float | None = None,
                       lane: LaneEstimate | None = None) -> bool | None:
    """Check nearer road texture and the supported interior between farther markings.

    This is a prototype occupancy heuristic, not a trained vehicle detector.
    Callers must treat None as unsafe and verify this behavior in-game before
    enabling any release build.
    """
    if (type(width) is not int or type(height) is not int or
            not 80 <= width <= 640 or not 60 <= height <= 360 or
            not isinstance(rgb, bytes) or len(rgb) != width * height * 3):
        raise ValueError("invalid RGB frame dimensions or payload")
    if not math.isfinite(lane_confidence) or lane_confidence < 0.70:
        return None

    x_start, x_end = round(width * 0.42), round(width * 0.58)
    y_start, y_end = round(height * 0.63), round(height * 0.82)
    result = _check_corridor(rgb, width, x_start, x_end, y_start, y_end)
    if result is not True:
        return result
    if lane_center_x is not None:
        if not math.isfinite(lane_center_x) or not 0 <= lane_center_x < width:
            return None
        shift = round(lane_center_x - width / 2)
        if x_start + shift < 0 or x_end + shift > width:
            return None
        if shift:
            shifted = _check_corridor(rgb, width, x_start + shift, x_end + shift, y_start, y_end)
            if shifted is not True:
                return shifted
    if lane is None:
        lane = detect_lane(rgb, width=width, height=height)
    if lane.far_corridor is None or lane.confidence < 0.70:
        return None
    return _check_corridor(rgb, width, *lane.far_corridor)


def _check_corridor(rgb: bytes, width: int, x_start: int, x_end: int,
                    y_start: int, y_end: int) -> bool | None:

    def luma(x: int, y: int) -> int:
        index = (y * width + x) * 3
        return (rgb[index] * 299 + rgb[index + 1] * 587 + rgb[index + 2] * 114) // 1000

    samples = [luma(x, y) for y in range(y_start, y_end) for x in range(x_start, x_end)]
    average_luma = sum(samples) / len(samples)
    if not 35.0 <= average_luma <= 205.0:
        return None

    edge_count = 0
    edge_samples = 0
    for y in range(y_start + 1, y_end - 1):
        for x in range(x_start + 1, x_end - 1):
            center = (y * width + x) * 3
            row = width * 3
            # Equal-luma surfaces can still have a strong color boundary.
            for channel in range(center, center + 3):
                horizontal = abs(rgb[channel + 3] - rgb[channel - 3])
                vertical = abs(rgb[channel + row] - rgb[channel - row])
                if horizontal + vertical > 40:
                    edge_count += 1
                    break
            edge_samples += 1
    return edge_count / max(1, edge_samples) <= 0.025
