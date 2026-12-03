"""Find a possible illuminated top red lamp in a vertical three-lamp housing.

Only the central upper road view of a production RGB24 frame is inspected.
The result cannot identify the controlled lane or establish a right of way.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
"""

from typing import Literal

from .perception_protocol import HEIGHT, WIDTH


def _red(r: int, g: int, b: int) -> bool:
    return r >= 140 and r >= 2 * g and r >= 2 * b


def _housing(rgb: bytes, x: int, y: int, size: int) -> bool:
    """Check the lens row, side rails, end caps and two separate dim lenses."""
    def pixel(px: int, py: int) -> bytes:
        i = (py * WIDTH + px) * 3
        return rgb[i:i + 3]

    # (x, y) starts the widest observed red row. Require another red row
    # beneath it and a dark cap above the lens. A vertical stripe has no cap.
    middle = x + size // 2
    if not _red(*pixel(middle, y + 1)):
        return False
    for top in (y - 1, y - 2):
        if all(max(pixel(px, top)) <= 65 for px in range(x - 1, x + size + 1)):
            break
    else:
        return False

    for pitch in range(size + 1, size + 4):
        bottom = y + 2 * pitch + size
        if bottom >= HEIGHT * 3 // 5:
            continue
        if any(max(pixel(px, bottom)) > 65 for px in range(x - 1, x + size + 1)):
            continue
        # A compact dark housing needs a visible exterior on both sides.
        # Uniform dark rectangles and merely dark surroundings are insufficient.
        rails = (x - 1, x + size)
        if any(max(pixel(rail, row)) > 65 for rail in rails for row in range(top, bottom + 1)):
            continue
        if any(sum(max(pixel(outside, row)) >= max(pixel(rail, row)) + 24
                   for row in (y, y + pitch, y + 2 * pitch)) < 2
               for rail, outside in ((rails[0], x - 3), (rails[1], x + size + 2))):
            continue
        # Reject an illuminated lower aspect even if it is offset from the
        # sampled lens row, including red and amber shown simultaneously.
        if any(max(pixel(px, row)) > 100 for row in range(y + pitch - 1, bottom)
               for px in range(x, x + size)):
            continue
        for row in (y + pitch, y + 2 * pitch):
            # Both lower lenses must be dim and distinguishable from their
            # housing and the dark separator immediately above each lens.
            surround = max(max(pixel(px, row)) for px in rails)
            surround = max(surround, max(pixel(middle, row - 1)))
            lens = [pixel(px, row) for px in range(x, x + size)]
            if not all(surround + 10 <= max(p) <= 100 and max(p) - min(p) <= 30 for p in lens):
                break
            core = pixel(middle, row + 1)
            if max(core) < surround + 10 or max(core) - min(core) > 30:
                break
        else:
            return True
    return False


def _pixel(rgb: bytes, x: int, y: int) -> bytes:
    offset = 3 * (y * WIDTH + x)
    return rgb[offset:offset + 3]


def _red_components(rgb: bytes, left: int, right: int):
    """Yield four-connected red areas in the upper road view."""
    remaining = set()
    for y in range(1, HEIGHT // 3):
        for x in range(left, right):
            red, green, blue = _pixel(rgb, x, y)
            if red >= 2.5 * max(green, blue) and red - max(green, blue) >= 45:
                remaining.add((x, y))
    while remaining:
        group = [remaining.pop()]
        for x, y in group:
            for point in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if point in remaining:
                    remaining.remove(point)
                    group.append(point)
        yield group


def _head_profile(rgb, group, left, right):
    xs, ys = zip(*group)
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    width, height = x1 - x0 + 1, y1 - y0 + 1
    if (not 1 <= width <= 5 or not 2 <= height <= 6 or width > 2 * height
            or y0 < 2 or y1 >= HEIGHT // 3 - 1 or x0 - width - 1 < left or x1 + width + 1 >= right):
        return None
    colors = (_pixel(rgb, x, y) for x, y in group)
    powers = [red - max(green, blue) for red, green, blue in colors]
    if max(powers) - min(powers) < 16:
        return None

    center = (x0 + x1) // 2
    backdrop = _pixel(rgb, center, max(0, y0 - height))
    lip = [_pixel(rgb, x, y0 - 1) for x in range(x0, x1 + 1)]
    halo = any(p[0] - backdrop[0] >= 15 and max(abs(p[k] - backdrop[k]) for k in (1, 2)) <= 18
               for p in lip)
    if not halo and not any(max(backdrop) - max(p) >= 24 for p in lip):
        return None

    # Follow the dark housing to its base. Allow a crossbar on one row.
    levels = []
    outlined = 0
    for row in range(y1 + 1, y1 + 3 * height + 2):
        level = max(_pixel(rgb, center, row))
        if max(backdrop) - level < 32:
            break
        levels.append(level)
        sides = (x0 - width - 1, x1 + width + 1)
        if all(max(_pixel(rgb, x, row)) - level >= 20 for x in sides):
            outlined += 1
    depth = len(levels)
    if not height <= depth <= 3 * height or outlined < max(height, depth - 1):
        return None
    if not halo and max(levels[1:]) < min(levels[:-1]) + 10:
        return None
    bottom = y1 + depth
    for row in range(y0, bottom + 2):
        for x in range(x0 - 1, x1 + 2):
            r, g, b = _pixel(rgb, x, row)
            if max(r, g) >= 85 and max(r, g) > 1.5 * b and g >= 0.4 * r:
                return None
    return center, y0, bottom, width, backdrop


def _paired_heads(rgb: bytes, left: int, right: int) -> bool:
    heads = []
    for group in _red_components(rgb, left, right):
        profile = _head_profile(rgb, group, left, right)
        if profile is not None:
            heads.append(profile)
    heads.sort()
    for index, (x, top, bottom, width, backdrop) in enumerate(heads):
        height = bottom - top + 1
        for i in range(index + 1, len(heads)):
            other_x, other_top, other_bottom, other_width, _ = heads[i]
            gap = other_x - x
            if gap > 5 * height:
                break
            other_height = other_bottom - other_top + 1
            if (gap <= max(height, other_height) or gap > 5 * other_height
                    or abs(top - other_top) > max(1, height // 5)
                    or abs(bottom - other_bottom) > max(1, height // 4)
                    or max(width, other_width) > 2 * min(width, other_width)):
                continue
            if x + width + 1 >= other_x - other_width:
                continue
            # The backdrop must reappear between and beneath the two housings.
            base = max(bottom, other_bottom)
            for row, columns in ((min(top, other_top), range(x + width + 1, other_x - other_width)),
                                 (base + 2, range(x - 1, other_x + 2)),
                                 (base + 1 + max(2, height // 2), range(x - 1, other_x + 2))):
                if any(max(abs(v - ref) for v, ref in zip(_pixel(rgb, col, row), backdrop)) > 32
                       for col in columns):
                    break
            else:
                return True
    return False


def detect_red_signal(rgb: bytes, *, width: int, height: int) -> Literal[True] | None:
    """Return True for a candidate or None when evidence is insufficient."""
    if (type(width) is not int or type(height) is not int or (width, height) != (WIDTH, HEIGHT)
            or type(rgb) is not bytes or len(rgb) != WIDTH * HEIGHT * 3):
        return None
    left, right = WIDTH // 5, WIDTH * 4 // 5
    for y in range(HEIGHT // 12, HEIGHT // 2):
        start = left
        for x in range(left, right):
            i = (y * WIDTH + x) * 3
            if _red(rgb[i], rgb[i + 1], rgb[i + 2]):
                continue
            size = x - start
            if 2 <= size <= 5 and start >= left + 3 and x + 2 < right and _housing(rgb, start, y, size):
                return True
            start = x + 1
    return True if _paired_heads(rgb, left, right) else None
