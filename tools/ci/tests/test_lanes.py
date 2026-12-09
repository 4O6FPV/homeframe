"""scripts/ci.sh's runner lanes: locks, the priority lane, superseded runs.

Each test runs the real ci.sh in a throwaway git repo against a fake runner:
`ssh` and `rsync` on PATH are stubs, so a "remote" run takes a lane here, streams
a canned result and records it, and nothing leaves this host. Lanes are held by
plain `flock` processes standing in for other runs.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

FAKE_SSH = r"""#!/usr/bin/env bash
# The runner: answers the health check, takes the run, streams a result.
case "$*" in
  *--exec*)
    ls -l /proc/$$/fd > "$FAKE_DIR/ssh-fds.$$" 2>&1
    sleep "${FAKE_SLEEP:-0}"
    echo '::ci-done:: 0 1'
    ;;
esac
exit 0
"""


def _wait(pred, timeout: float, what: str) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


def _flock_free(path: Path) -> bool:
    return subprocess.run(["flock", "-n", str(path), "true"]).returncode == 0


class LaneTests(unittest.TestCase):
    def setUp(self) -> None:
        # No "ci.sh" in these paths: lane_orphans() tells runs apart by that name.
        self.tmp = Path(tempfile.mkdtemp(prefix="hf-lanes-"))
        self.procs: list[subprocess.Popen] = []
        repo = self.tmp / "repo"
        (repo / "scripts").mkdir(parents=True)
        shutil.copy(REPO / "scripts/ci.sh", repo / "scripts/ci.sh")
        shutil.copy(REPO / "scripts/ci_select.py", repo / "scripts/ci_select.py")
        shutil.copy(REPO / "scripts/ci_reuse.py", repo / "scripts/ci_reuse.py")    # the nearest green tree, input keys
        shutil.copy(REPO / "scripts/ci_flaky.py", repo / "scripts/ci_flaky.py")    # a failed step's retry
        shutil.copy(REPO / "scripts/ci_report.py", repo / "scripts/ci_report.py")  # the run's one report
        shutil.copy(REPO / "scripts/set-owner.sh", repo / "scripts/set-owner.sh")   # the owner-files step
        shutil.copy(REPO / "scripts/changelog.py", repo / "scripts/changelog.py")   # the changelog step
        (repo / "scripts/check-private.sh").write_text("#!/bin/sh\nexit 0\n")
        (repo / "scripts/check-private.sh").chmod(0o755)
        # ci.sh hashes what the crawls and the demo are made of: one file each.
        for d in ("frontend/src", "frontend/admin", "frontend/demo"):
            (repo / d).mkdir(parents=True)
            (repo / d / "a.js").write_text("export {};\n")
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-qm", "t"], check=True)
        self.repo = repo
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "ssh").write_text(FAKE_SSH)
        (self.bin / "rsync").write_text("#!/bin/sh\nexit 0\n")
        for f in ("ssh", "rsync"):
            (self.bin / f).chmod(0o755)
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.conf = self.tmp / "runner"

    def tearDown(self) -> None:
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            p.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lane(self, n: int) -> Path:
        return self.state / f"lane-ci_fake.invalid-{n}.lock"

    def runner(self, lanes: int) -> None:
        self.conf.write_text(f"# test\nci@fake.invalid\nlanes={lanes}\n")

    def env(self, **extra: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CI_", "UIQA_"))}
        env.update(PATH=f"{self.bin}:{env['PATH']}", HOMEFRAME_CI_STATE=str(self.state),
                   HOMEFRAME_CI_RUNNER_CONF=str(self.conf), FAKE_DIR=str(self.tmp),
                   CI_UIQA_SET="none")
        env.update(extra)
        return env

    def start(self, **extra: str) -> subprocess.Popen:
        p = subprocess.Popen(["bash", "scripts/ci.sh", "--base", "HEAD"], cwd=self.repo,
                             env=self.env(**extra), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, start_new_session=True)
        self.procs.append(p)
        return p

    def hold(self, n: int) -> subprocess.Popen:
        """Another run on lane n (a flock process; no ci.sh in its name)."""
        self.lane(n).touch()
        p = subprocess.Popen(["flock", str(self.lane(n)), "sleep", "120"], start_new_session=True)
        self.procs.append(p)
        _wait(lambda: not _flock_free(self.lane(n)), 5, f"lane {n} held")
        return p

    def queued(self) -> list[Path]:
        return sorted((self.state / "queue-ci_fake.invalid").glob("[0-9]*"))

    def test_run_takes_a_lane_and_is_green(self) -> None:
        self.runner(3)
        out = subprocess.run(["bash", "scripts/ci.sh", "--base", "HEAD"], cwd=self.repo,
                             env=self.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("lane 2", out.stdout)   # an ordinary run leaves lane 1 for last
        self.assertIn("CI-GREEN", out.stdout)

    def test_helpers_never_hold_the_lane(self) -> None:
        """A run that dies leaves its pipeline (ssh, tee, grep) going; the lane frees anyway."""
        self.runner(1)
        p = self.start(FAKE_SLEEP="60")
        _wait(lambda: list(self.tmp.glob("ssh-fds.*")), 30, "the stream to start")
        fds = next(self.tmp.glob("ssh-fds.*")).read_text()
        self.assertNotIn("lane-", fds)
        self.assertNotIn("sha-locks", fds)
        self.assertFalse(_flock_free(self.lane(1)), "the live run holds its lane")
        stream = int(next(self.tmp.glob("ssh-fds.*")).name.split(".")[1])
        os.kill(p.pid, signal.SIGKILL)          # only ci.sh itself: its helpers live on
        _wait(lambda: _flock_free(self.lane(1)), 10, "the lane to free after its run died")
        # ...but not the ssh that streams the runner side: with it gone, the runner
        # side stops itself (tools/ci/tests/test_runner_lane.py).
        def gone(pid: int) -> bool:
            try:
                return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
            except OSError:
                return True
        _wait(lambda: gone(stream), 10, "the stream's ssh to end with its run")

    def test_orphaned_holders_are_reported_not_killed(self) -> None:
        self.runner(1)
        holder = self.hold(1)
        pids = subprocess.run(["pgrep", "-s", str(holder.pid)], capture_output=True, text=True).stdout.split()
        p = self.start()
        time.sleep(4)
        os.killpg(p.pid, signal.SIGKILL)
        out = p.stdout.read()
        self.assertIn("lane 1 is held by orphaned pids", out)
        self.assertIn("Free it with: kill", out)
        self.assertTrue(any(pid in out for pid in pids), out)
        self.assertIsNone(holder.poll(), "the holder must be left alone")

    def test_older_queued_run_of_a_worktree_is_superseded(self) -> None:
        self.runner(1)
        self.hold(1)
        older = self.start()
        _wait(lambda: len(self.queued()) == 1, 20, "the first run to queue")
        newer = self.start()
        self.assertEqual(older.wait(timeout=20), 3)
        self.assertIn("SUPERSEDED", older.stdout.read())
        self.assertIsNone(newer.poll(), "the newer run keeps waiting")

    def test_priority_run_gets_lane_1_and_others_keep_off_it(self) -> None:
        self.runner(2)
        one = self.hold(1)
        self.hold(2)
        prio = self.start(CI_PRIORITY="1", FAKE_SLEEP="30")
        _wait(lambda: len(self.queued()) == 1, 20, "the priority run to queue")
        other = self.start()
        _wait(lambda: len(self.queued()) == 2, 20, "the other run to queue")
        time.sleep(1)
        os.killpg(one.pid, signal.SIGKILL)
        one.wait()
        _wait(lambda: len(self.queued()) == 1, 15, "the priority run to take a lane")
        # The one still queued is the ordinary run: lane 1 went to the priority run.
        self.assertIn("prio=0", self.queued()[0].read_text())
        os.killpg(prio.pid, signal.SIGKILL)
        os.killpg(other.pid, signal.SIGKILL)
        self.assertIn("lane 1", prio.stdout.read())
        self.assertIn("kept for a priority run", other.stdout.read())


if __name__ == "__main__":
    unittest.main()
