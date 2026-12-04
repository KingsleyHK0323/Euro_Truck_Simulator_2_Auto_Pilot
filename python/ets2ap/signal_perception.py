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


# Central upper crop of the virtual 1280 x 720 frame. Sampling every third
# pixel bounds the search; the housing checks use the original RGB bytes.
_DETAIL_WIDTH = 768
_DETAIL_HEIGHT = 320
_STEP = 3


def _detail_lenses(rgb):
    sites = set()
    for gy, y in enumerate(range(1, _DETAIL_HEIGHT, _STEP)):
        row = y * _DETAIL_WIDTH * 3
        for gx, i in enumerate(range(row + 3, row + _DETAIL_WIDTH * 3, 3 * _STEP)):
            r = rgb[i]
            if r >= 75 and 5 * rgb[i + 1] <= 2 * r and 5 * rgb[i + 2] <= 2 * r:
                sites.add((gx, gy))
                if len(sites) > 768:
                    return
    while sites:
        group = [sites.pop()]
        for x, y in group:
            for p in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if p in sites:
                    sites.remove(p)
                    group.append(p)
        xs, ys = zip(*group)
        w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        if not (2 <= w <= 13 and 2 <= h <= 13 and 0.57 * w <= h <= 1.6 * w
                and len(group) >= max(5, w * h * 0.52)):
            continue
        # Measure the gradient inside the red component. Contrast between
        # a flat sign and the background at its edge cannot supply this cue.
        reds = [rgb[((1 + gy * _STEP) * _DETAIL_WIDTH + 1 + gx * _STEP) * 3]
                for gx, gy in group]
        if max(reds) - min(reds) >= 25:
            yield (1 + _STEP * (max(xs) + min(xs)) // 2, 1 + _STEP * min(ys), w * _STEP, h * _STEP)


def _detail_housing(rgb, x, top, width, height):
    def pixel(col, row):
        i = (row * _DETAIL_WIDTH + col) * 3
        return rgb[i:i + 3]

    base = top + height
    if x < width + 3 or x + width + 3 >= _DETAIL_WIDTH or base + width >= _DETAIL_HEIGHT:
        return None
    # Require a luminous core above a less luminous fringe. A flat red
    # rectangle painted above a black strip is insufficient.
    core = [pixel(col, row)[0] for row in range(top, top + height - 1, 2)
            for col in (x - width // 5, x, x + width // 5)]
    if max(core) - min(core) < 30 or max(core) < 110:
        return None
    interior = (x - max(1, width // 6), x, x + max(1, width // 6))
    outlined = 0
    last_dark = base - 1
    levels = []
    for row in range(base, min(base + 3 * width + 1, _DETAIL_HEIGHT - 2)):
        body = [pixel(col, row) for col in interior]
        bg = min(max(pixel(side, row)) for side in (x - width, x + width))
        level = sorted(max(p) for p in body)[1]
        if level > 85 or level + 18 > bg:
            if row - last_dark <= max(1, width // 5):
                continue
            break
        last_dark = row
        outlined += level + 30 <= bg
        levels.append(level)
    if (len(levels) < max(4, width * 0.65, (last_dark - base + 1) * 0.67)
            or outlined < len(levels) * 0.75):
        return None
    # The background must reappear immediately underneath the narrow body.
    bottom = last_dark + 1
    below = min(bottom + max(2, width // 4), _DETAIL_HEIGHT - 1)
    outside = [pixel(side, below) for side in (x - width, x + width)]
    if not any(max(abs(v - ref) for v, ref in zip(pixel(x, below), p)) <= 32 for p in outside):
        return None
    if max(pixel(x, below)) < min(levels) + 26:
        return None
    # Sample the full lens width for a second lit aspect, including an
    # off-centre amber/green. Never infer a permissive indication.
    for row in range(base, bottom):
        for col in range(x - width // 2, x + width // 2 + 1):
            r, g, b = pixel(col, row)
            if g >= 80 and g >= 1.7 * b and g >= 0.4 * r:
                return None
    return bottom


def _detail_gap(rgb, left, right, row, width):
    """Check for a continuous, visible backdrop across the designated span."""
    if right <= left:
        return False
    margin = max(2, width // 3)
    samples = []
    for col in range(left - margin, right + margin + 1, margin):
        i = (row * _DETAIL_WIDTH + col) * 3
        samples.append(rgb[i:i + 3])
    reference = samples[len(samples) // 2]
    return (max(reference) >= 50 and
            sum(max(abs(v - ref) for v, ref in zip(p, reference)) <= 32
                for p in samples) >= len(samples) * 0.8)


def detect_detail_red(rgb: bytes) -> Literal[True] | None:
    """Return a possible red signal from the 768 x 320 RGB24 detail crop."""
    if type(rgb) is not bytes or len(rgb) != _DETAIL_WIDTH * _DETAIL_HEIGHT * 3:
        return None
    heads = []
    for x, top, width, height in _detail_lenses(rgb):
        bottom = _detail_housing(rgb, x, top, width, height)
        if bottom is None:
            continue
        for ox, ot, ow, ob in heads:
            short = min(bottom - top, ob - ot)
            if (abs(top - ot) <= max(2, min(width, ow) // 2) and abs(bottom - ob) <= short // 3
                    and max(width, ow) <= 1.6 * min(width, ow)
                    and max(bottom - top, ob - ot) < abs(x - ox) <= 5 * short):
                below = max(bottom, ob) + max(2, min(width, ow) // 2)
                left, right = sorted((x, ox))
                if (below < _DETAIL_HEIGHT and _detail_gap(rgb, left, right, below, min(width, ow))
                        and _detail_gap(rgb, left + max(width, ow), right - max(width, ow),
                                        (top + ot) // 2, min(width, ow))):
                    return True
        heads.append((x, top, width, bottom))
    return None
