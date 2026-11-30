"""The un-themed surface check's verdict (tools/uiqa/crawl/themecheck.py).
`python3 -m unittest tools.uiqa.tests.test_themecheck`."""

import unittest

from tools.uiqa.crawl.themecheck import compare


class Unthemed(unittest.TestCase):
    def test_a_colour_that_did_not_change_is_reported(self):
        a = {
            "div.hd-sheet#1": {
                "color": "rgb(255, 255, 255)",
                "bg": "rgb(22, 20, 30)",
                "label": "House",
            }
        }
        b = {
            "div.hd-sheet#1": {
                "color": "rgb(20, 20, 20)",
                "bg": "rgb(22, 20, 30)",
                "label": "House",
            }
        }
        fails = compare(a, b)
        self.assertEqual(len(fails), 1)
        self.assertIn("bg rgb(22, 20, 30)", fails[0])

    def test_themed_elements_pass(self):
        a = {
            "x#1": {
                "color": "rgb(1, 1, 1)",
                "font": "Atkinson",
                "radius": "14px",
                "bg": "rgb(255, 255, 255)",
            }
        }
        b = {
            "x#1": {
                "color": "rgb(9, 9, 9)",
                "font": "Fredoka",
                "radius": "26px",
                "bg": "rgb(30, 30, 60)",
            }
        }
        self.assertEqual(compare(a, b), [])

    def test_code_faces_round_corners_and_missing_elements_are_not_judged(self):
        a = {
            "x#1": {
                "font": "ui-monospace, monospace",
                "radius": "50%",
                "bg": "rgb(1, 1, 1)",
            },
            "gone#1": {"color": "rgb(1, 1, 1)"},
        }
        b = {
            "x#1": {
                "font": "ui-monospace, monospace",
                "radius": "50%",
                "bg": "rgb(2, 2, 2)",
            }
        }
        self.assertEqual(compare(a, b), [])
        self.assertEqual(
            compare(
                {"p#1": {"radius": "999px", "edge": "red"}},
                {"p#1": {"radius": "999px", "edge": "blue"}},
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
