"""The grid board's un-themed check (tools/uiqa/crawl/boardcheck.py).
`python3 -m unittest tools.uiqa.tests.test_boardcheck`."""

import unittest

from tools.uiqa.crawl.boardcheck import DEVICES, judged


class GridAllow(unittest.TestCase):
    def test_a_calendar_rail_keeps_its_calendars_colour(self):
        fail = "bg rgb(163, 113, 247) on div.hd-cal>li.hd-cal__event>span.hd-cal__event-rail#1 ('')"
        self.assertEqual(judged([fail]), [])

    def test_anything_else_unthemed_is_still_reported(self):
        fail = "bg rgb(255, 255, 255) on div.hd-widget>div.hd-tile#1 ('Kitchen lights')"
        self.assertEqual(judged([fail]), [fail])

    def test_the_devices_the_check_draws(self):
        self.assertEqual(set(DEVICES), {"wall", "tablet", "tv", "phone"})
        self.assertTrue(DEVICES["phone"]["mobile"])


if __name__ == "__main__":
    unittest.main()
