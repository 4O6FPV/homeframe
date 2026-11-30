"""tools/uiqa/fidelity.py: the judgements on captured frames (no panel needed)."""
import unittest

from tools.uiqa import fidelity as F


def frame(v, w=96, h=54):
    return w, h, bytes([v]) * (w * h)


class Judge(unittest.TestCase):
    def test_cells_are_means(self):
        w, h, d = frame(100)
        c = F.cells(w, h, d, gw=4, gh=3)
        self.assertEqual(len(c), 12)
        self.assertTrue(all(abs(x - 100) < 1e-9 for x in c))

    def test_a_monotonic_fade_is_no_blink(self):
        series = [[float(v)] * 12 for v in (40, 60, 90, 120, 124, 124)]
        self.assertEqual(max(F.blinks(series, set())), 0.0)

    def test_a_frame_unlike_both_neighbours_is_a_blink(self):
        series = [[float(v)] * 12 for v in (120, 120, 20, 120, 120)]
        self.assertEqual(F.blinks(series, set())[2], 100.0)

    def test_masked_cells_are_not_judged(self):
        series = [[120.0] * 12 for _ in range(3)]
        series[1] = [20.0] * 6 + [120.0] * 6
        self.assertEqual(F.blinks(series, set(range(6)))[1], 0.0)

    def test_end_time_is_when_it_reached_the_end_and_stayed(self):
        series = [[float(v)] * 4 for v in (40, 124, 60, 124, 124)]
        times = [10.0, 10.1, 10.2, 10.3, 10.4]
        self.assertEqual(F.end_time(times, series, set(), 10.0), 300)

    def test_masked_maps_rects_to_cells(self):
        m = F.masked([[0.0, 0.0, 0.5, 0.5]], gw=4, gh=4)
        self.assertIn(0, m)
        self.assertNotIn(15, m)


if __name__ == "__main__":
    unittest.main()
