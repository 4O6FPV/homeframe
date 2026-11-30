"""uiqa analysis on synthetic frames: python3 -m unittest discover -s tools/uiqa/tests -t ."""
import unittest

from tools.uiqa import analyse as A
from tools.uiqa.runner import flatten

W, H = A.W, A.H


def scene(shift=0, tint=(0, 0, 0), block=True):
    """A textured 'screen': a gradient with a bright block (like a card) on it."""
    px = bytearray()
    for y in range(H):
        for x in range(W):
            v = 40 + (x * 120) // W + (y * 40) // H
            r = g = b = v
            if block and 20 + shift <= x < 50 + shift and 15 <= y < 35:
                tex = ((x - shift) * 37 + y * 91) % 97     # text-like texture that moves with it
                r, g, b = 150 + tex, 140 + tex, 120 + tex
            px += bytes((min(255, max(0, r + tint[0])), min(255, max(0, g + tint[1])), min(255, max(0, b + tint[2]))))
    return bytes(px)


def flat(v=(20, 20, 24)):
    return bytes(v) * (W * H)


def mix(a, b, f):
    return bytes(round(x + (y - x) * f) for x, y in zip(a, b))


def fade(n=12, dt=1000 / 60, t_in=50.0, start=None, end=None):
    start = start or flat((0, 0, 0))
    end = end or scene()
    frames = [(0.0, start)]
    t = t_in + 30
    for k in range(1, n + 1):
        frames.append((t, mix(start, end, k / n)))
        t += dt
    for _ in range(3):
        frames.append((t, end))
        t += dt
    return frames


def kinds(res):
    return [f["kind"] for s in res["segments"] for f in s["flags"]]


class AnalyseTest(unittest.TestCase):
    def test_clean_fade_passes(self):
        res = A.analyse(fade(), [{"t_ms": 50.0, "label": "wake"}], {"budget_settle_ms": 500})
        seg = res["segments"][0]
        self.assertEqual(kinds(res), [])
        self.assertEqual(res["verdict"], "pass")
        self.assertAlmostEqual(seg["first_change_ms"], 30.0, delta=1)
        self.assertGreater(seg["settle_ms"], 150)
        self.assertEqual(seg["gaps"], [])
        self.assertLess(seg["worst_step_pct"], 15)

    def test_flash_frame_is_found(self):
        frames = fade()
        t, _ = frames[6]
        frames[6] = (t, flat((250, 250, 250)))        # one white frame mid-fade
        res = A.analyse(frames, [{"t_ms": 50.0}], {"budget_settle_ms": 500})
        flashes = [f for s in res["segments"] for f in s["flags"] if f["kind"] == "flash"]
        self.assertEqual(len(flashes), 1)
        self.assertEqual(flashes[0]["frame"], 6)
        self.assertEqual(res["verdict"], "fail")

    def test_two_frame_flash_is_found(self):
        frames = fade(n=16)
        for k in (7, 8):
            frames[k] = (frames[k][0], flat((240, 240, 240)))
        res = A.analyse(frames, [{"t_ms": 50.0}], {"budget_settle_ms": 500})
        self.assertIn("flash", kinds(res))

    def test_dropped_frame_gap(self):
        frames = fade()
        frames = frames[:5] + [(t + 100.0, rgb) for t, rgb in frames[5:]]   # 100 ms hole mid-fade
        res = A.analyse(frames, [{"t_ms": 50.0}], {"budget_settle_ms": 800})
        seg = res["segments"][0]
        self.assertEqual(len(seg["gaps"]), 1)
        self.assertEqual(seg["gaps"][0]["frame"], 5)
        self.assertGreater(seg["gaps"][0]["ms"], 100)
        self.assertEqual(res["verdict"], "warn")
        self.assertNotIn("flash", kinds(res))

    def test_duplicate_frames_while_moving(self):
        frames = fade()
        frames.insert(6, (frames[5][0] + 8, frames[5][1]))
        frames = frames[:7] + [(t + 16, rgb) for t, rgb in frames[7:]]
        seg = A.analyse(frames, [{"t_ms": 50.0}], {"budget_settle_ms": 800})["segments"][0]
        self.assertEqual(seg["duplicates"], [6])

    def test_background_over_foreground_is_blank(self):
        a, b = scene(), scene(shift=6)
        frames = [(0.0, a), (80.0, a), (96.0, flat()), (112.0, b), (128.0, b), (144.0, b)]
        res = A.analyse(frames, [{"t_ms": 60.0}])
        self.assertIn("blank", kinds(res))

    def test_colour_ground_under_a_fade(self):
        start, end = flat((0, 0, 0)), scene()
        frames = [(0.0, start)]
        purple = flat((22, 10, 26))
        for k in range(1, 11):
            f = k / 10
            frame = mix(start, end, f)
            if k <= 3:                               # the ground shows through early on
                frame = bytes(min(255, x + y) for x, y in zip(frame, purple))
            frames.append((60 + k * 16.7, frame))
        frames += [(260.0, end), (280.0, end)]
        res = A.analyse(frames, [{"t_ms": 50.0}], {"budget_settle_ms": 500})
        self.assertIn("colour_flash", kinds(res))

    def test_layout_jump(self):
        a, b = scene(), scene(shift=8)
        frames = [(0.0, a), (40.0, a), (80.0, a), (96.0, b), (112.0, b), (128.0, b)]
        res = A.analyse(frames, [{"t_ms": 60.0}])
        self.assertIn("layout_jump", kinds(res))

    def test_slow_slide_is_not_a_jump(self):
        frames = [(0.0, scene())]
        for k in range(1, 9):
            frames.append((40 + k * 16.7, scene(shift=k)))
        frames += [(200.0, scene(shift=8)), (220.0, scene(shift=8))]
        res = A.analyse(frames, [{"t_ms": 30.0}], {"budget_settle_ms": 500})
        self.assertNotIn("layout_jump", kinds(res))
        self.assertNotIn("flash", kinds(res))

    def test_late_step_is_not_a_flash(self):
        a, b = scene(), scene(tint=(40, 0, -30), block=False)
        frames = [(0.0, a), (100.0, a), (300.0, a), (500.0, a), (900.0, b), (950.0, b)]
        res = A.analyse(frames, [{"t_ms": 50.0}], {"budget_settle_ms": 2000, "budget_first_change_ms": 2000})
        self.assertNotIn("flash", kinds(res))
        self.assertAlmostEqual(res["segments"][0]["first_change_ms"], 850, delta=1)

    def test_content_swap_is_not_a_layout_jump(self):
        a = scene()
        b = bytes((x * 3 + 17) % 256 for x in range(W * H * 3))     # unrelated new content
        frames = [(0.0, a), (40.0, a), (80.0, a), (96.0, b), (112.0, b), (128.0, b)]
        self.assertNotIn("layout_jump", kinds(A.analyse(frames, [{"t_ms": 60.0}])))

    def test_no_response(self):
        frames = [(t, scene()) for t in (0.0, 100.0, 200.0, 300.0)]
        res = A.analyse(frames, [{"t_ms": 50.0}])
        self.assertEqual(kinds(res), ["no_response"])
        res = A.analyse(frames, [{"t_ms": 50.0, "expect_change": False}])
        self.assertEqual(res["verdict"], "pass")

    def test_segments_split_at_inputs(self):
        frames = fade(start=scene(), end=scene(tint=(0, 0, 0), block=False))
        later = [(400.0 + k * 16.7, scene(block=False)) for k in range(3)]
        res = A.analyse(frames + later, [{"t_ms": 50.0, "label": "a"}, {"t_ms": 390.0, "label": "b",
                                                                        "expect_change": False}],
                        {"budget_settle_ms": 500})
        self.assertEqual([s["label"] for s in res["segments"]], ["a", "b"])
        self.assertIsNotNone(res["segments"][0]["first_change_ms"])

    def test_flatten_repeat(self):
        steps = flatten([{"key": "UP"}, {"repeat": 3, "steps": [{"key": "DOWN"}]}, {"key": "BACK"}])
        self.assertEqual([s["key"] for s in steps], ["UP", "DOWN", "DOWN", "DOWN", "BACK"])


if __name__ == "__main__":
    unittest.main()
