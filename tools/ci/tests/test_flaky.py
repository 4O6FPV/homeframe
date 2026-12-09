"""scripts/ci_flaky.py: what a failed step retries, once, and what it never retries."""

from __future__ import annotations

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("ci_flaky", REPO / "scripts/ci_flaky.py")
ci_flaky = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_flaky)

PYTEST = """\
tests/unit/test_a.py ..F.
=========================== short test summary info ============================
FAILED tests/integration/test_pairing_api.py::test_a_failed_claim - AssertionError: 1 != 2
FAILED tests/integration/test_pairing_api.py::test_rate[ipv6] - assert False
ERROR tests/unit/test_b.py::test_c - RuntimeError
2 failed, 1 error, 300 passed in 40.1s
"""

VITEST = """\
 \x1b[31mFAIL\x1b[39m  src/component-names.test.js > component root class names > are not claimed
 FAIL  src/pages/window-event.test.js > the event sheet > deletes this and following
 FAIL  src/pages/window-event.test.js > the event sheet > another
     × deletes this and following, or every one 55ms
 Test Files  2 failed | 400 passed (402)
"""

CRAWL = """\
== pocket: 29 surfaces, 34 presses, 0 sequences, 0 failures, 0 known, 166 s, host load 9.2
== pocket@arranged: 28 surfaces, 31 presses, 0 sequences, 1 failures, 0 known, 151 s, host load 14.6
   LONG House#1 > Rooms: 365 ms task, frames at 16.7 ms
== theme-artifact (day and night): 24 surfaces, 0 failures, 0 known, 98 s
== phone-music: 1 failures, 0 known, 185 s
UIQA-CRAWL RED
BOARDCHECK GREEN
THEMECHECK GREEN
"""


class RetryTests(unittest.TestCase):
    def test_pytest_retries_the_failed_ids(self) -> None:
        self.assertEqual(ci_flaky.retry("pytest-backend", PYTEST), [
            "tests/integration/test_pairing_api.py::test_a_failed_claim",
            "tests/integration/test_pairing_api.py::test_rate[ipv6]",
            "tests/unit/test_b.py::test_c"])

    def test_many_pytest_failures_are_broken_not_flaky(self) -> None:
        many = "".join(f"FAILED tests/test_{i}.py::t - x\n" for i in range(30))
        self.assertIsNone(ci_flaky.retry("pytest-backend", many))

    def test_vitest_retries_the_failed_files_once_each(self) -> None:
        self.assertEqual(ci_flaky.retry("vitest-clock", VITEST),
                         ["src/component-names.test.js", "src/pages/window-event.test.js"])

    def test_a_vitest_failure_named_with_its_project_is_the_file(self) -> None:
        # frontend/vitest.config.js has two projects, so vitest writes which one.
        log = (" FAIL  |vm| src/a.test.js > a > b\n"
               " \x1b[31mFAIL\x1b[39m  |own-process| runtime/main.test.js > boots\n"
               " FAIL  |vm| src/a.test.js > a > c\n")
        self.assertEqual(ci_flaky.retry("vitest", log), ["src/a.test.js", "runtime/main.test.js"])

    def test_the_crawl_retries_the_boards_that_failed(self) -> None:
        self.assertEqual(ci_flaky.retry("uiqa-crawl", CRAWL), ["pocket", "phone"])

    def test_the_crawl_never_retries_colors(self) -> None:
        self.assertIsNone(ci_flaky.retry("uiqa-crawl", CRAWL.replace("THEMECHECK GREEN", "THEMECHECK RED")))
        theme = CRAWL.replace("theme-artifact (day and night): 24 surfaces, 0 failures",
                              "theme-artifact (day and night): 24 surfaces, 2 failures")
        self.assertIsNone(ci_flaky.retry("uiqa-crawl", theme))

    def test_a_crawl_stopped_after_its_first_phase_is_not_retried(self) -> None:
        # The jobs red in the last crawl were red again and the rest never ran
        # (gate.py --first): a retry of those boards must not make the step green.
        stopped = CRAWL.replace("UIQA-CRAWL RED\n", "UIQA-CRAWL RED (stopped after the jobs red in the last crawl: 40 job(s) not run)\n")
        self.assertNotEqual(stopped, CRAWL)
        self.assertIsNone(ci_flaky.retry("uiqa-crawl", stopped))

    def test_a_crawl_red_with_no_board_named_is_not_retried(self) -> None:
        self.assertIsNone(ci_flaky.retry("uiqa-crawl", "XPASS KNOWN-12 no longer seen\nUIQA-CRAWL RED\n"))

    def test_the_whole_step_only_when_the_host_failed_it(self) -> None:
        self.assertEqual(ci_flaky.retry("admin-crawl", "requests: Connection reset by peer\n"), ["all"])
        self.assertEqual(ci_flaky.retry("android-tv", "Gradle build daemon disappeared unexpectedly\n"), ["all"])
        self.assertIsNone(ci_flaky.retry("admin-crawl", "Timeout 30000ms exceeded waiting for selector\n"))
        self.assertIsNone(ci_flaky.retry("admin-crawl", "AssertionError: contrast 3.1 < 4.5\n"))

    def test_deterministic_steps_are_never_retried(self) -> None:
        for step in ("ruff", "eslint", "tsc", "demo-drift", "notices", "check-private", "docs-site"):
            with self.subTest(step):
                self.assertIsNone(ci_flaky.retry(step, "Connection reset\nFAILED tests/x.py::y\n"))

    def test_the_cli(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".log") as fh:
            fh.write(PYTEST)
            fh.flush()
            run = subprocess.run(["python3", str(REPO / "scripts/ci_flaky.py"), "retry", "pytest-agent", fh.name],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0)
            self.assertEqual(len(run.stdout.splitlines()), 3)
            run = subprocess.run(["python3", str(REPO / "scripts/ci_flaky.py"), "retry", "ruff", fh.name],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)


class CiShTests(unittest.TestCase):
    def test_a_flaky_step_is_said_logged_and_not_red(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('status=FLAKY', script)
        self.assertIn('"$STATE/flaky.log"', script)
        self.assertIn("FLAKY:", script)
        # Only "fail" makes a run red.
        self.assertIn("""*'"status":"fail"'*) RED=1""", script)


if __name__ == "__main__":
    unittest.main()
