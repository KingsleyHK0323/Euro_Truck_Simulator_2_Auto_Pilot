"""Synthetic RGB fixtures for the red-signal diagnostic.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
"""

import unittest

from ets2ap.perception_protocol import HEIGHT, WIDTH
from ets2ap.signal_perception import detect_red_signal


SKY = (146, 168, 185)
CASE = (23, 26, 27)
DIM = (57, 61, 55)
RED = (225, 48, 33)
GREEN = (40, 200, 80)


def background(color=SKY):
    return bytearray(bytes(color) * (WIDTH * HEIGHT))


def rect(image, x, y, width, height, color):
    for row in range(y, y + height):
        offset = 3 * (row * WIDTH + x)
        image[offset:offset + width * 3] = bytes(color) * width


def signal(x=78, y=25, size=3, pitch=5, *, top=RED, lower=(DIM, DIM)):
    image = background()
    rect(image, x - 1, y - 1, size + 2, 2 * pitch + size + 2, CASE)
    for index, color in enumerate((top, *lower)):
        row = y + index * pitch
        rect(image, x, row, size, 1, color)
        rect(image, x + size // 2, row + 1, 1, 1, color)
    return image


def detect(image):
    return detect_red_signal(bytes(image), width=WIDTH, height=HEIGHT)


def small_head(image, x, y, *, core=RED, fringe=(158, 20, 18), housing=True):
    if housing:
        rect(image, x - 1, y - 2, 4, 9, CASE)
        rect(image, x, y + 5, 2, 1, DIM)
    rect(image, x, y - 1, 1, 3, fringe)
    rect(image, x, y, 2, 1, core)


class RedSignalTests(unittest.TestCase):
    def test_sampling_phase_scale_and_brightness(self):
        image = background()
        for x, y in ((66, 17), (87, 18)):
            small_head(image, x, y)
        for scale, phase, brightness in ((1.0, 0.0, 0.62), (1.5, 0.1, 0.9), (1.5, 0.7, 1.0)):
            with self.subTest(scale=scale, phase=phase, brightness=brightness):
                output = background()
                for y in range(HEIGHT):
                    sy = int(20 + (y + phase - 20) / scale)
                    for x in range(WIDTH):
                        sx = int(80 + (x + phase - 80) / scale)
                        start = 3 * (sy * WIDTH + sx)
                        offset = 3 * (y * WIDTH + x)
                        output[offset:offset + 3] = bytes(round(v * brightness) for v in image[start:start + 3])
                self.assertIs(detect(output), True)

    def test_distant_pair_requires_two_suspended_heads(self):
        def distant_head(image, x, y):
            rect(image, x, y - 1, 1, 1, (174, 168, 185))
            rect(image, x, y, 1, 1, RED)
            rect(image, x, y + 1, 1, 1, (164, 26, 22))
            rect(image, x, y + 2, 1, 2, CASE)

        for x, y, spacing in ((46, 11, 14), (85, 23, 18)):
            image = background()
            distant_head(image, x, y)
            self.assertIsNone(detect(image))
            distant_head(image, x + spacing, y)
            self.assertIs(detect(image), True)
            rect(image, x, y - 1, 1, 5, SKY)
            self.assertIsNone(detect(image))

        x, y, gap = 63, 25, 12
        pair = background()
        for column in (x, x + gap):
            distant_head(pair, column, y)
        for label, rectangles in (
                ("truck rear fascia", [(x - 3, y + 2, gap + 7, 5, CASE)]),
                ("convoy near horizon", [(x - 4, y + 6, 9, 3, CASE), (x + gap - 3, y + 6, 8, 4, CASE)]),
                ("roof markers above body", [(x - 2, y + 5, gap + 5, 6, (111, 118, 130))]),
                ("electronic sign backing", [(x + 2, y - 1, gap - 3, 5, CASE)]),
                ("offset amber aspect", [(x + 1, y + 3, 1, 1, (198, 115, 21))]),
                ("missing lower silhouette", [(x, y + 2, 1, 2, SKY)]),
                ("plain reflectors", [(x, y - 1, 1, 1, SKY), (x + gap, y - 1, 1, 1, SKY)])):
            with self.subTest(label=label):
                image = pair.copy()
                for rectangle in rectangles:
                    rect(image, *rectangle)
                self.assertIsNone(detect(image))

    def test_two_compact_overhead_heads(self):
        for x, y, gap, rise in ((43, 5, 19, 0), (84, 14, 27, 1)):
            with self.subTest(x=x):
                image = background()
                small_head(image, x, y)
                self.assertIsNone(detect(image))
                small_head(image, x + gap, y + rise)
                self.assertIs(detect(image), True)

    def test_compact_head_lookalikes_stay_unknown(self):
        for label, base, x, y, gap, rise, options in (
                ("bare reflections", SKY, 60, 10, 21, 0, {"housing": False}),
                ("dark exterior", CASE, 60, 10, 21, 0, {}),
                ("flat red placards", SKY, 60, 10, 21, 0, {"fringe": RED}),
                ("green lamps", SKY, 60, 10, 21, 0, {"core": GREEN, "fringe": GREEN}),
                ("amber lamps", SKY, 60, 10, 21, 0, {"core": (235, 148, 13)}),
                ("staggered signs", SKY, 60, 10, 21, 5, {}),
                ("adjacent reflectors", SKY, 60, 10, 6, 0, {}),
                ("lower HUD", SKY, 60, 62, 21, 0, {}),
                ("side HUD", SKY, 7, 10, 14, 0, {})):
            with self.subTest(label=label):
                image = background(base)
                small_head(image, x, y, **options)
                small_head(image, x + gap, y + rise, **options)
                self.assertIsNone(detect(image))

        rear = background()
        rect(rear, 51, 12, 34, 13, CASE)
        for x in (54, 79):
            small_head(rear, x, 16)
        self.assertIsNone(detect(rear))
        dots = background()
        for x in (54, 79):
            rect(dots, x, 16, 1, 1, RED)
        self.assertIsNone(detect(dots))
        for lower in (GREEN, (235, 148, 13)):
            image = background()
            for x in (54, 79):
                small_head(image, x, 16)
                rect(image, x, 22, 2, 1, lower)
            self.assertIsNone(detect(image))

    def test_top_lamp_in_three_lamp_housing(self):
        for x, y, size, pitch in ((78, 25, 3, 5), (54, 16, 2, 4), (105, 30, 4, 6)):
            with self.subTest(x=x):
                self.assertIs(detect(signal(x, y, size, pitch)), True)

    def test_near_matches_stay_unknown(self):
        isolated = background()
        rect(isolated, 78, 25, 3, 3, RED)
        rear_lamps = background(CASE)
        for x in (74, 84):
            rect(rear_lamps, x, 25, 3, 2, RED)
        sign = background()
        rect(sign, 76, 22, 12, 15, RED)
        no_cap = signal()
        rect(no_cap, 77, 24, 5, 1, SKY)
        no_rail = signal()
        rect(no_rail, 81, 26, 1, 6, SKY)
        offset_green = signal()
        rect(offset_green, 78, 36, 1, 1, GREEN)
        for label, image in (
                ("isolated red", isolated), ("rear lamps", rear_lamps), ("sign", sign),
                ("red screen", background(RED)), ("no scene", background(CASE)),
                ("missing cap", no_cap), ("broken rail", no_rail),
                ("single lamp", signal(lower=(CASE, CASE))), ("two lamps", signal(lower=(DIM, CASE))),
                ("green", signal(top=DIM, lower=(DIM, GREEN))), ("offset green", offset_green),
                ("lower HUD", signal(x=78, y=63)), ("side HUD", signal(x=12))):
            with self.subTest(label=label):
                self.assertIsNone(detect(image))

    def test_invalid_inputs_stay_unknown(self):
        raw = bytes(signal())
        for rgb, width, height in ((raw[:-1], WIDTH, HEIGHT), (raw + b"x", WIDTH, HEIGHT),
                                   (None, WIDTH, HEIGHT), (bytearray(raw), WIDTH, HEIGHT),
                                   (raw, float(WIDTH), HEIGHT), (raw, WIDTH, True),
                                   (raw, HEIGHT, WIDTH), (b"", -1, 0)):
            with self.subTest(width=width, height=height, data=type(rgb).__name__):
                self.assertIsNone(detect_red_signal(rgb, width=width, height=height))
