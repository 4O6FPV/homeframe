"""tools/ci/ha_nightly.py: the nightly Home Assistant beta and dev run's helpers."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.ci import ha_nightly as hn

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" tests="3">
  <testcase classname="ha_tests.test_init" name="test_loads"/>
  <testcase classname="ha_tests.test_init" name="test_unloads"><failure message="boom"/></testcase>
  <testcase classname="ha_tests.test_services" name="test_send"><error message="setup"/></testcase>
</testsuite></testsuites>
"""


def result(channel: str, version: str, green: bool, failures: list[str] | None = None) -> dict:
    return {"channel": channel, "version": version, "green": green, "image": f"img:{channel}",
            "created": "2026-12-01 02:28:48+00:00", "core_ref": "abc123",
            "steps": {"ha_tests": {"status": "ok" if green else "fail", "tests": 3,
                                   "failed": 0 if green else len(failures or [])},
                      "contract": {"status": "ok", "tests": 17, "failed": 0}},
            "failures": failures or []}


class DepsTests(unittest.TestCase):
    def test_home_assistant_and_what_the_image_has_are_left_out(self) -> None:
        pyproject = {"project": {"dependencies": [
            "homeassistant==2026.12.0b3", "pytest==9.2.0", "pytest_asyncio==1.5.0",
            "Freezegun==1.5.5", "syrupy==7.0.2"]}}
        got = hn.missing_requirements(pyproject, {"pytest", "freezegun"})
        self.assertEqual(got, ["pytest_asyncio==1.5.0", "syrupy==7.0.2"])

    def test_requirement_names(self) -> None:
        self.assertEqual(hn.requirement_name('aiohasupervisor==0.8.1; extra == "bluetooth"'),
                         "aiohasupervisor")
        self.assertEqual(hn.requirement_name("respx>=0.23"), "respx")
        self.assertEqual(hn.canonical("Pytest_AsyncIO"), "pytest-asyncio")


class PyPITests(unittest.TestCase):
    def test_newest_release_takes_betas_not_dev(self) -> None:
        versions = ["2026.11.3", "2026.12.0b2", "2026.12.0b3", "2026.12.0b10", "2027.1.0.dev2026120101",
                    "2026.9.4", "0.7.1rc1"]
        self.assertEqual(hn.newest_release(versions), "2026.12.0b10")
        self.assertEqual(hn.newest_release(versions, include_dev=True), "2027.1.0.dev2026120101")
        self.assertEqual(hn.newest_release(["2026.12.0b3", "2026.12.0"]), "2026.12.0")
        self.assertIsNone(hn.newest_release(["nonsense"]))


class ResultTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_junit_failures_and_errors(self) -> None:
        (self.out / "ha_tests.xml").write_text(JUNIT)
        total, failed = hn.junit_failures(self.out / "ha_tests.xml")
        self.assertEqual(total, 3)
        self.assertEqual(failed, ["ha_tests.test_init::test_unloads", "ha_tests.test_services::test_send"])
        self.assertEqual(hn.junit_failures(self.out / "missing.xml"), (0, []))

    def test_channel_result(self) -> None:
        (self.out / "ha_tests.xml").write_text(JUNIT)
        r = hn.channel_result(self.out, {"channel": "beta", "version": "2026.12.0b3"},
                              {"ha_tests": "fail", "contract": "fail"})
        self.assertFalse(r["green"])
        self.assertEqual(r["steps"]["ha_tests"], {"status": "fail", "tests": 3, "failed": 2})
        # A step red with no failing test (Home Assistant never started) is named.
        self.assertIn("contract: failed before any test failed (see contract.log)", r["failures"])
        self.assertIn("ha_tests: ha_tests.test_init::test_unloads", r["failures"])

    def test_cli_writes_result_json_and_exits_on_red(self) -> None:
        meta = json.dumps({"channel": "dev", "version": "2027.1.0.dev2026120101"})
        self.assertEqual(hn.main(["result", str(self.out), "--meta", meta, "--step", "ha_tests=ok"]), 0)
        self.assertTrue(json.loads((self.out / "result.json").read_text())["green"])
        self.assertEqual(hn.main(["result", str(self.out), "--meta", meta, "--step", "ha_tests=fail"]), 1)


class ReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write(self, *results: dict) -> None:
        for r in results:
            d = self.root / "results" / f"ha-nightly-{r['channel']}"
            d.mkdir(parents=True)
            (d / "result.json").write_text(json.dumps(r))

    def report(self, expect: str = "beta,dev") -> str:
        out = self.root / "report"
        hn.main(["report", str(self.root / "results"), "--out", str(out), "--expect", expect,
                 "--run-url", "https://example.invalid/run/1"])
        return (out / "verdict").read_text().strip()

    def test_all_green_names_the_beta_on_the_badge(self) -> None:
        self.write(result("beta", "2026.12.0b3", True), result("dev", "2027.1.0.dev2026120101", True))
        self.assertEqual(self.report(), "green")
        badge = json.loads((self.root / "report/ha-compat.json").read_text())
        self.assertEqual(badge, {"schemaVersion": 1, "label": "works with Home Assistant",
                                 "message": "2026.12.0b3", "color": "41BDF5",
                                 "namedLogo": "homeassistant"})

    def test_dev_red_beta_green_is_red_but_the_badge_still_moves(self) -> None:
        self.write(result("beta", "2026.12.0b3", True),
                   result("dev", "2027.1.0.dev2026120101", False, ["ha_tests: t::a"]))
        self.assertEqual(self.report(), "red")
        self.assertTrue((self.root / "report/ha-compat.json").exists())
        title = (self.root / "report/issue-title.txt").read_text()
        self.assertEqual(title.strip(), "Home Assistant dev 2027.1.0.dev2026120101: Homeframe's tests fail")
        body = (self.root / "report/issue.md").read_text()
        self.assertIn("- `ha_tests: t::a`", body)
        self.assertIn("https://example.invalid/run/1", body)
        self.assertIn("| beta | 2026.12.0b3 | ok (3/3) | ok (17/17) | green |", body)

    def test_beta_red_keeps_the_last_green_badge(self) -> None:
        self.write(result("beta", "2026.12.0b4", False, ["contract: x"]),
                   result("dev", "2027.1.0.dev2026120101", True))
        self.assertEqual(self.report(), "red")
        self.assertFalse((self.root / "report/ha-compat.json").exists())

    def test_a_channel_without_a_result_is_red(self) -> None:
        self.write(result("beta", "2026.12.0b3", True))
        self.assertEqual(self.report(), "red")
        self.assertIn("the job failed before it wrote a result", (self.root / "report/issue.md").read_text())

    def test_long_failure_lists_are_cut(self) -> None:
        names = [f"ha_tests: t::{i}" for i in range(hn.MAX_FAILURES + 5)]
        self.write(result("beta", "2026.12.0b3", False, names))
        self.report(expect="beta")
        body = (self.root / "report/issue.md").read_text()
        self.assertIn("- and 5 more", body)
        self.assertNotIn(f"t::{hn.MAX_FAILURES}`", body)


if __name__ == "__main__":
    unittest.main()
