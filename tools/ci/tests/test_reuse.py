"""scripts/ci_reuse.py: which earlier green run a CI run may diff against, when an
identical tree needs nothing run again, the publish gate, and the crawls' input keys."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("ci_reuse", REPO / "scripts/ci_reuse.py")
ci_reuse = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_reuse)

GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}


class Repo:
    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        for path in ci_reuse.MACHINERY:
            self.write(path, f"# {path} v1\n")
        self.write("backend/homeframe/a.py", "A = 1\n")
        self.base = self.commit("start")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.root, env=GIT_ENV, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, path: str, text: str) -> None:
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def commit(self, msg: str, *, allow_empty: bool = False) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg, *(["--allow-empty"] if allow_empty else []))
        return self.git("rev-parse", "HEAD")

    def change(self, path: str, text: str) -> str:
        self.write(path, text)
        return self.commit(f"change {path}")


def iso(hours_ago: float = 0.0) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).astimezone().isoformat(timespec="seconds")


class ReuseCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.repo = Repo(tmp / "repo")
        self.state = tmp / "state"
        (self.state / "runs").mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def record(self, sha: str, **kw) -> dict:
        rec = {"sha": sha, "base": self.repo.base, "full": False, "dirty": False, "result": "green",
               "green_for_sha": True, "overrides": {}, "started": iso(1), "finished": iso(0.5),
               "logs": f"/logs/{sha}"}
        rec.update(kw)
        path = self.state / "runs" / f"{sha}.json"
        path.write_text(json.dumps(rec))
        # Newest first is by modification time: keep the order records are made in.
        t = time.time() + len(list((self.state / "runs").iterdir()))
        os.utime(path, (t, t))
        return rec

    def choose(self, head: str = "HEAD", base: str | None = None, **kw) -> dict:
        return ci_reuse.choose_base(self.state, head, base or self.repo.base, self.repo.root, **kw)


class ChooseBaseTests(ReuseCase):
    def test_no_records_diffs_against_the_base_asked_for(self) -> None:
        self.repo.change("backend/homeframe/b.py", "B = 1\n")
        got = self.choose()
        self.assertEqual(got["diff_base"], self.repo.base)
        self.assertEqual(got["from"], "")

    def test_a_nearer_green_ancestor_is_the_diff_base_and_the_coverage_stays(self) -> None:
        branch = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(branch)                       # the branch went green against the base
        head = self.repo.change("frontend/demo/fixtures/capture.json", "{}\n")   # the lead's re-capture
        got = self.choose(head)
        self.assertEqual(got["diff_base"], branch)
        self.assertEqual(got["covers"], self.repo.base)   # what homelab.sh's gate reads as `base`
        self.assertFalse(got["same_tree"])
        self.assertIn("1 file(s) changed since", got["why"])

    def test_an_identical_tree_needs_nothing_run_again(self) -> None:
        branch = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(branch)
        head = self.repo.commit("merge-like commit, same tree", allow_empty=True)
        got = self.choose(head)
        self.assertTrue(got["same_tree"])
        self.assertEqual(got["from"], branch)
        self.assertEqual(got["logs"], f"/logs/{branch}")

    def test_records_that_cannot_stand_in(self) -> None:
        cases = {
            "red": {"result": "red", "green_for_sha": False},
            "dirty": {"dirty": True, "green_for_sha": False},
            "overrides": {"overrides": {"CI_UIQA_SET": "none"}},
            "too old": {"finished": iso(100), "started": iso(101)},
        }
        for name, kw in cases.items():
            with self.subTest(name):
                branch = self.repo.change("backend/homeframe/b.py", f"B = '{name}'\n")
                self.record(branch, **kw)
                head = self.repo.change("docs/x.md", f"{name}\n")
                self.assertEqual(self.choose(head)["from"], "", name)

    def test_a_record_from_before_reuse_existed_is_not_used(self) -> None:
        branch = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        rec = self.record(branch)
        del rec["overrides"]
        (self.state / "runs" / f"{branch}.json").write_text(json.dumps(rec))
        self.repo.change("docs/x.md", "x\n")
        self.assertEqual(self.choose()["from"], "")

    def test_a_reused_record_keeps_its_source_s_age(self) -> None:
        branch = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(branch, finished=iso(1), tested_at=iso(80))
        self.repo.change("docs/x.md", "x\n")
        self.assertEqual(self.choose()["from"], "")

    def test_other_ci_machinery_is_not_used(self) -> None:
        branch = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(branch)
        self.repo.change("scripts/ci.sh", "# v2\n")
        self.assertEqual(self.choose()["from"], "")

    def test_a_commit_that_is_not_an_ancestor_is_not_used(self) -> None:
        side = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(side)
        self.repo.git("checkout", "-q", "-b", "other", self.repo.base)
        self.repo.change("backend/homeframe/c.py", "C = 1\n")
        self.assertEqual(self.choose()["from"], "")

    def test_it_must_cover_at_least_the_base_asked_for(self) -> None:
        # Green against a newer base than the one asked for now: it covers too little.
        mid = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        branch = self.repo.change("backend/homeframe/c.py", "C = 1\n")
        self.record(branch, base=mid)
        self.repo.change("docs/x.md", "x\n")
        self.assertEqual(self.choose(base=self.repo.base)["from"], "")
        # A full run covers its whole tree, whatever its base was.
        self.record(branch, base=mid, full=True)
        got = self.choose(base=self.repo.base)
        self.assertEqual(got["from"], branch)
        self.assertEqual(got["covers"], self.repo.base)

    def test_the_nearest_wins_and_a_farther_one_is_not_taken(self) -> None:
        one = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(one)
        two = self.repo.change("backend/homeframe/c.py", "C = 1\n")
        self.record(two)
        self.repo.change("docs/x.md", "x\n")
        self.assertEqual(self.choose()["from"], two)

    def test_not_nearer_than_the_base_keeps_the_base(self) -> None:
        self.record(self.repo.base)            # the base itself: no gain
        self.repo.change("docs/x.md", "x\n")
        self.assertEqual(self.choose()["from"], "")

    def test_the_cli_prints_shell_assignments(self) -> None:
        branch = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(branch)
        self.repo.commit("same tree", allow_empty=True)
        out = subprocess.run(["python3", str(REPO / "scripts/ci_reuse.py"), "base", "--state", str(self.state),
                              "--base", self.repo.base], cwd=self.repo.root, capture_output=True, text=True,
                             check=True).stdout
        self.assertIn(f"REUSE_FROM={branch}", out.splitlines())
        self.assertIn("REUSE_SAME_TREE=1", out.splitlines())


class PublishGateTests(ReuseCase):
    def test_full_green_on_the_tree_passes(self) -> None:
        sha = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(sha, full=True)
        good, msg = ci_reuse.check_publish(self.state, "HEAD", self.repo.root)
        self.assertTrue(good, msg)

    def test_the_same_tree_under_another_commit_passes(self) -> None:
        sha = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(sha, full=True)
        self.repo.commit("same tree", allow_empty=True)
        self.assertTrue(ci_reuse.check_publish(self.state, "HEAD", self.repo.root)[0])

    def test_what_does_not_pass(self) -> None:
        cases = {"targeted": {"full": False}, "red": {"full": True, "result": "red", "green_for_sha": False},
                 "overrides": {"full": True, "overrides": {"CI_UIQA_SET": "fast"}},
                 "unknown overrides": {"full": True, "overrides": None}}
        for name, kw in cases.items():
            with self.subTest(name):
                sha = self.repo.change("backend/homeframe/b.py", f"B = '{name}'\n")
                self.record(sha, **kw)
                good, msg = ci_reuse.check_publish(self.state, "HEAD", self.repo.root)
                self.assertFalse(good, name)
                self.assertIn("no full CI green", msg)

    def test_a_full_green_for_another_tree_does_not_pass(self) -> None:
        sha = self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.record(sha, full=True)
        self.repo.change("backend/homeframe/b.py", "B = 2\n")
        self.assertFalse(ci_reuse.check_publish(self.state, "HEAD", self.repo.root)[0])


class InputKeyTests(ReuseCase):
    def key(self, step: str = "uiqa-crawl", extra: str = "fast") -> str:
        return ci_reuse.input_key(step, "HEAD", self.repo.root, extra)

    def test_tests_and_docs_do_not_change_it_and_code_does(self) -> None:
        self.repo.change("frontend/src/a.js", "export const a = 1;\n")
        before = self.key()
        self.repo.change("frontend/src/a.test.js", "test\n")
        self.repo.change("frontend/src/README.md", "docs\n")
        self.repo.change("backend/homeframe/b.py", "B = 1\n")       # not the crawl's input
        self.assertEqual(self.key(), before)
        self.repo.change("frontend/src/a.js", "export const a = 2;\n")
        self.assertNotEqual(self.key(), before)

    def test_the_set_is_part_of_the_key(self) -> None:
        self.repo.change("frontend/src/a.js", "export const a = 1;\n")
        self.assertNotEqual(self.key(extra="fast"), self.key(extra="full"))

    def test_the_lockfile_is_an_input(self) -> None:
        self.repo.change("frontend/src/a.js", "export const a = 1;\n")
        before = self.key()
        self.repo.change("frontend/package-lock.json", "{}\n")
        self.assertNotEqual(self.key(), before)

    def test_the_admin_crawl_reads_the_api_not_the_rest_of_the_backend(self) -> None:
        self.repo.change("backend/homeframe/api/x.py", "X = 1\n")
        before = self.key("admin-crawl", "")
        self.repo.change("backend/homeframe/b.py", "B = 1\n")
        self.assertEqual(self.key("admin-crawl", ""), before)
        self.repo.change("backend/homeframe/api/x.py", "X = 2\n")
        self.assertNotEqual(self.key("admin-crawl", ""), before)


    def test_the_admin_crawls_own_code_and_baseline_are_inputs(self) -> None:
        self.repo.change("backend/homeframe/api/x.py", "X = 1\n")
        for path in ("tools/admincrawl/crawl.py", "tools/admincrawl/baseline.json", "scripts/admin-crawl.sh"):
            with self.subTest(path):
                before = self.key("admin-crawl", "")
                self.repo.change(path, f"# {path}\n")
                self.assertNotEqual(self.key("admin-crawl", ""), before)


class TouchesTests(unittest.TestCase):
    """An uncommitted change is not in the key: ci.sh asks `touches` instead."""

    def run_touches(self, files: list[str]) -> tuple[int, list[str]]:
        out = subprocess.run([sys.executable, str(REPO / "scripts/ci_reuse.py"), "touches", "admin-crawl"],
                             input="".join(f + "\n" for f in files), capture_output=True, text=True)
        return out.returncode, out.stdout.split()

    def test_a_diff_to_the_crawls_code_or_baseline_selects_it(self) -> None:
        for path in ("tools/admincrawl/baseline.json", "tools/admincrawl/crawl.py", "scripts/admin-crawl.sh",
                     "tools/uiqa/crawl/a11y.py", "frontend/admin/App.tsx", "backend/homeframe/api/x.py"):
            with self.subTest(path):
                self.assertEqual(self.run_touches(["docs/a.md", path]), (0, [path]))

    def test_other_changes_do_not(self) -> None:
        code, hit = self.run_touches(["backend/homeframe/b.py", "frontend/admin/a.test.tsx",
                                      "tools/admincrawl/README.md", "tools/admincrawlish/x.py", ""])
        self.assertEqual((code, hit), (1, []))

    def test_ci_sh_asks_it_for_uncommitted_changes(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('python3 scripts/ci_reuse.py touches admin-crawl <<< "$UNCOMMITTED"', script)


class CiShTests(unittest.TestCase):
    """ci.sh keeps homelab.sh's contract and uses the pieces above."""

    def setUp(self) -> None:
        self.script = (REPO / "scripts/ci.sh").read_text()

    def test_the_record_s_base_is_the_coverage(self) -> None:
        self.assertIn('SHA="$SHA" BASE="$COVERS" DIFF_BASE="$BASE"', self.script)

    def test_the_cli_stays_compatible(self) -> None:
        for flag in ("--base)", "--full)", "--plan)", "--keep-going)", "--no-reuse)", "--check-publish)", "--report)",
                     "--crawl-only)", "--repeat)", "--load)", "--fail-fast)"):
            self.assertIn(flag, self.script)

    def test_full_never_reuses(self) -> None:
        self.assertIn('if [ "$FULL" -eq 0 ] && [ "${CI_REUSE:-1}" != 0 ]', self.script)


class FailFastAndPreflightTests(unittest.TestCase):
    """A red cheap check stops a run before the suites (tools/ci/tests/test_credit.py
    runs it); --preflight is the cheap part alone."""

    def setUp(self) -> None:
        self.script = (REPO / "scripts/ci.sh").read_text()

    def test_what_a_red_step_does_is_chosen_once(self) -> None:
        self.assertIn('case "${CI_KEEP_GOING:-}" in 1) ON_RED=never ;; 0) ON_RED=first ;; *) ON_RED=cheap ;; esac', self.script)
        self.assertIn("--keep-going) ON_RED_ARG=never ;;", self.script)
        self.assertIn("--fail-fast) ON_RED_ARG=first ;;", self.script)

    def test_cheap_steps_come_before_any_suite(self) -> None:
        order = [self.script.index(s) for s in ("step ruff ruff_run", "step eslint node_in", "step tsc node_in",
                                                "step secrets secrets_scan", "step actionlint actionlint_run",
                                                "step tools tools_run", "step pytest-backend pytest_in",
                                                "step vitest vitest_run", "step uiqa-crawl env",
                                                "step admin-crawl admin_crawl", "step android-tv android")]
        self.assertEqual(order, sorted(order))

    def test_a_preflight_runs_the_tools_tests(self) -> None:
        start = self.script.index('if [ "$PREFLIGHT" -eq 1 ]; then\n    CI_UIQA_MODE=none')
        self.assertNotIn("CI_TOOLS_SUITES=()", self.script[start:self.script.index("\n  fi\n", start)])

    def test_a_preflight_is_never_a_deploy_gate_record(self) -> None:
        self.assertIn('os.environ["PREFLIGHT"] != "1"', self.script)
        self.assertIn('LOGDIR="$STATE/logs/$SHA-preflight"', self.script)
        self.assertIn(".preflight", self.script)

    def test_fast_leaves_the_browser_steps_to_the_batch(self) -> None:
        start = self.script.index('if [ "$FAST" -eq 1 ]; then\n    echo "ci.sh: --fast')
        block = self.script[start:self.script.index("\n  fi\n", start)]
        for off in ("CI_UIQA_MODE=none", "CI_ADMIN_CRAWL=0", "CI_DEMO_SITE=0", "CI_DEB13=0",
                    'CI_DEMO_DRIFT=""', 'CI_OUTAGE=""', 'CI_TILES_SANDBOX=""'):
            self.assertIn(off, block)
        # The unit suites and the budget stay: they are the branch's check.
        for kept in ("CI_FE_MODE", "CI_BACKEND_MODE", "CI_BUNDLE_BUDGET", "CI_TOOLS_SUITES"):
            self.assertNotIn(kept, block)

    def test_a_run_that_is_not_the_priority_one_shares_the_runner(self) -> None:
        self.assertIn('if [ "$PRIORITY" -eq 0 ] && [ -z "${CI_WORKERS:-}" ]; then\n      CI_WORKERS="${CI_SHARED_WORKERS:-4}"', self.script)

    def test_fast_is_never_a_deploy_gate_record(self) -> None:
        self.assertIn('os.environ["FAST"] != "1"', self.script)
        self.assertIn('LOGDIR="$STATE/logs/$SHA-fast"', self.script)
        self.assertIn("echo .fast", self.script)

    @unittest.skipUnless((REPO / ".git").exists(), "needs a git checkout (a runner lane is a copy of the tree)")
    def test_plan_previews_a_preflight(self) -> None:
        out = subprocess.run(["bash", str(REPO / "scripts/ci.sh"), "--preflight", "--plan", "--base", "HEAD"],
                             cwd=REPO, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("--preflight: the cheap checks only", out.stdout)


if __name__ == "__main__":
    unittest.main()
