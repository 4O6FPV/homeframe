"""tools/ci/ha_harness.py: is the per-push Home Assistant harness pin current?"""

from __future__ import annotations

import unittest
from pathlib import Path

from tools.ci import ha_harness as hh

ROOT = Path(__file__).resolve().parents[3]


class PinTests(unittest.TestCase):
    def test_reads_the_pin(self) -> None:
        self.assertEqual(hh.pinned_version("# a comment\npytest-homeassistant==2026.12.0\n"), "2026.12.0")
        self.assertEqual(hh.pinned_version("pytest-homeassistant == 2026.12.1  # why\n"), "2026.12.1")

    def test_a_range_or_the_older_harness_is_no_pin(self) -> None:
        self.assertIsNone(hh.pinned_version("pytest-homeassistant>=2026.12.0\n"))
        self.assertIsNone(hh.pinned_version("pytest-homeassistant-custom-component==0.13.316\n"))

    def test_the_repository_pins_a_stable_release(self) -> None:
        pinned = hh.pinned_version((ROOT / "ha_tests" / "requirements.txt").read_text(encoding="utf-8"))
        self.assertIsNotNone(pinned)
        self.assertIsNotNone(hh.release(pinned))


class NewestTests(unittest.TestCase):
    def test_betas_empty_and_yanked_releases_do_not_count(self) -> None:
        releases = {
            "2026.11.3": [{"yanked": False}],
            "2026.12.0": [{"yanked": False}],
            "2026.9.4": [{"yanked": False}],
            "2027.1.0b2": [{"yanked": False}],
            "2027.1.0": [],
            "2027.2.0": [{"yanked": True}],
        }
        self.assertEqual(hh.newest_stable(releases), "2026.12.0")
        self.assertIsNone(hh.newest_stable({}))


class VerdictTests(unittest.TestCase):
    def test_behind_counts_months_across_the_year(self) -> None:
        self.assertEqual(hh.releases_behind("2026.12.0", "2026.12.4"), 0)
        self.assertEqual(hh.releases_behind("2026.12.0", "2027.1.0"), 1)
        self.assertEqual(hh.releases_behind("2026.12.3", "2027.2.0"), 2)
        self.assertEqual(hh.releases_behind("2026.2.3", "2026.12.0"), 10)
        self.assertIsNone(hh.releases_behind("2026.12.0b1", "2026.12.0"))

    def test_current_or_only_a_patch_behind_is_ok(self) -> None:
        self.assertEqual(hh.verdict("2026.12.0", "2026.12.0")[0], "ok")
        self.assertEqual(hh.verdict("2026.12.0", "2026.12.4")[0], "ok")
        self.assertEqual(hh.verdict("2027.1.0", "2026.12.4")[0], "ok")

    def test_one_release_behind_warns(self) -> None:
        level, text = hh.verdict("2026.12.0", "2027.1.0")
        self.assertEqual(level, "warning")
        self.assertIn("1 release behind", text)

    def test_more_than_one_behind_is_red(self) -> None:
        level, text = hh.verdict("2026.12.0", "2027.2.1")
        self.assertEqual(level, "error")
        self.assertIn("2 releases behind", text)
        self.assertEqual(hh.verdict("2026.2.3", "2026.12.0")[0], "error")

    def test_no_pin_or_a_beta_pin_is_red(self) -> None:
        self.assertEqual(hh.verdict(None, "2026.12.0")[0], "error")
        self.assertEqual(hh.verdict("2026.12.0b3", "2026.12.0")[0], "error")

    def test_pypi_away_is_a_warning(self) -> None:
        self.assertEqual(hh.verdict("2026.12.0", None)[0], "warning")


if __name__ == "__main__":
    unittest.main()
