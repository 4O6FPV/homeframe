"""The outage checks' own verdicts (tools/uiqa/crawl/outage.py, #134)."""
from __future__ import annotations

import unittest

from tools.uiqa.crawl.outage import clock_texts, judge_offline, next_minute_epoch_ms

T0 = 1_800_000_000.0


def sample(pill="", state="disconnected", marker="m", **extra):
    out = {"href": "http://homeframe.lan:8080/dashboards/bedroom", "pill": pill, "state": state,
           "ring": False, "text": "6:30", "error": False, "blank": False, "marker": marker}
    out.update(extra)
    return out


class JudgeOffline(unittest.TestCase):
    def test_a_calm_reconnect_passes(self):
        tl = [(T0 + 1, sample()), (T0 + 6, sample("Reconnecting…")),
              (T0 + 16, sample("Reconnecting… · as of 6:29 AM")),
              (T0 + 130, sample("Offline since 6:29 AM — showing last known state"))]
        self.assertEqual(judge_offline(tl, T0, "m"), [])

    def test_too_slow_to_say_so(self):
        tl = [(T0 + 12, sample("Reconnecting…"))]
        fails = judge_offline(tl, T0, "m")
        self.assertTrue(any("within" in f for f in fails), fails)

    def test_error_page_blank_and_reload_fail(self):
        tl = [(T0 + 2, sample("Reconnecting…")), (T0 + 3, sample(error=True)),
              (T0 + 4, sample(blank=True)), (T0 + 5, sample(marker="other"))]
        fails = " | ".join(judge_offline(tl, T0, "m"))
        self.assertIn("error page", fails)
        self.assertIn("blank", fails)
        self.assertIn("reloaded", fails)

    def test_a_flip_between_wordings_fails(self):
        tl = [(T0 + 2, sample("Reconnecting…")), (T0 + 3, sample("Home Assistant isn't answering")),
              (T0 + 4, sample("Reconnecting…"))]
        self.assertTrue(any("flipped" in f for f in judge_offline(tl, T0, "m")))

    def test_samples_before_the_stop_do_not_count(self):
        tl = [(T0 - 5, sample(error=True)), (T0 + 2, sample("Reconnecting…"))]
        self.assertEqual(judge_offline(tl, T0, "m"), [])


class Times(unittest.TestCase):
    def test_next_minute_leaves_a_lead(self):
        at = next_minute_epoch_ms(T0 + 30)  # T0 is a whole minute
        self.assertEqual(at % 60_000, 0)
        self.assertGreaterEqual(at / 1000 - (T0 + 30), 45)
        self.assertLess(at / 1000 - (T0 + 30), 120)

    def test_clock_texts_both_hours(self):
        texts = clock_texts(T0, "UTC")
        # 1_800_000_000 is 2027-01-15 08:00 UTC.
        self.assertIn("8:00", texts)
        self.assertIn("08:00", texts)


if __name__ == "__main__":
    unittest.main()
