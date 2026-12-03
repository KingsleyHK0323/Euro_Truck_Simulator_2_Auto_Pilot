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


def _small_head_height(rgb: bytes, x: int, y: int, size: int) -> int | None:
    """Measure a small illuminated lens above a narrow, independently outlined housing."""
    def pixel(px: int, py: int) -> bytes:
        i = (py * WIDTH + px) * 3
        return rgb[i:i + 3]

    # The brightest lens row has a red fringe above and below. Flat red
    # panels, yellow/orange markers and single hot pixels lack this profile.
    core = [pixel(px, y) for px in range(x, x + size)]
    peak = max(p[0] for p in core)
    if peak < 200 or any(p[0] < 3 * max(p[1:]) for p in core):
        return None
    for row in (y - 1, y + 1):
        fringe = [pixel(px, row) for px in range(x, x + size)]
        if not any(_red(*p) for p in fringe) or max(p[0] for p in fringe) > peak - 12:
            return None

    middle = x + size // 2
    if (max(pixel(middle, y - 3)) < 80 or
            min(max(pixel(px, y - 2)) for px in range(x, x + size)) > 65):
        return None

    # Follow the dark lower section to its bottom. At least four rows
    # must be visible. Allow one crossbar to interrupt exterior contrast.
    outlined = 0
    levels = []
    for row in range(y + 2, y + 12):
        pixels = [pixel(px, row) for px in range(x, x + size)]
        if any(max(r, g) >= 80 and max(r, g) >= 2 * b for r, g, b in pixels):
            return None
        body = [max(p) for p in pixels]
        if max(body) > 75:
            break
        levels.append(body[size // 2])
        if min(max(pixel(px, row)) for px in (x - 3, x + size + 2)) >= max(80, max(body) + 25):
            outlined += 1
    if not 4 <= len(levels) <= 9 or outlined < len(levels) - 1:
        return None
    # Require some lower-lens relief inside the dark body, and background
    # beyond its base. Two reflectors on one dark fascia lack separate edges.
    below = y + 3 + len(levels)
    # A narrow mounting stem may continue below the middle of the casing.
    if (max(levels[-2:]) < min(levels[:-2]) + 10 or
            sum(max(pixel(px, below)) >= 80 for px in range(x, x + size)) < 2):
        return None
    return len(levels) + 4


def detect_red_signal(rgb: bytes, *, width: int, height: int) -> Literal[True] | None:
    """Return True for a candidate or None when evidence is insufficient."""
    if (type(width) is not int or type(height) is not int or (width, height) != (WIDTH, HEIGHT)
            or type(rgb) is not bytes or len(rgb) != WIDTH * HEIGHT * 3):
        return None
    left, right = WIDTH // 5, WIDTH * 4 // 5
    previous_heads = []
    for y in range(3, HEIGHT // 2):
        previous_heads = [head for head in previous_heads if y - head[1] <= 1]
        start = left
        for x in range(left, right):
            i = (y * WIDTH + x) * 3
            if _red(rgb[i], rgb[i + 1], rgb[i + 2]):
                continue
            size = x - start
            if 2 <= size <= 5 and start >= left + 3 and x + 2 < right:
                if y >= HEIGHT // 12 and _housing(rgb, start, y, size):
                    return True
                if size <= 3 and y < HEIGHT // 3:
                    head_height = _small_head_height(rgb, start, y, size)
                    if head_height is not None:
                        center = start + size // 2
                        for other_x, _, other_height in previous_heads:
                            separation = abs(center - other_x)
                            if (abs(head_height - other_height) <= 2 and
                                    head_height <= separation <= 5 * min(head_height, other_height)):
                                return True
                        previous_heads.append((center, y, head_height))
            start = x + 1
    return None
