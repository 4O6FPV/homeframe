"""scripts/ci_report.py: a run's one report (its red steps' findings, FLAKY, WARN,
what was reused and what was not run), and the last red crawl's jobs."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from tools.ci.tests.test_reuse import ReuseCase, iso

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts"))
_spec = importlib.util.spec_from_file_location("ci_report", REPO / "scripts/ci_report.py")
ci_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_report)

POP = "INV Front door#1 > Back yard: IMG-POP hd-camera__frame > hd-camera__still ({id}) drawn before it loaded"
FIRST = f"""\
uiqa: 55 jobs, up to 12 at once as the host has room
[kitchen] some crawl output
== kitchen: 29 surfaces, 34 presses, 25 sequences, 0 failures, 0 known, 281 s, host load 15.9
== kitchen@larger-text: 29 surfaces, 34 presses, 0 sequences, 1 failures, 0 known, 158 s, host load 10.2
   {POP.format(id="325/184c1ed0")}
== kitchen@rtl: 29 surfaces, 34 presses, 0 sequences, 0 failures, 2 known, 212 s, host load 18.1
   WARN-GHOST House#1 > Shopping list (back): over 400 ms at the first try, still drawn 193.6 ms (tries [477.3, 156.5])
   WARN-GHOST House#1 > Recipes (back): over 400 ms at the first try, still drawn 205.9 ms (tries [438.6, 200.9])
== phone@rtl: 41 surfaces, 45 presses, 0 sequences, 1 failures, 0 known, 230 s, host load 17.0
   FIT House#1 > Music: overlap [["a", "b"]]
== theme-artifact (day and night): 24 surfaces, 0 failures, 0 known, 99 s
== phone-music: 0 failures, 0 known, 190 s
UIQA-CRAWL RED
== grid wall: 111 elements compared, 0 failures (un-themed, A11Y, FOCUS)
BOARDCHECK GREEN
"""
RETRY = f"""\
== kitchen: 29 surfaces, 34 presses, 25 sequences, 0 failures, 0 known, 283 s, host load 9.7
== kitchen@larger-text: 29 surfaces, 34 presses, 0 sequences, 1 failures, 0 known, 159 s, host load 11.5
   {POP.format(id="861/d964a11e")}
== phone@rtl: 41 surfaces, 45 presses, 0 sequences, 0 failures, 0 known, 228 s, host load 12.0
UIQA-CRAWL RED
"""


class ParseTests(ReuseCase):
    def test_a_finding_is_a_job_a_surface_and_a_check(self) -> None:
        got = ci_report.crawl_findings(FIRST)
        self.assertEqual(list(got["jobs"]), ["kitchen", "kitchen@larger-text", "kitchen@rtl", "phone@rtl",
                                             "theme-artifact", "phone-music", "grid wall"])
        pop, fit = got["red"]
        self.assertEqual((pop["job"], pop["board"], pop["variant"], pop["check"], pop["surface"], pop["load"]),
                         ("kitchen@larger-text", "kitchen", "larger-text", "INV IMG-POP", "Front door#1 > Back yard", "10.2"))
        self.assertTrue(pop["detail"].startswith("hd-camera__frame > hd-camera__still"))
        self.assertEqual((fit["check"], fit["surface"]), ("FIT", "House#1 > Music"))
        self.assertEqual([w["check"] for w in got["warn"]], ["WARN-GHOST", "WARN-GHOST"])
        self.assertEqual(ci_report.crawl_findings("== kitchen: 1 surfaces, 0 failures\n")["red"], [])
        self.assertEqual(ci_report.crawl_findings(FIRST.replace("== kitchen:", "== kitchen:"))["jobs"]["kitchen"], "15.9")

    def test_the_first_try_and_the_retry_fold_into_one_line(self) -> None:
        tries = [("first try", ci_report.crawl_findings(FIRST)["red"]), ("retry", ci_report.crawl_findings(RETRY)["red"])]
        got = ci_report.fold(tries)
        self.assertEqual([(f["job"], f["check"], f["seen"]) for f in got],
                         [("kitchen@larger-text", "INV IMG-POP", ["first try", "retry"]),
                          ("phone@rtl", "FIT", ["first try"])])

    def test_a_crawl_stopped_after_its_first_phase_names_what_did_not_run(self) -> None:
        text = RETRY + "uiqa: phase 1 is red: the other 3 job(s) were not run: kitchen phone theme-mono\n"
        self.assertEqual(ci_report.crawl_findings(text)["not_run"], ["kitchen", "phone", "theme-mono"])

    def test_other_steps_name_their_failed_tests_or_their_last_lines(self) -> None:
        self.assertEqual(ci_report.plain_findings("pytest-backend", "x\nFAILED tests/a.py::t - boom\nFAILED tests/a.py::t - boom\n1 failed\n"),
                         ["FAILED tests/a.py::t - boom"])
        self.assertEqual(ci_report.plain_findings("vitest", " FAIL  src/a.test.js > a > b\n Test Files 1 failed\n"),
                         ["FAIL  src/a.test.js > a > b"])
        self.assertEqual(ci_report.plain_findings("ruff", "a\n\nb\n"), ["a", "b"])
        self.assertEqual(ci_report.plain_findings("ruff", ""), ["(its log is empty)"])


class ReportTests(ReuseCase):
    def setUp(self) -> None:
        super().setUp()
        self.sha = self.repo.git("rev-parse", "HEAD")
        self.logs = self.state / "logs" / self.sha
        self.logs.mkdir(parents=True)

    def run_record(self, steps: list[dict], **kw) -> Path:
        rec = self.record(self.sha, result="red", green_for_sha=False, steps=steps, seconds=1500,
                          runner={"host": "runner", "lane": 2}, **kw)
        path = self.state / "runs" / f"{rec['sha']}.json"
        return path

    def test_one_block_for_a_red_run(self) -> None:
        (self.logs / "uiqa-crawl.first-try.log").write_text(FIRST)
        (self.logs / "uiqa-crawl.retry.log").write_text(RETRY)
        (self.logs / "uiqa-crawl.log").write_text(FIRST + RETRY)
        (self.logs / "pytest-backend.log").write_text("FAILED tests/a.py::t - boom\n1 failed\n")
        (self.logs / "vitest.first-try.log").write_text(" FAIL  src/a.test.js > a > b\n")
        (self.logs / "vitest.retry.log").write_text(" Test Files  1 passed\n")
        (self.logs / "crawl-prev.json").write_text(json.dumps({
            "sha": "a" * 40, "finished": iso(2), "jobs": ["kitchen@larger-text", "phone@rtl", "kitchen@kid", "pocket"],
            "findings": [{"job": "kitchen@larger-text", "check": "INV IMG-POP", "surface": "Front door#1 > Garden",
                          "detail": "hd-camera__still drawn before it loaded", "load": "16.0", "seen": ["first try", "retry"]}]}))
        steps = [{"name": "check-private", "status": "ok", "seconds": 1},
                 {"name": "pytest-backend", "status": "fail", "seconds": 300},
                 {"name": "vitest", "status": "flaky", "seconds": 90},
                 {"name": "uiqa-crawl", "status": "fail", "seconds": 1100},
                 {"name": "android-tv", "status": "reused", "seconds": 0, "from_tree": "b" * 40, "from_sha": "c" * 40,
                  "when": iso(3), "by": "step credit"},
                 {"name": "demo-site", "status": "skipped", "seconds": 0, "why": "npm-deps is red: no node_modules to run it with"}]
        text = ci_report.write(self.run_record(steps), self.logs)
        self.assertEqual(text, (self.logs / "report.txt").read_text())
        rep = json.loads((self.logs / "report.json").read_text())
        self.assertEqual([e["step"] for e in rep["red"]], ["pytest-backend", "uiqa-crawl"])
        crawl = rep["red"][1]
        self.assertTrue(crawl["retried"])
        self.assertEqual([(f["job"], f["check"], f["seen"]) for f in crawl["findings"]],
                         [("kitchen@larger-text", "INV IMG-POP", ["first try", "retry"]), ("phone@rtl", "FIT", ["first try"])])
        self.assertEqual(rep["red"][0]["lines"], ["FAILED tests/a.py::t - boom"])
        self.assertEqual(rep["flaky"][0]["lines"], ["FAIL  src/a.test.js > a > b"])
        self.assertEqual(len(rep["warn"]), 2)                        # the same WARN in both tries is one
        self.assertEqual(rep["reused"][0]["step"], "android-tv")
        self.assertEqual(rep["not_run"], [{"step": "demo-site", "why": "npm-deps is red: no node_modules to run it with"}])
        self.assertEqual(rep["green"], ["check-private"])
        # The last red crawl's jobs beside this crawl's.
        self.assertEqual([(j["job"], j["now"]) for j in rep["crawl_prev"]["jobs"]],
                         [("kitchen@larger-text", "still red"), ("phone@rtl", "red on the first try, green on the retry"),
                          ("kitchen@kid", "not run this time"), ("pocket", "not run this time")])
        for words in ("RED (2)", "FLAKY (1)", "WARN (2)", "NOT RUN (1)", "REUSED (1)", "RAN GREEN (1): check-private",
                      "PREVIOUSLY RED in the crawl of aaaaaaaa", "kitchen@larger-text: still red",
                      "was: kitchen@larger-text | Front door#1 > Garden | INV IMG-POP",
                      "now: kitchen@larger-text | Front door#1 > Back yard | INV IMG-POP",
                      "(host load 10.2; first try + retry)", "not deployable", "runner lane 2"):
            self.assertIn(words, text)

    def test_was_red_now_green(self) -> None:
        (self.logs / "uiqa-crawl.log").write_text(FIRST.replace("1 failures", "0 failures").replace(
            "   " + POP.format(id="325/184c1ed0") + "\n", "").replace("   FIT House#1 > Music: overlap [[\"a\", \"b\"]]\n", ""))
        (self.logs / "crawl-prev.json").write_text(json.dumps({"sha": "a" * 40, "finished": iso(2),
                                                               "jobs": ["kitchen@larger-text"], "findings": []}))
        rep = ci_report.build({"sha": self.sha, "result": "green", "steps": [{"name": "uiqa-crawl", "status": "ok", "seconds": 9}]},
                              self.logs)
        self.assertEqual(rep["crawl_prev"]["jobs"][0]["now"], "was red, now green")
        self.assertEqual(rep["red"], [])

    def test_crawl_only_repeats_are_reported_each(self) -> None:
        (self.logs / "crawl-1.log").write_text(FIRST)
        (self.logs / "crawl-2.log").write_text(RETRY.replace("1 failures", "0 failures").replace(
            "   " + POP.format(id="861/d964a11e") + "\n", "").replace("UIQA-CRAWL RED", "UIQA-CRAWL GREEN"))
        rep = ci_report.build({"sha": self.sha, "result": "red", "crawl_only": {"jobs": "kitchen@larger-text"},
                               "steps": [{"name": "crawl-1", "status": "fail", "seconds": 9},
                                         {"name": "crawl-2", "status": "ok", "seconds": 9}]}, self.logs)
        self.assertEqual(rep["kind"], "crawl-only")
        self.assertEqual([e["step"] for e in rep["red"]], ["crawl-1"])
        self.assertEqual(rep["green"], ["crawl-2"])

    def test_show_prints_the_gate_run_s_report_else_the_newest(self) -> None:
        self.assertEqual(ci_report.show(self.state, "HEAD", self.repo.root)[0], 1)
        fast = self.state / "logs" / f"{self.sha}-fast"
        fast.mkdir()
        (fast / "report.txt").write_text("fast report\n")
        self.assertEqual(ci_report.show(self.state, "HEAD", self.repo.root), (0, "fast report\n"))
        (self.logs / "report.txt").write_text("gate report\n")
        code, text = ci_report.show(self.state, "HEAD", self.repo.root)
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("gate report\n"))
        self.assertIn("also: its fast run", text)
        self.assertEqual(ci_report.show(self.state, "no-such-ref", self.repo.root)[0], 1)


class CrawlPrevTests(ReuseCase):
    def crawl_record(self, sha: str, status: str, text: str = FIRST, **kw) -> None:
        logs = self.state / "logs" / sha
        logs.mkdir(parents=True, exist_ok=True)
        (logs / "uiqa-crawl.log").write_text(text)
        self.record(sha, result="red" if status == "fail" else "green", green_for_sha=status != "fail",
                    logs=str(logs), steps=[{"name": "uiqa-crawl", "status": status, "seconds": 9}], **kw)

    def prev(self, head: str, **kw):
        return ci_report.crawl_prev(self.state, head, self.repo.root, **kw)

    def test_the_last_red_crawl_s_jobs_run_first(self) -> None:
        red = self.repo.change("frontend/src/a.js", "1\n")
        self.crawl_record(red, "fail")
        fix = self.repo.change("frontend/src/a.js", "2\n")
        got = self.prev(fix)
        self.assertEqual((got["sha"], got["jobs"]), (red, ["kitchen@larger-text", "phone@rtl"]))
        self.assertEqual({f["job"] for f in got["findings"]}, {"kitchen@larger-text", "phone@rtl"})
        # The same commit run again counts too.
        self.assertEqual(self.prev(red)["jobs"], ["kitchen@larger-text", "phone@rtl"])

    def test_a_green_crawl_since_then_ends_it(self) -> None:
        red = self.repo.change("frontend/src/a.js", "1\n")
        self.crawl_record(red, "fail")
        green = self.repo.change("frontend/src/a.js", "2\n")
        self.crawl_record(green, "ok")
        self.assertIsNone(self.prev(self.repo.change("frontend/src/a.js", "3\n")))

    def test_what_is_not_a_previous_crawl(self) -> None:
        red = self.repo.change("frontend/src/a.js", "1\n")
        fix = self.repo.change("frontend/src/a.js", "2\n")
        for kw in ({"fast": True}, {"crawl_only": {"jobs": "kitchen"}}, {"overrides": {"UIQA_BOARDS": "kitchen"}},
                   {"started": iso(90), "finished": iso(89)}):
            with self.subTest(kw=kw):
                self.crawl_record(red, "fail", **kw)
                self.assertIsNone(self.prev(fix))
        # Another line of commits.
        self.repo.git("checkout", "-q", "-b", "side", self.repo.base)
        side = self.repo.change("frontend/src/b.js", "1\n")
        self.crawl_record(side, "fail")
        self.assertIsNone(self.prev(fix))

    def test_a_crawl_red_all_over_or_with_no_job_named_has_no_first_phase(self) -> None:
        red = self.repo.change("frontend/src/a.js", "1\n")
        many = "".join(f"== b{i}: 1 surfaces, 1 failures\n   FIT x: overlap\n" for i in range(ci_report.MAX_FIRST + 1))
        self.crawl_record(red, "fail", many)
        self.assertIsNone(self.prev(red))
        self.crawl_record(red, "fail", "== grid wall: 111 elements compared, 1 failures\n   A11Y x: y\nBOARDCHECK RED\n")
        self.assertIsNone(self.prev(red))

    def test_the_cli_prints_the_jobs_and_writes_the_findings(self) -> None:
        import subprocess
        red = self.repo.change("frontend/src/a.js", "1\n")
        self.crawl_record(red, "fail")
        out_file = self.state / "prev.json"
        out = subprocess.run(["python3", str(REPO / "scripts/ci_report.py"), "crawl-prev", "--state", str(self.state),
                              "--head", "HEAD", "--out", str(out_file)], cwd=self.repo.root, capture_output=True, text=True)
        self.assertEqual((out.returncode, out.stdout.strip()), (0, "kitchen@larger-text,phone@rtl"), out.stderr)
        self.assertEqual(json.loads(out_file.read_text())["sha"], red)


if __name__ == "__main__":
    import unittest
    unittest.main()
