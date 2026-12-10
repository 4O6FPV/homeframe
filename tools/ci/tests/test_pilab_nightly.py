"""scripts/pilab-nightly.sh: the Pi lab's slot on the runner.

The real script in a throwaway git repo against a fake runner (`ssh` and
`rsync` on PATH are stubs): it must take every CI lane before the lab starts,
hand none of the locks to its children, skip with a recorded reason when CI
keeps a lane, stop the lab before it lets go when it is killed, and never
write a record the deploy gate reads.
"""

from __future__ import annotations

import json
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
# The runner: answers the check, takes the tree, runs the "lab".
case "$*" in
  *--cleanup*) echo cleanup >> "$FAKE_DIR/calls" ;;
  *"exec tools/pilab/nightly.sh"*)
    echo lab >> "$FAKE_DIR/calls"
    ls -l /proc/$$/fd > "$FAKE_DIR/ssh-fds" 2>&1
    printf '::pilab-stage:: matrix ok 12 20 of 20 kiosk starts alive\r\n'
    sleep "${FAKE_SLEEP:-0}"
    printf '::pilab-stage:: taps %s 30 %s\r\n' "${FAKE_TAPS:-ok}" "${FAKE_DETAIL:-18 errands ok}"
    [ "${FAKE_TAPS:-ok}" = ok ] && n=0 || n=1
    printf '::pilab-done:: %s\r\n' "$n"
    exit "$n" ;;
  *"tar -x"*) cat > /dev/null; echo tree >> "$FAKE_DIR/calls" ;;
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


class PilabNightlyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="hf-pilab-"))
        self.procs: list[subprocess.Popen] = []
        repo = self.tmp / "repo"
        (repo / "scripts").mkdir(parents=True)
        shutil.copy(REPO / "scripts/pilab-nightly.sh", repo / "scripts/pilab-nightly.sh")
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
        self.conf.write_text("# test\nci@fake.invalid\nlanes=3\n")

    def tearDown(self) -> None:
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            p.wait()
            if p.stdout:
                p.stdout.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lock(self, name: str) -> Path:
        return self.state / f"{name}.lock"

    def lane(self, n: int) -> Path:
        return self.lock(f"lane-ci_fake.invalid-{n}")

    def env(self, **extra: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CI_", "PILAB_", "HOMEFRAME_CI_"))}
        env.update(PATH=f"{self.bin}:{env['PATH']}", HOMEFRAME_CI_STATE=str(self.state),
                   HOMEFRAME_CI_RUNNER_CONF=str(self.conf), FAKE_DIR=str(self.tmp))
        env.update(extra)
        return env

    def run_lab(self, *args: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", "scripts/pilab-nightly.sh", *args], cwd=self.repo, env=self.env(**extra),
                              capture_output=True, text=True, timeout=120)

    def start(self, *args: str, **extra: str) -> subprocess.Popen:
        p = subprocess.Popen(["bash", "scripts/pilab-nightly.sh", *args], cwd=self.repo, env=self.env(**extra),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        self.procs.append(p)
        return p

    def hold(self, path: Path) -> subprocess.Popen:
        path.touch()
        p = subprocess.Popen(["flock", str(path), "sleep", "120"], start_new_session=True)
        self.procs.append(p)
        _wait(lambda: not _flock_free(path), 5, f"{path.name} held")
        return p

    def record(self) -> dict:
        return json.loads((self.state / "pilab" / "last.json").read_text())

    def calls(self) -> list[str]:
        try:
            return (self.tmp / "calls").read_text().split()
        except OSError:
            return []

    def test_green_night(self) -> None:
        out = self.run_lab()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        rec = self.record()
        self.assertEqual(rec["result"], "green")
        self.assertEqual([(s["name"], s["status"], s["seconds"]) for s in rec["stages"]],
                         [("matrix", "ok", 12), ("taps", "ok", 30)])
        self.assertEqual(rec["stages"][0]["detail"], "20 of 20 kiosk starts alive")
        summary = (self.state / "pilab" / "SUMMARY").read_text()
        self.assertIn("GREEN", summary)
        self.assertIn("2 of 2 stages ok", summary)
        self.assertEqual(len(summary.splitlines()), 1)
        day = json.loads((self.state / "pilab" / (time.strftime("%Y-%m-%d") + ".json")).read_text())
        self.assertEqual(day["sha"], rec["sha"])
        # Not the deploy gate's business: no run record, no NIGHTLY-RED.
        self.assertFalse((self.state / "runs").exists())
        self.assertFalse((self.state / "NIGHTLY-RED").exists())

    def test_red_night_blocks_nothing(self) -> None:
        out = self.run_lab(FAKE_TAPS="fail", FAKE_DETAIL="exit 1: first load: tile: NOTHING ARRIVED")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        rec = self.record()
        self.assertEqual(rec["result"], "red")
        self.assertIn("failed: taps", rec["reason"])
        self.assertIn("NOTHING ARRIVED", rec["reason"])
        self.assertIn("RED", (self.state / "pilab" / "SUMMARY").read_text())
        self.assertFalse((self.state / "runs").exists())
        self.assertFalse((self.state / "NIGHTLY-RED").exists())

    def test_holds_every_lane_while_the_lab_runs(self) -> None:
        self.lane(5).touch()       # a lane some run was once given beyond lanes=3
        p = self.start(FAKE_SLEEP="60")
        _wait(lambda: (self.tmp / "ssh-fds").exists(), 30, "the lab to start")
        for path in (self.lane(1), self.lane(2), self.lane(3), self.lane(5), self.lock("capture-ci_fake.invalid")):
            self.assertFalse(_flock_free(path), f"{path.name} is held while the lab runs")
        fds = (self.tmp / "ssh-fds").read_text()
        self.assertNotIn("lane-", fds)
        self.assertNotIn("capture-", fds)
        self.assertNotIn("pilab-ci_fake", fds)
        # A CI run that waits can say who has the runner, and since when.
        self.assertIn("since=", self.lock("pilab-ci_fake.invalid").read_text())
        # Killed outright: the lab is stopped on the runner, and then the lanes are free.
        os.kill(p.pid, signal.SIGKILL)
        _wait(lambda: _flock_free(self.lane(1)) and _flock_free(self.lane(3)), 20, "the lanes to free")
        self.assertIn("cleanup", self.calls())

    def test_skips_when_ci_keeps_a_lane(self) -> None:
        self.hold(self.lane(2))
        out = self.run_lab("--wait", "0")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        rec = self.record()
        self.assertEqual(rec["result"], "skipped")
        self.assertIn("lane(s) 2", rec["reason"])
        self.assertEqual(rec["stages"], [])
        self.assertIn("SKIPPED", (self.state / "pilab" / "SUMMARY").read_text())
        self.assertNotIn("lab", self.calls())
        self.assertNotIn("tree", self.calls())
        # What it took while it waited is let go.
        self.assertTrue(_flock_free(self.lane(1)))
        self.assertTrue(_flock_free(self.lane(3)))

    def test_waits_for_a_run_that_is_going(self) -> None:
        other = self.hold(self.lane(1))
        p = self.start("--wait", "1")
        _wait(lambda: not _flock_free(self.lane(3)), 20, "the free lanes to be taken")
        self.assertNotIn("lab", self.calls())       # nothing starts beside the CI run
        os.killpg(other.pid, signal.SIGKILL)
        self.assertEqual(p.wait(timeout=60), 0)
        self.assertEqual(self.record()["result"], "green")

    def test_one_lab_at_a_time(self) -> None:
        self.hold(self.lock("pilab-ci_fake.invalid"))
        out = self.run_lab()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.record()["result"], "skipped")
        self.assertIn("another Pi lab run", self.record()["reason"])


if __name__ == "__main__":
    unittest.main()
