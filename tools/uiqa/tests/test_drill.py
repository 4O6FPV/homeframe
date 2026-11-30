"""The network-drop drill's verdict (tools/uiqa/drill.py)."""
from __future__ import annotations

import unittest

from tools.uiqa.drill import judge

T0 = 1_000_000.0  # epoch seconds the network is cut


def tl(*rows):
    """(seconds after the cut, state, pill[, extra]) -> the recorder's timeline."""
    out = []
    for row in rows:
        at, state, pill, *extra = row
        sample = {"href": "https://h/dashboards/desk", "state": state, "pill": pill, "white": False}
        if extra:
            sample.update(extra[0])
        out.append([int((T0 + at) * 1000), sample])
    return out


class JudgeTest(unittest.TestCase):
    def test_a_calm_drop_and_return_passes(self):
        r = judge(tl((0, "connected", ""), (0.5, "disconnected", ""), (5.5, "connecting", "Reconnecting…"),
                     (16, "disconnected", "Reconnecting… · as of 11:25 pm"),
                     (30.4, "connecting", "Reconnecting… · as of 11:25 pm"), (31, "connected", "")), T0, T0 + 30)
        self.assertEqual(r["verdict"], "pass", r["problems"])
        self.assertEqual(r["recovered_after_online_s"], 1.0)
        self.assertEqual(r["pill_after_down_s"], 5.0)

    def test_the_pill_flipping_its_wording_between_tries_fails(self):
        r = judge(tl((0, "connected", ""), (0.5, "disconnected", ""), (16, "disconnected", "Offline since 11:25 pm"),
                     (17, "connecting", "Reconnecting… · as of 11:25 pm"), (18, "disconnected", "Offline since 11:25 pm"),
                     (31, "connected", "")), T0, T0 + 30)
        self.assertEqual(r["verdict"], "fail")
        self.assertIn("wording", " ".join(r["problems"]))

    def test_no_pill_for_a_long_silence_fails(self):
        r = judge(tl((0, "connected", ""), (0.5, "disconnected", ""), (29, "connecting", ""), (31, "connected", "")),
                  T0, T0 + 30)
        self.assertIn("no Reconnecting pill", " ".join(r["problems"]))

    def test_a_blip_shorter_than_the_quiet_wait_needs_no_pill(self):
        r = judge(tl((0, "connected", ""), (0.5, "disconnected", ""), (3.2, "connected", "")), T0, T0 + 3)
        self.assertEqual(r["verdict"], "pass", r["problems"])

    def test_an_error_page_a_white_glass_or_a_reload_fails(self):
        r = judge(tl((0, "connected", ""), (2, "", "", {"href": "chrome-error://chromewebdata/"}),
                     (3, "", "", {"white": True}), (31, "connected", "")), T0, T0 + 30, marker_kept=False)
        text = " ".join(r["problems"])
        self.assertIn("error page", text)
        self.assertIn("white", text)
        self.assertIn("reloaded", text)

    def test_a_slow_return_fails(self):
        r = judge(tl((0, "connected", ""), (0.5, "disconnected", ""), (6, "connecting", "Reconnecting…"),
                     (45, "connected", "")), T0, T0 + 30)
        self.assertIn("after the network", " ".join(r["problems"]))


if __name__ == "__main__":
    unittest.main()
