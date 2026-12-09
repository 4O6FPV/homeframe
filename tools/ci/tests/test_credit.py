"""Credit for green steps of earlier runs, red or green (scripts/ci_reuse.py steps),
and what a red step does to the rest of a run (scripts/ci.sh ON_RED).

The bookkeeping tests give step_credit a small selection (which steps a diff
runs) of their own; one test reads the real one (scripts/ci_select.py and
ci.sh's own step list). The last classes run the real ci.sh: its client side
against a fake runner (a red run, a fix, the next run's record), and its runner
side (`--exec`) with a `docker` stub that fails where a test says.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.ci.tests.test_reuse import ReuseCase, ci_reuse, iso

REPO = Path(__file__).resolve().parents[3]

PLANNED = ["check-private", "ruff", "npm-deps", "eslint", "secrets", "pytest-backend", "vitest", "uiqa-crawl",
           "ha-integration", "android-tv", "android-tablet"]


def selection(files: list[str]) -> set[str]:
    """Which steps a diff runs, for these tests (the shape of the real rules)."""
    out = {"check-private", "secrets"}
    for f in files:
        if f.startswith("frontend/"):
            out |= {"npm-deps", "eslint", "vitest", "uiqa-crawl"}
        elif f.startswith("backend/"):
            out |= {"ruff", "pytest-backend"}
        elif f.startswith("tv-app/app/"):
            out |= {"android-tv"}
        elif f.startswith("custom_components/"):
            out |= {"ha-integration"}
    return out


def steps(**status: str) -> list[dict]:
    return [{"name": name.replace("_", "-"), "status": st, "seconds": 1} for name, st in status.items()]


RED_CRAWL = dict(check_private="ok", ruff="ok", npm_deps="ok", eslint="ok", secrets="ok", pytest_backend="ok",
                 vitest="ok", uiqa_crawl="fail", ha_integration="ok", android_tv="ok", android_tablet="flaky")


class StepCreditTests(ReuseCase):
    def credit(self, head: str, planned: list[str] = PLANNED, **kw) -> dict:
        return ci_reuse.step_credit(self.state, head, self.repo.base, planned, self.repo.root,
                                    selected_by=kw.pop("selected_by", selection), **kw)

    def red(self, sha: str, **kw) -> dict:
        kw.setdefault("steps", steps(**RED_CRAWL))
        return self.record(sha, result="red", green_for_sha=False, **kw)

    def test_a_red_run_then_a_frontend_fix_reruns_only_the_frontend_steps(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        self.red(red)
        fix = self.repo.change("frontend/src/camera.js", "export const fixed = true;\n")
        got = self.credit(fix)
        # Backend, Android and Home Assistant: green on the red run's tree, untouched since.
        self.assertEqual(sorted(got), ["android-tablet", "android-tv", "ha-integration", "pytest-backend", "ruff"])
        tree = self.repo.git("rev-parse", f"{red}^{{tree}}")
        for step in got.values():
            self.assertEqual((step["sha"], step["tree"], step["run"], step["files"]), (red, tree, "red", 1))
            self.assertTrue(step["when"])
        # The frontend steps run again, and so does the crawl that was red.
        for step in ("eslint", "vitest", "uiqa-crawl", "npm-deps"):
            self.assertNotIn(step, got)

    def test_the_always_run_checks_and_the_keyed_steps_never_take_credit(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        self.red(red, steps=steps(check_private="ok", secrets="ok", npm_deps="ok", uiqa_crawl="ok", admin_crawl="ok",
                                  demo_site="ok", us_spelling="ok", owner_files="ok", changelog="ok"))
        fix = self.repo.change("docs/x.md", "x\n")
        self.assertEqual(self.credit(fix, ["check-private", "us-spelling", "owner-files", "changelog", "secrets",
                                           "npm-deps", "uiqa-crawl", "admin-crawl", "demo-site"],
                                     selected_by=lambda files: set()), {})

    def test_a_fix_to_the_ci_machinery_or_the_selection_rules_invalidates_everything(self) -> None:
        for path in ("scripts/ci_select.py", "scripts/ci_reuse.py", "scripts/ci.sh", "scripts/ci_flaky.py",
                     "scripts/ci_report.py"):
            with self.subTest(path=path):
                red = self.repo.change("backend/homeframe/a.py", f"A = '{path}'\n")
                self.red(red)
                fix = self.repo.change(path, f"# {path} changed after {red}\n")
                # Even a selection that says "nothing runs" gives no credit.
                self.assertEqual(self.credit(fix, selected_by=lambda files: set()), {})

    def test_a_step_s_own_harness_under_scripts_gives_no_credit(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        self.red(red)
        fix = self.repo.change("scripts/test-ha-integration.sh", "#!/bin/sh\n")
        self.assertEqual(self.credit(fix, selected_by=lambda files: set()), {})

    def test_the_max_age(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        self.red(red, started=iso(80), finished=iso(79))
        fix = self.repo.change("frontend/src/camera.js", "export {};\n")
        self.assertEqual(self.credit(fix), {})
        self.assertIn("pytest-backend", self.credit(fix, max_age_h=100))

    def test_a_dirty_tree_never_earns_credit(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        self.red(red, dirty=True)
        fix = self.repo.change("frontend/src/camera.js", "export {};\n")
        self.assertEqual(self.credit(fix), {})

    def test_runs_that_are_not_a_gate_or_cover_less_earn_none(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        fix = self.repo.change("frontend/src/camera.js", "export {};\n")
        for kw in ({"fast": True}, {"preflight": True}, {"crawl_only": {"jobs": "kitchen"}},
                   {"overrides": {"CI_VITEST_ARGS": "-t x"}}, {"base": red}):
            with self.subTest(kw=kw):
                self.red(red, **kw)
                self.assertEqual(self.credit(fix), {})
        # A full run covers its whole tree, whatever its base.
        self.red(red, base=red, full=True)
        self.assertIn("pytest-backend", self.credit(fix))

    def test_a_record_without_the_overrides_field_is_not_used(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        rec = self.red(red)
        del rec["overrides"]
        (self.state / "runs" / f"{red}.json").write_text(json.dumps(rec))
        fix = self.repo.change("frontend/src/camera.js", "export {};\n")
        self.assertEqual(self.credit(fix), {})

    def test_a_commit_off_this_line_gives_none(self) -> None:
        self.repo.git("checkout", "-q", "-b", "side")
        side = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.red(side)
        self.repo.git("checkout", "-q", "main")
        head = self.repo.change("frontend/src/camera.js", "export {};\n")
        self.assertEqual(self.credit(head), {})

    def test_only_a_step_that_ran_green_is_a_source(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        self.red(red, steps=steps(pytest_backend="fail", android_tv="skipped", ha_integration="reused", ruff="flaky"))
        fix = self.repo.change("frontend/src/camera.js", "export {};\n")
        self.assertEqual(sorted(self.credit(fix)), ["ruff"])

    def test_an_older_green_is_not_taken_past_a_newer_red(self) -> None:
        first = self.repo.change("docs/a.md", "a\n")
        self.red(first, steps=steps(pytest_backend="ok", android_tv="ok", uiqa_crawl="fail"))
        second = self.repo.change("docs/b.md", "b\n")
        self.red(second, steps=steps(pytest_backend="fail", uiqa_crawl="ok"))
        head = self.repo.change("docs/c.md", "c\n")
        got = self.credit(head)
        self.assertEqual(sorted(got), ["android-tv"])          # from the older run: nothing newer says otherwise
        self.assertEqual(got["android-tv"]["sha"], first)

    def test_the_same_tree_takes_every_green_step_and_selects_nothing(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        self.red(red)
        again = self.repo.commit("the same tree", allow_empty=True)

        def never(files):
            raise AssertionError("an identical tree has no diff to select from")
        got = self.credit(again, selected_by=never)
        self.assertEqual(sorted(got), ["android-tablet", "android-tv", "eslint", "ha-integration", "pytest-backend",
                                       "ruff", "vitest"])

    def test_the_nearest_run_that_can_give_it_wins(self) -> None:
        one = self.repo.change("tv-app/app/a.kt", "1\n")
        self.red(one)
        two = self.repo.change("backend/homeframe/a.py", "A = 3\n")
        self.red(two)
        head = self.repo.change("frontend/src/camera.js", "export {};\n")
        got = self.credit(head)
        self.assertEqual(got["android-tv"]["sha"], two)
        self.assertEqual(got["pytest-backend"]["sha"], two)

    def test_the_cli_prints_a_line_a_step(self) -> None:
        red = self.repo.change("backend/homeframe/a.py", "A = 2\n")
        self.red(red)
        out = subprocess.run(["python3", str(REPO / "scripts/ci_reuse.py"), "steps", "--state", str(self.state),
                              "--head", "HEAD", "--covers", self.repo.base, "--planned", "pytest-backend check-private"],
                             cwd=self.repo.root, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        name, sha, tree, when, files, run = out.stdout.split()
        self.assertEqual((name, sha, files, run), ("pytest-backend", red, "0", "red"))
        self.assertEqual(tree, self.repo.git("rev-parse", "HEAD^{tree}"))

    def test_the_gate_takes_ran_green_or_reused_and_nothing_else(self) -> None:
        self.assertTrue(ci_reuse.gate_ok(steps(a="ok", b="flaky", c="reused")))
        for bad in ("fail", "skipped", ""):
            self.assertFalse(ci_reuse.gate_ok(steps(a="ok", b=bad)))


class RealSelectionTests(unittest.TestCase):
    """The selection credit reads is the plan's own: ci_select.py, then ci.sh's run_steps."""

    def selected(self, *files: str) -> set[str]:
        return ci_reuse.steps_selected_by(list(files), REPO)

    def test_a_frontend_file_runs_the_frontend_steps_and_nothing_of_the_rest(self) -> None:
        got = self.selected("frontend/src/pages/window.js")
        self.assertLessEqual({"npm-deps", "eslint", "vitest", "vitest-clock", "bundle-budget"}, got)
        for step in ("pytest-backend", "pytest-agent", "ha-integration", "android-tv", "android-tablet", "ruff",
                     "install-debian13", "docs-site", "image-tests"):
            self.assertNotIn(step, got)
        # The content-addressed steps are their input keys' business, never this list's.
        for step in ("uiqa-crawl", "admin-crawl", "demo-site"):
            self.assertNotIn(step, got)

    def test_each_area_names_its_own_steps(self) -> None:
        got = self.selected("tv-app/app/build.gradle.kts", "custom_components/homeframe/__init__.py", "agent/install.sh")
        self.assertLessEqual({"android-tv", "ha-integration", "install-debian13"}, got)
        self.assertNotIn("vitest", got)

    def test_docs_select_no_suite(self) -> None:
        got = self.selected("README.md")
        self.assertEqual(got - {"check-private", "us-spelling", "owner-files", "changelog", "secrets"}, set())

    def test_the_names_ci_reuse_knows_are_ci_sh_s_steps(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        for name in ci_reuse.NEVER_REUSED - {"runner"}:
            self.assertRegex(script, rf"\bstep {name} ")
        self.assertIn('"scripts/ci_report.py"', (REPO / "scripts/ci_reuse.py").read_text())


FAKE_SSH = r"""#!/usr/bin/env bash
# The runner: takes the run and streams the step results the test wrote.
case "$*" in
  *--exec*)
    cat "$FAKE_DIR/stream" 2>/dev/null
    echo "::ci-done:: $(cat "$FAKE_DIR/red" 2>/dev/null || echo 0) 1"
    exit "$(cat "$FAKE_DIR/red" 2>/dev/null || echo 0)"
    ;;
esac
exit 0
"""


class RedRunThenFixTests(unittest.TestCase):
    """The real ci.sh, client side: a red run's green steps are the next run's credit."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="hf-credit-"))
        repo = self.tmp / "repo"
        (repo / "scripts").mkdir(parents=True)
        for name in ("ci.sh", "ci_select.py", "ci_reuse.py", "ci_flaky.py", "ci_report.py", "set-owner.sh", "changelog.py",
                     "us_spelling.py"):
            shutil.copy(REPO / "scripts" / name, repo / "scripts" / name)
        (repo / "scripts/check-private.sh").write_text("#!/bin/sh\nexit 0\n")
        (repo / "scripts/check-private.sh").chmod(0o755)
        for d in ("frontend/src", "frontend/admin", "frontend/demo"):
            (repo / d).mkdir(parents=True)
            (repo / d / "a.js").write_text("export {};\n")
        (repo / "custom_components/homeframe").mkdir(parents=True)
        (repo / "custom_components/homeframe/__init__.py").write_text("DOMAIN = 'homeframe'\n")
        self.repo = repo
        self.git("init", "-q")
        self.base = self.commit("start")
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "ssh").write_text(FAKE_SSH)
        (self.bin / "rsync").write_text("#!/bin/sh\nexit 0\n")
        for f in ("ssh", "rsync"):
            (self.bin / f).chmod(0o755)
        self.state = self.tmp / "state"
        self.state.mkdir()
        (self.tmp / "runner").write_text("ci@fake.invalid\nlanes=2\n")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, msg: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")

    def run_ci(self, *args: str, stream: list[tuple[str, str]] = (), red: int = 0, **extra: str):
        (self.tmp / "stream").write_text("".join(
            f'::ci-step:: {{"name":"{n}","status":"{s}","seconds":1}}\n' for n, s in stream))
        (self.tmp / "red").write_text(str(red))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CI_", "UIQA_"))}
        # No CI_UIQA_SET here (the lanes' tests set it): an override, and a run with one earns no credit.
        env.update(PATH=f"{self.bin}:{env['PATH']}", HOMEFRAME_CI_STATE=str(self.state),
                   HOMEFRAME_CI_RUNNER_CONF=str(self.tmp / "runner"), FAKE_DIR=str(self.tmp))
        env.update(extra)
        return subprocess.run(["bash", "scripts/ci.sh", "--base", self.base, *args], cwd=self.repo, env=env,
                              capture_output=True, text=True, timeout=120)

    def record(self, sha: str) -> dict:
        return json.loads((self.state / "runs" / f"{sha}.json").read_text())

    def test_a_red_run_s_green_steps_are_reused_and_the_record_says_from_where(self) -> None:
        (self.repo / "custom_components/homeframe/__init__.py").write_text("DOMAIN = 'homeframe'\nV = 2\n")
        (self.repo / "frontend/src/a.js").write_text("export const a = 1;\n")
        red_sha = self.commit("a change to Home Assistant and the frontend")
        out = self.run_ci(stream=[("npm-deps", "ok"), ("eslint", "ok"), ("secrets", "ok"), ("vitest", "fail"),
                                  ("vitest-clock", "ok"), ("ha-integration", "ok")], red=1)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("CI-RED", out.stdout)
        first = self.record(red_sha)
        self.assertEqual((first["result"], first["green_for_sha"]), ("red", False))
        # One report, printed above the verdict and kept beside the logs.
        self.assertIn("===== CI report", out.stdout)
        self.assertIn("RED (1)", out.stdout)
        self.assertLess(out.stdout.index("===== CI report"), out.stdout.index("CI-RED"))
        self.assertTrue((self.state / "logs" / red_sha / "report.txt").is_file())
        again = self.run_ci("--report")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn(f"===== CI report {red_sha[:8]}", again.stdout)

        # The fix touches only the frontend.
        (self.repo / "frontend/src/a.js").write_text("export const a = 2;\n")
        fix_sha = self.commit("the fix")
        plan = self.run_ci("--plan")
        self.assertIn("reuse: ha-integration ran green on tree", plan.stdout)
        self.assertNotIn("reuse: vitest", plan.stdout)
        out = self.run_ci(stream=[("npm-deps", "ok"), ("eslint", "ok"), ("secrets", "ok"), ("vitest", "ok"),
                                  ("vitest-clock", "ok"), ("ha-integration", "reused")])
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("CI-GREEN", out.stdout)
        rec = self.record(fix_sha)
        self.assertEqual((rec["result"], rec["green_for_sha"]), ("green", True))
        by_name = {s["name"]: s for s in rec["steps"]}
        ha = by_name["ha-integration"]
        self.assertEqual(ha["status"], "reused")
        self.assertEqual(ha["from_sha"], red_sha)
        self.assertEqual(ha["from_tree"], self.git("rev-parse", f"{red_sha}^{{tree}}"))
        self.assertEqual(ha["when"], first["finished"])
        self.assertEqual(by_name["vitest"]["status"], "ok")
        self.assertEqual(rec["reused_steps"], ["ha-integration"])
        # As old as its oldest reused step: reuse never makes a result look new.
        self.assertEqual(rec["tested_at"], first["finished"])
        self.assertIn("REUSED (1)", out.stdout)

        # --no-reuse and --full take no credit.
        for flag in ("--no-reuse", "--full"):
            self.assertNotIn("reuse: ha-integration", self.run_ci("--plan", flag).stdout)
        # Nor does a dirty tree.
        (self.repo / "frontend/src/a.js").write_text("export const a = 3;\n")
        self.assertNotIn("reuse: ha-integration", self.run_ci("--plan").stdout)

    def test_a_reused_step_without_a_source_is_red(self) -> None:
        (self.repo / "frontend/src/a.js").write_text("export const a = 1;\n")
        sha = self.commit("a change")
        out = self.run_ci(stream=[("npm-deps", "ok"), ("vitest", "reused")])
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(self.record(sha)["green_for_sha"], False)

    def test_a_skipped_step_keeps_the_sha_from_the_gate(self) -> None:
        (self.repo / "frontend/src/a.js").write_text("export const a = 1;\n")
        sha = self.commit("a change")
        self.run_ci(stream=[("npm-deps", "fail"), ("vitest", "skipped")], red=1)
        rec = self.record(sha)
        self.assertEqual((rec["result"], rec["green_for_sha"]), ("red", False))

    def test_crawl_only_is_never_a_gate_record(self) -> None:
        sha = self.git("rev-parse", "HEAD")
        out = self.run_ci("--crawl-only", "kitchen@larger-text", "--repeat", "2", "--load",
                          stream=[("npm-deps", "ok"), ("crawl-1", "ok"), ("crawl-2", "ok")])
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("CRAWL-ONLY-GREEN", out.stdout)
        self.assertFalse((self.state / "runs" / f"{sha}.json").exists())
        self.assertFalse((self.state / "last.json").exists())
        rec = json.loads((self.state / "runs" / f"{sha}.crawl-only.json").read_text())
        self.assertFalse(rec["green_for_sha"])
        self.assertEqual(rec["crawl_only"], {"jobs": "kitchen@larger-text", "repeat": 2, "load_lanes": 3})
        self.assertTrue((self.state / "logs" / f"{sha}-crawl-only" / "report.txt").is_file())
        self.assertFalse((self.state / "passed").exists())
        # Its flags are its own.
        self.assertEqual(self.run_ci("--repeat", "2").returncode, 2)
        self.assertEqual(self.run_ci("--crawl-only", "kitchen", "--full").returncode, 2)


FAKE_DOCKER = r"""#!/usr/bin/env bash
# Every call succeeds, but a `docker run` whose arguments hold $FAKE_DOCKER_FAIL.
echo "$*" >> "$HOME/docker.log"
if [ "$1" = run ] && [ -n "${FAKE_DOCKER_FAIL:-}" ]; then
  case "$*" in *"$FAKE_DOCKER_FAIL"*) echo "the step's own failure"; exit 1 ;; esac
fi
exit 0
"""


class OnRedTests(unittest.TestCase):
    """The real ci.sh, runner side: what a red step does to the steps after it."""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="hf-on-red-"))
        self.lane = self.home / "ci" / "lanes" / "1"
        (self.lane / "repo" / "scripts").mkdir(parents=True)
        (self.lane / "logs").mkdir()
        for name in ("ci.sh", "ci_flaky.py"):
            shutil.copy(REPO / "scripts" / name, self.lane / "repo" / "scripts" / name)
        (self.lane / "repo" / "frontend").mkdir()
        (self.lane / "repo" / "frontend" / "package-lock.json").write_text("{}\n")
        (self.lane / "files.list").write_bytes(b"scripts/ci.sh\0scripts/ci_flaky.py\0frontend/package-lock.json\0")
        self.plan = subprocess.run(["python3", "scripts/ci_select.py", "--format", "sh"], cwd=REPO, input="",
                                   capture_output=True, text=True, check=True).stdout
        self.bin = self.home / "bin"
        self.bin.mkdir()
        (self.bin / "docker").write_text(FAKE_DOCKER)
        (self.bin / "docker").chmod(0o755)

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def run_lane(self, more: str, **extra: str) -> dict[str, dict]:
        (self.lane / "plan.sh").write_text(
            self.plan + 'CI_UIQA_MODE=none\nCI_ADMIN_CRAWL=0\nCI_DEMO_SITE=0\nRED=0\nLANE=1\nTAIL=5\n'
            'CI_RUFF_MODE=targeted\nCI_RUFF_FILES=(backend/x.py)\nCI_BACKEND_MODE=targeted\n'
            'CI_BACKEND_TESTS=(backend/tests/test_x.py)\nCI_TRANSLATION_COVERAGE=1\n'
            'LOGDIR="$HOME/ci/lanes/1/logs"\nEXEC_FILES="$HOME/ci/lanes/1/files.list"\n' + more)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CI_", "UIQA_"))}
        env.update(HOME=str(self.home), PATH=f"{self.bin}:{env['PATH']}", CI_KEEPALIVE="1", **extra)
        out = subprocess.run(["bash", "scripts/ci.sh", "--exec", str(self.lane / "plan.sh")], cwd=self.lane / "repo",
                             env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120,
                             start_new_session=True)
        self.assertIn("::ci-done::", out.stdout, out.stdout + out.stderr)
        got = {}
        for line in out.stdout.splitlines():
            if line.startswith("::ci-step:: "):
                step = json.loads(line[len("::ci-step:: "):])
                got[step["name"]] = step
        return got

    RUFF, PYTEST = "python:3.13-slim", "python:3.12-slim"

    def test_a_red_cheap_check_stops_the_run_before_the_suites(self) -> None:
        got = self.run_lane('ON_RED=cheap\n', FAKE_DOCKER_FAIL=self.RUFF)
        self.assertEqual(got["ruff"]["status"], "fail")
        self.assertEqual(got["secrets"]["status"], "ok")          # the other cheap checks still run
        for name in ("pytest-backend", "translation-coverage"):
            self.assertEqual(got[name]["status"], "skipped")
            self.assertIn("a cheap check is red (ruff)", got[name]["why"])

    def test_a_red_suite_does_not_stop_the_steps_after_it(self) -> None:
        got = self.run_lane('ON_RED=cheap\n', FAKE_DOCKER_FAIL=self.PYTEST)
        self.assertEqual(got["pytest-backend"]["status"], "fail")
        self.assertEqual(got["translation-coverage"]["status"], "ok")

    def test_a_cheap_check_red_on_the_client_stops_the_runner_s_suites_too(self) -> None:
        got = self.run_lane('ON_RED=cheap\nRED=1\nRED_STEPS=us-spelling\n')
        self.assertEqual(got["ruff"]["status"], "ok")
        self.assertEqual(got["pytest-backend"]["status"], "skipped")
        self.assertIn("us-spelling", got["pytest-backend"]["why"])

    def test_keep_going_runs_everything(self) -> None:
        got = self.run_lane('ON_RED=never\n', FAKE_DOCKER_FAIL=self.RUFF)
        self.assertEqual(got["ruff"]["status"], "fail")
        self.assertEqual(got["pytest-backend"]["status"], "ok")

    def test_fail_fast_stops_at_the_first_red_step(self) -> None:
        got = self.run_lane('ON_RED=first\n', FAKE_DOCKER_FAIL=self.RUFF)
        self.assertEqual(got["secrets"]["status"], "skipped")
        self.assertIn("ruff is red", got["secrets"]["why"])

    def test_reused_and_unneeded_steps_do_not_run(self) -> None:
        got = self.run_lane('ON_RED=cheap\nCI_FE_MODE=full\nCI_REUSED_STEPS=" pytest-backend pytest-public vitest vitest-clock "\n'
                            'CI_UNNEEDED_STEPS=" npm-deps "\n')
        self.assertEqual(got["pytest-backend"]["status"], "reused")
        self.assertEqual(got["vitest"]["status"], "reused")
        self.assertNotIn("npm-deps", got)
        log = (self.home / "docker.log").read_text()
        self.assertNotIn(self.PYTEST, log)                       # no pytest container was started
        self.assertNotIn("vitest", log)

    def test_without_node_modules_the_steps_that_need_them_are_not_run(self) -> None:
        got = self.run_lane('ON_RED=never\nCI_FE_MODE=full\nCI_HA_MODE=none\n', FAKE_DOCKER_FAIL="npm ci")
        self.assertEqual(got["npm-deps"]["status"], "fail")
        self.assertEqual(got["vitest"]["status"], "skipped")
        self.assertIn("npm-deps is red", got["vitest"]["why"])
        self.assertEqual(got["translation-coverage"]["status"], "ok")


class CiShWordsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.script = (REPO / "scripts/ci.sh").read_text()

    def test_the_cheap_gate_sits_between_the_cheap_checks_and_the_suites(self) -> None:
        order = [self.script.index(s) for s in ("step secrets secrets_scan", "step tools tools_run", "\n  cheap_gate\n",
                                                "step pytest-backend pytest_in", "step vitest vitest_run",
                                                "step uiqa-crawl env")]
        self.assertEqual(order, sorted(order))

    def test_the_load_is_bounded_labeled_and_removed(self) -> None:
        start = self.script.index("crawl_only_run() {")
        body = self.script[start:self.script.index("\n}\n", start)]
        self.assertIn('"${DOCKER_RUN[@]}" -d --name', body)        # --rm, the run's label and the CI weight
        self.assertIn('sleep "$2"', body)                          # ends by itself
        self.assertIn('docker rm -f "${names[@]}"', body)
        self.assertIn('UIQA_ONLY="$CRAWL_ONLY"', body)

    def test_a_passed_key_has_an_age(self) -> None:
        start = self.script.index("  passed() {")
        self.assertIn("CI_REUSE_MAX_AGE_H", self.script[start:self.script.index("\n  }\n", start)])


if __name__ == "__main__":
    unittest.main()
