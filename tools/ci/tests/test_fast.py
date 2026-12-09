"""The quick loop (docs/CI.md, "What to run when"): `scripts/ci.sh --lint` here in
seconds, then `scripts/ci.sh --fast` on what the branch changed.

  * the plan's --fast rules (scripts/ci_select.py): a shared backend module runs
    the tests that name it, vitest runs what the changes reach plus the tests
    that read the tree, pytest-public and pytest-bookworm only for their files;
    everything else in ESCALATE still runs the whole suite;
  * what a --fast run may take from earlier --fast runs, and that a deploy-gate
    run takes nothing from them (scripts/ci_reuse.py);
  * the demo capture's stamp, which keeps the drift step from capturing the same
    tree twice;
  * the real ci.sh: --fast diffs from the merge base, --lint runs here and
    writes no record.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import time
import unittest
from pathlib import Path

from tools.ci.tests.test_credit import RedRunThenFixTests, steps
from tools.ci.tests.test_reuse import ReuseCase, ci_reuse

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("ci_select", REPO / "scripts/ci_select.py")
ci_select = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_select)
_spec = importlib.util.spec_from_file_location("ci_report", REPO / "scripts/ci_report.py")
ci_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_report)


def plan_for(*changed: str, fast: bool = True) -> dict:
    plan = ci_select.build(list(changed), REPO, False, fast)
    data, why = ci_select.render(plan, list(changed))
    data["why"] = why
    return data


class FastBackendTests(unittest.TestCase):
    PANEL = "backend/homeframe/models/panel.py"

    def test_a_shared_module_runs_the_tests_that_name_it_not_the_suite(self) -> None:
        fast = plan_for(self.PANEL)
        self.assertEqual(fast["backend_mode"], "targeted")
        self.assertTrue(fast["backend_tests"])
        self.assertTrue(all(t.startswith("backend/tests/") for t in fast["backend_tests"]))
        said = [w for w in fast["why"] if w.startswith("fast: ")]
        self.assertTrue(any(self.PANEL in w and "import or name it" in w for w in said), said)
        self.assertTrue(any(w.startswith("fast: left to the deploy gate: pytest-backend") for w in said), said)
        # The deploy gate's plan is unchanged: the whole suite.
        gate = plan_for(self.PANEL, fast=False)
        self.assertEqual(gate["backend_mode"], "full")
        self.assertFalse([w for w in gate["why"] if w.startswith("fast: ")])

    def test_a_shared_module_no_test_names_says_so_and_does_not_climb_the_import_graph(self) -> None:
        index = ci_select.Index(REPO)
        unnamed = [p for p in ("backend/homeframe/core/context.py", "backend/homeframe/permissions/http.py")
                   if (REPO / p).exists() and not index.tests_referencing(ci_select.module_of(p)[1])]
        if not unnamed:
            self.skipTest("every shared module here is named by a test")
        fast = plan_for(unnamed[0])
        self.assertEqual(fast["backend_mode"], "none")
        self.assertTrue(any("NO test imports or names it" in w for w in fast["why"]), fast["why"])

    def test_the_scaffolding_still_runs_the_whole_suite(self) -> None:
        for path in ("backend/tests/conftest.py", "backend/homeframe/app.py", "backend/homeframe/core/settings.py",
                     "backend/requirements.lock", "backend/pyproject.toml", "backend/tests/doubles/mock_ha.py"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["backend_mode"], "full")
        self.assertEqual(plan_for("agent/tests/conftest.py")["agent_mode"], "full")

    def test_a_migration_among_the_stores_still_runs_the_whole_suite(self) -> None:
        # storage/* is scanned, *migrat*.py is not: the stricter rule wins.
        plan = ci_select.build(["backend/homeframe/storage/migrations.py"], REPO, False, True)
        if not (REPO / "backend/homeframe/storage/migrations.py").exists():
            # A deleted or missing shared file: the whole suite, fast or not.
            self.assertTrue(plan.full.get("backend"))
            return
        self.assertTrue(plan.full.get("backend"))

    def test_every_scanned_pattern_is_an_escalation(self) -> None:
        patterns = {p for p, _, _ in ci_select.ESCALATE}
        self.assertTrue(set(ci_select.FAST_SCAN) <= patterns)
        for hard in ("backend/tests/conftest.py", "backend/homeframe/app.py", "backend/homeframe/core/settings.py",
                     "backend/homeframe/*migrat*.py", "backend/tests/doubles/*", "backend/requirements.lock"):
            self.assertNotIn(hard, ci_select.FAST_SCAN)

    def test_public_and_bookworm_run_for_their_own_files(self) -> None:
        plain = plan_for("backend/homeframe/api/agent.py")
        self.assertEqual((plain["backend_mode"], plain["public"]), ("targeted", ""))
        self.assertTrue(any("pytest-public" in w for w in plain["why"] if w.startswith("fast: left")))
        filled = ci_select.set_owner_files(REPO)
        self.assertIn("backend/homeframe/system/server_update.py", filled)
        self.assertEqual(plan_for("backend/homeframe/system/server_update.py")["public"], "1")
        self.assertEqual(plan_for("backend/homeframe/api/agent.py", "scripts/set-owner.sh")["public"], "1")

        agent = plan_for("agent/hadash_agent/service.py")
        self.assertEqual((agent["agent_mode"], agent["bookworm"]), ("targeted", ""))
        helper = plan_for("agent/systemd/hadash-helper")
        self.assertEqual(helper["bookworm"], "1")
        self.assertIn("agent/tests/test_root_helper.py", helper["agent_tests"])
        self.assertEqual(plan_for("agent/tests/conftest.py")["bookworm"], "1")

    def test_the_deploy_gate_runs_both_whenever_the_suites_run(self) -> None:
        gate = plan_for("backend/homeframe/api/agent.py", "agent/hadash_agent/service.py", fast=False)
        self.assertEqual((gate["public"], gate["bookworm"]), ("1", "1"))
        self.assertEqual(plan_for("README.md", fast=False)["public"], "")


class FastFrontendTests(unittest.TestCase):
    def test_vitest_related_plus_the_tests_that_read_the_tree(self) -> None:
        fast = plan_for("frontend/src/core/i18n.js")
        self.assertEqual(fast["fe_mode"], "targeted")
        self.assertIn("frontend/src/core/i18n.js", fast["fe_related"])
        # The invariant tests no import graph finds (hd-win__empty, 2026-11-30).
        for test in ("frontend/src/component-names.test.js", "frontend/src/runtime/design-rules.test.js",
                     "frontend/admin/styles.collision.test.js"):
            self.assertIn(test, fast["fe_related"])
        self.assertTrue(any(w.startswith("fast: left to the deploy gate: vitest") for w in fast["why"]))
        self.assertEqual(plan_for("frontend/src/core/i18n.js", fast=False)["fe_mode"], "full")

    def test_the_tree_readers_are_found_by_what_they_do(self) -> None:
        readers = ci_select.disk_reading_tests(REPO)
        self.assertGreater(len(readers), 10)
        self.assertLess(len(readers), 120)          # not every test: then nothing is selected
        for rel in readers:
            self.assertRegex(rel, r"\.test\.(m?js|tsx?)$")
        # One that only imports a helper that reads the disk (tools/runtime-css.mjs).
        via_helper = [r for r in readers
                      if not ci_select.DISK_READERS.search((REPO / r).read_text(encoding="utf-8", errors="ignore"))]
        for rel in via_helper:
            self.assertRegex((REPO / rel).read_text(encoding="utf-8", errors="ignore"),
                             r"i18n-languages|i18n-scan|physical-css|runtime-css")

    def test_a_deleted_source_or_a_config_still_runs_the_whole_suite(self) -> None:
        self.assertEqual(plan_for("frontend/src/pages/gone-for-good.js")["fe_mode"], "full")
        self.assertEqual(plan_for("frontend/vitest.config.js")["fe_mode"], "full")
        self.assertEqual(plan_for("frontend/package-lock.json")["fe_mode"], "full")
        # A deleted test file has no importers.
        gone = plan_for("frontend/src/pages/gone-for-good.test.js", "frontend/src/core/i18n.js")
        self.assertEqual(gone["fe_mode"], "targeted")


class FastReuseTests(ReuseCase):
    def fast_record(self, sha: str, **kw) -> dict:
        kw.setdefault("steps", steps(ruff="ok", pytest_backend="ok", vitest="ok"))
        return self.record(sha, fast=True, green_for_sha=False, **kw)

    def test_a_fast_run_diffs_against_a_green_fast_run_and_a_gate_run_never_does(self) -> None:
        branch = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.fast_record(branch)
        head = self.repo.change("frontend/src/camera.js", "export {};\n")
        self.assertEqual(self.choose(head, fast=True)["diff_base"], branch)
        self.assertEqual(self.choose(head)["diff_base"], self.repo.base)
        # A red, dirty or preflight one is no base for anybody.
        for kw in ({"result": "red"}, {"dirty": True}, {"preflight": True}):
            with self.subTest(kw=kw):
                self.fast_record(branch, **kw)
                self.assertEqual(self.choose(head, fast=True)["diff_base"], self.repo.base)

    def test_a_red_fast_run_s_green_steps_are_the_next_fast_run_s_credit_only(self) -> None:
        def selection(files: list[str]) -> set[str]:
            return {"vitest"} if any(f.startswith("frontend/") for f in files) else {"ruff", "pytest-backend"}
        red = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.fast_record(red, result="red", steps=steps(ruff="ok", pytest_backend="ok", vitest="fail"))
        fix = self.repo.change("frontend/src/camera.js", "export {};\n")
        planned = ["ruff", "pytest-backend", "vitest"]
        got = ci_reuse.step_credit(self.state, fix, self.repo.base, planned, self.repo.root,
                                   selected_by=selection, fast=True)
        self.assertEqual(sorted(got), ["pytest-backend", "ruff"])
        self.assertEqual(got["pytest-backend"]["sha"], red)
        # The deploy gate takes nothing from a --fast run: its steps ran fewer tests.
        self.assertEqual(ci_reuse.step_credit(self.state, fix, self.repo.base, planned, self.repo.root,
                                              selected_by=selection), {})

    def test_the_real_selection_takes_the_fast_flag(self) -> None:
        calls = []
        real = subprocess.run

        def spy(cmd, *a, **kw):
            calls.append(list(cmd))
            return real(cmd, *a, **kw)
        ci_reuse.subprocess.run = spy
        try:
            ci_reuse.steps_selected_by(["docs/CI.md"], REPO, fast=True)
        finally:
            ci_reuse.subprocess.run = real
        self.assertIn("--fast", calls[0])


class CaptureStampTests(ReuseCase):
    """scripts/demo-capture.sh says which tree it captured: the drift step does
    not capture that same tree again."""

    def setUp(self) -> None:
        super().setUp()
        self.repo.write("frontend/demo/fixtures/capture.json", '{"v": 1}\n')
        self.repo.write("frontend/demo/fixtures/eink/hall.png", "png\n")
        self.repo.commit("the fixtures")

    def check(self, **kw):
        return ci_reuse.capture_check(self.state, self.repo.root, **kw)

    def test_a_capture_then_its_commit_needs_no_second_capture(self) -> None:
        merged = self.repo.change("backend/homeframe/api.py", "API = 2\n")
        self.assertIsNone(self.check())                       # nobody captured this tree
        self.repo.write("frontend/demo/fixtures/capture.json", '{"v": 2}\n')      # the capture, uncommitted
        self.assertTrue(ci_reuse.capture_stamp(self.state, self.repo.root))
        self.repo.commit("demo: re-capture")                  # the chain commits only the fixtures
        got = self.check()
        self.assertIsNotNone(got)
        self.assertEqual(got[0], merged)

    def test_a_capture_that_changed_nothing_counts_too(self) -> None:
        self.repo.change("backend/homeframe/api.py", "API = 2\n")
        self.assertTrue(ci_reuse.capture_stamp(self.state, self.repo.root))
        self.assertIsNotNone(self.check())

    def test_any_other_change_or_other_fixtures_or_age_needs_the_step(self) -> None:
        self.repo.change("backend/homeframe/api.py", "API = 2\n")
        ci_reuse.capture_stamp(self.state, self.repo.root)
        self.assertIsNotNone(self.check())
        self.assertIsNone(self.check(now=time.time() + 73 * 3600))
        self.assertIsNone(self.check(clock="2027-01-01T09:00:00-05:00"))     # another demo clock
        self.repo.write("frontend/demo/fixtures/capture.json", '{"v": 3}\n')  # edited by hand since
        self.assertIsNone(self.check())
        self.repo.git("checkout", "--", "frontend/demo/fixtures/capture.json")
        self.assertIsNotNone(self.check())
        self.repo.change("docs/DEMO.md", "words\n")           # any other commit: another tree
        self.assertIsNone(self.check())

    def test_a_tree_with_changes_outside_the_fixtures_gets_no_stamp(self) -> None:
        self.repo.write("backend/homeframe/api.py", "API = 3\n")              # uncommitted
        self.assertEqual(ci_reuse.capture_stamp(self.state, self.repo.root), "")
        self.assertIsNone(self.check())
        self.repo.git("add", "-A")
        self.repo.git("commit", "-qm", "x")
        self.repo.write("untracked.txt", "x\n")
        self.assertEqual(ci_reuse.capture_stamp(self.state, self.repo.root), "")


class FastReportTests(unittest.TestCase):
    def test_a_fast_report_says_what_it_left_to_the_gate(self) -> None:
        record = {"sha": "a" * 40, "result": "green", "fast": True, "finished": "2026-12-09T08:00:00+00:00", "seconds": 90,
                  "steps": steps(ruff="ok", pytest_backend="ok"),
                  "why": ["changed files: 2", "fast: left to the deploy gate: pytest-public: no file scripts/set-owner.sh fills changed"]}
        text = ci_report.render(ci_report.build(record, Path("/nonexistent")))
        self.assertIn("LEFT TO THE DEPLOY GATE (2)", text)
        self.assertIn("  pytest-public: no file scripts/set-owner.sh fills changed", text)
        self.assertIn("the browser steps", text)
        record["fast"] = False
        self.assertNotIn("LEFT TO THE DEPLOY GATE", ci_report.render(ci_report.build(record, Path("/nonexistent"))))


class FastAndLintRunTests(unittest.TestCase):
    """The real ci.sh, client side, against the fake runner of test_credit."""

    setUp = RedRunThenFixTests.setUp
    tearDown = RedRunThenFixTests.tearDown
    git = RedRunThenFixTests.git
    commit = RedRunThenFixTests.commit

    def run_ci(self, *args: str, stream=(), red: int = 0):
        (self.tmp / "stream").write_text("".join(
            f'::ci-step:: {{"name":"{n}","status":"{s}","seconds":1}}\n' for n, s in stream))
        (self.tmp / "red").write_text(str(red))
        (self.bin / "docker").write_text("#!/bin/sh\necho docker \"$@\" >> \"$FAKE_DIR/docker.calls\"\nexit 0\n")
        (self.bin / "docker").chmod(0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CI_", "UIQA_"))}
        env.update(PATH=f"{self.bin}:{env['PATH']}", HOMEFRAME_CI_STATE=str(self.state),
                   HOMEFRAME_CI_RUNNER_CONF=str(self.tmp / "runner"), FAKE_DIR=str(self.tmp))
        return subprocess.run(["bash", "scripts/ci.sh", *args], cwd=self.repo, env=env,
                              capture_output=True, text=True, timeout=120)

    def branch_behind_its_base(self, path: str = "frontend/src/a.js") -> str:
        """A branch with one frontend change, and a base that gained a Home Assistant change since."""
        self.git("branch", "-M", "main")
        self.git("checkout", "-q", "-b", "feature")
        (self.repo / path).write_text("export const a = 1;\n")
        sha = self.commit("the branch's change")
        self.git("checkout", "-q", "main")
        (self.repo / "custom_components/homeframe/__init__.py").write_text("DOMAIN = 'homeframe'\nV = 2\n")
        self.commit("the base moved on")
        self.git("checkout", "-q", "feature")
        return sha

    def test_fast_checks_the_branch_s_own_changes_not_what_its_base_gained(self) -> None:
        sha = self.branch_behind_its_base()
        plan = self.run_ci("--fast", "--base", "main", "--plan")
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        self.assertIn("this branch's own changes: the diff from", plan.stdout)
        self.assertIn("changed files: 1", plan.stdout)
        self.assertNotIn("ha integration", plan.stdout)
        self.assertIn("frontend: vitest related over 1 changed file(s)", plan.stdout)
        # The deploy gate's diff is the one asked for, as before.
        gate = self.run_ci("--base", "main", "--plan")
        self.assertIn("changed files: 2", gate.stdout)
        self.assertIn("ha integration", gate.stdout)

        out = self.run_ci("--fast", "--base", "main",
                          stream=[("npm-deps", "ok"), ("eslint", "ok"), ("secrets", "ok"), ("vitest", "ok"),
                                  ("vitest-clock", "ok"), ("bundle-budget", "ok"), ("notices", "ok"), ("tools", "ok")])
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("FAST-GREEN", out.stdout)
        self.assertIn("LEFT TO THE DEPLOY GATE", out.stdout)
        rec = json.loads((self.state / "runs" / f"{sha}.fast.json").read_text())
        self.assertEqual((rec["fast"], rec["green_for_sha"]), (True, False))
        self.assertEqual(rec["base"], self.git("merge-base", "main", "feature"))
        self.assertEqual(rec["changed"], ["frontend/src/a.js"])
        self.assertEqual(rec["sets"]["fe_mode"], "targeted")

        # The same tree again: nothing to run. A commit on top: only what it selects.
        again = self.run_ci("--fast", "--base", "main", "--plan")
        self.assertIn("the same tree passed", again.stdout)
        self.git("commit", "-q", "--allow-empty", "-m", "the same tree, another commit")
        same = self.run_ci("--fast", "--base", "main")
        self.assertIn("FAST-GREEN", same.stdout, same.stdout + same.stderr)
        self.assertNotIn("running on", same.stdout)
        rec2 = json.loads((self.state / "runs" / f"{self.git('rev-parse', 'HEAD')}.fast.json").read_text())
        self.assertEqual(rec2["tested_at"], rec["tested_at"])      # reuse never makes a result look new
        (self.repo / "custom_components/homeframe/x.py").write_text("X = 1\n")
        self.commit("a second change")
        nxt = self.run_ci("--fast", "--base", "main", "--plan")
        self.assertIn("the nearest green tree", nxt.stdout)
        self.assertIn("changed files: 1", nxt.stdout)
        self.assertNotIn("frontend: vitest", nxt.stdout)
        # No deploy-gate run builds on the --fast record.
        self.assertNotIn("the nearest green tree", self.run_ci("--base", "main", "--plan").stdout)

    def test_lint_runs_here_names_every_red_check_and_writes_no_record(self) -> None:
        # (Not frontend/src: a shipped source also runs the license tools' suite, which this small tree has not.)
        for name in ("package.json", "package-lock.json"):
            (self.repo / "frontend" / name).write_text("{}\n")
        self.commit("the lockfile")
        sha = self.branch_behind_its_base("frontend/demo/a.js")
        out = self.run_ci("--lint", "--base", "main")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("LINT-GREEN", out.stdout)
        self.assertIn("changed files: 1", out.stdout)
        for name in ("check-private", "us-spelling", "owner-files", "changelog", "eslint", "secrets"):
            self.assertRegex(out.stdout, rf"STEP {name} +ok")
        for name in ("vitest", "bundle-budget", "pytest-backend", "notices"):
            self.assertNotIn(f"STEP {name}", out.stdout)
        self.assertNotIn("running on", out.stdout)            # never the runner
        self.assertFalse(list((self.state / "runs").glob("*")))
        self.assertTrue((self.state / "logs" / f"{sha}-lint" / "eslint.log").is_file())
        # eslint ran through the lint volume's node_modules, mounted read-only.
        calls = (self.tmp / "docker.calls").read_text()
        self.assertRegex(calls, r"homeframe-lint-nm-[0-9a-f]{16}:/repo/frontend/node_modules:ro .*eslint")
        self.assertFalse((self.repo / "frontend/node_modules").exists())

        # Two red checks: both are named, and the others still ran.
        (self.repo / "scripts/check-private.sh").write_text("#!/bin/sh\necho 'x.py:1: word'\nexit 1\n")
        (self.repo / "changelog.d").mkdir()
        (self.repo / "changelog.d/bad.md").write_text("no front matter\n")
        out = self.run_ci("--lint", "--base", "main")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertRegex(out.stdout, r"LINT-RED \w+ in \d+s: check-private, changelog")
        self.assertRegex(out.stdout, r"STEP secrets +ok")
        self.assertFalse(list((self.state / "runs").glob("*")))

    def test_the_gate_does_not_capture_a_tree_the_capture_just_captured(self) -> None:
        fixtures = self.repo / "frontend/demo/fixtures"
        fixtures.mkdir(parents=True)
        (fixtures / "capture.json").write_text('{"v": 1}\n')
        base = self.commit("the fixtures")
        # The release chain: the capture rewrites the fixtures and stamps the tree, then commits them.
        (fixtures / "capture.json").write_text('{"v": 2}\n')
        stamp = subprocess.run(["python3", "scripts/ci_reuse.py", "capture-stamp", "--state", str(self.state)],
                               cwd=self.repo, capture_output=True, text=True)
        self.assertIn("capture stamp ", stamp.stdout, stamp.stdout + stamp.stderr)
        sha = self.commit("demo: re-capture")
        plan = self.run_ci("--base", base, "--plan")
        self.assertIn("demo drift: not run: the committed capture was captured from this very tree", plan.stdout)
        self.assertIn("reuse: demo-drift not run", plan.stdout)
        for flag in ("--no-reuse", "--full"):
            self.assertNotIn("demo drift: not run", self.run_ci("--base", base, "--plan", flag).stdout)
        out = self.run_ci("--base", base, stream=[("secrets", "ok"), ("demo-site", "ok")])
        rec = json.loads((self.state / "runs" / f"{sha}.json").read_text())
        drift = {s["name"]: s for s in rec["steps"]}["demo-drift"]
        self.assertEqual((drift["status"], drift["by"]), ("reused", "fresh capture"), out.stdout)
        self.assertEqual(rec["sets"]["demo_drift"], "1")      # the plan named it; the stamp answered it
        # Another commit on top is another tree: the step runs.
        (self.repo / "custom_components/homeframe/x.py").write_text("X = 1\n")
        self.commit("a change since the capture")
        self.assertNotIn("demo drift: not run", self.run_ci("--base", base, "--plan", "--no-reuse").stdout)
        self.assertNotIn("demo drift: not run", self.run_ci("--base", base, "--plan").stdout)

    def test_lint_goes_with_nothing_else(self) -> None:
        for flag in ("--fast", "--full", "--preflight", "--plan"):
            out = self.run_ci("--lint", flag)
            self.assertEqual(out.returncode, 2, flag)


class CiShWordsTests(unittest.TestCase):
    text = (REPO / "scripts/ci.sh").read_text()

    def test_lint_ends_at_the_cheap_gate(self) -> None:
        body = self.text[self.text.index("\nrun_steps() {"):]
        gate, lint_end, suites = body.index("\n  cheap_gate\n"), body.index("--lint ends here"), body.index("step pytest-backend")
        self.assertLess(gate, lint_end)
        self.assertLess(lint_end, suites)

    def test_the_slowest_tests_are_kept_in_every_pytest_log(self) -> None:
        self.assertIn("--durations=20", self.text)

    def test_the_drift_step_is_left_out_only_for_a_clean_tree_s_own_capture(self) -> None:
        i = self.text.index("capture-check")
        before = self.text[i - 300:i]
        for word in ('"$FULL" -eq 0', '"${CI_REUSE:-1}" != 0', '"$DIRTY" -eq 0'):
            self.assertIn(word, before)
        self.assertIn("stamp_capture", (REPO / "scripts/demo-capture.sh").read_text())


if __name__ == "__main__":
    unittest.main()
