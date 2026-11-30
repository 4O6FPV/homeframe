"""uiqa progress smoothness on synthetic edges: python3 -m unittest tools.uiqa.tests.test_progress"""
import unittest

from tools.uiqa import progress as P

RATE = 5.0 / 1000   # px per ms (a 200 s track over 1000 px)


def smooth(seconds=10, fps=60, x0=100.0):
    return [(k * 1000 / fps, x0 + RATE * k * 1000 / fps) for k in range(int(seconds * fps))]


def stepped(seconds=10, fps=60, x0=100.0):
    """Moves once a second (a 1 Hz tick with no glide)."""
    return [(t, x0 + RATE * 1000 * int(t // 1000)) for t, _ in smooth(seconds, fps, x0)]


class ProgressTest(unittest.TestCase):
    def test_a_steady_bar_passes(self):
        r = P.analyse(smooth(), width=1000)
        self.assertEqual(r["verdict"], "pass", r["flags"][:3])
        self.assertLess(r["jitter_p95_ms"], 5)
        self.assertAlmostEqual(r["rate_px_per_s"], 5.0, places=1)

    def test_a_once_a_second_bar_stalls_and_jumps(self):
        r = P.analyse(stepped(), width=1000)
        self.assertGreaterEqual(r["counts"]["stall"], 8)
        self.assertGreaterEqual(r["counts"]["jump"], 8)
        self.assertEqual(r["verdict"], "fail")

    def test_a_push_that_moves_it_back_is_backward(self):
        s = smooth()
        s = [(t, x - 3.0 if t > 4000 else x) for t, x in s]
        r = P.analyse(s, width=1000)
        self.assertEqual(r["counts"]["backward"], 1)

    def test_a_track_change_splits_rather_than_flags(self):
        s = smooth(5, x0=600.0) + [(5000 + t, 2 + RATE * t) for t, _ in smooth(5)]
        r = P.analyse(s, width=1000)
        self.assertEqual(r["pieces"], 2)
        self.assertEqual(r["counts"]["backward"], 0)

    def test_a_glide_restarted_by_pushes_is_uneven(self):
        # speeds of 0.6x and 1.4x alternating each second: the old 1 s transition retargeted
        s, x = [], 100.0
        for k in range(600):
            speed = 0.6 if (k // 60) % 2 else 1.4
            x += RATE * speed * 1000 / 60
            s.append((k * 1000 / 60, x))
        r = P.analyse(s, width=1000, duration_s=200)
        self.assertGreater(r["counts"]["uneven"], 0)

    def test_screenrecord_frames_only_on_change(self):
        # a frame per second (the screen changed once a second): stalls between them
        s = [(k * 1000.0, 100 + RATE * 1000 * k) for k in range(11)]
        r = P.analyse(s, width=1000)
        self.assertGreaterEqual(r["counts"]["stall"], 9)


if __name__ == "__main__":
    unittest.main()
