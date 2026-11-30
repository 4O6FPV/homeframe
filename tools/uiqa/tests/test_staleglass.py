"""The stale-glass verdict (tools/uiqa/staleglass.py) on synthetic frames.
`python3 -m unittest tools.uiqa.tests.test_staleglass`."""
import unittest

from tools.uiqa import staleglass as S


def frame(value=40, box=None, box_value=140):
    px = bytearray([value]) * (S.W * S.H)
    if box:
        x0, y0, x1, y1 = box
        for y in range(y0, y1):
            for x in range(x0, x1):
                px[y * S.W + x] = box_value
    return bytes(px)


class Verdict(unittest.TestCase):
    def test_the_same_glass_is_ok(self):
        self.assertEqual(S.verdict(frame(), frame(), frame(), set())["verdict"], "ok")

    def test_a_ghost_healed_by_a_new_frame_is_stale(self):
        ghost = frame(box=(64, 32, 192, 112))  # the menu, half drawn, on glass A only
        res = S.verdict(ghost, frame(), frame(), set())
        self.assertEqual(res["verdict"], "STALE")
        self.assertGreater(res["cells_a"], 100)

    def test_a_ghost_that_stays_is_a_mismatch(self):
        ghost = frame(box=(64, 32, 192, 112))
        self.assertEqual(S.verdict(ghost, frame(), ghost, set())["verdict"], "MISMATCH")

    def test_live_regions_are_masked(self):
        clock = frame(box=(0, 0, 32, 16))  # a minute turned between the captures
        mask = S.masked([[0, 0, 32 / S.W, 16 / S.H]])
        self.assertEqual(S.verdict(clock, frame(), frame(), mask)["verdict"], "ok")


if __name__ == "__main__":
    unittest.main()
