"""scripts/ci.sh's runner side (`--exec`): one run in a lane at a time, and a run
whose client is gone stops itself.

The client's lane lock frees when the client dies, but the runner side used to
run on, through the next run's tree copy and its clearing of the lane's logs
(a lane's logs "vanished" mid-run, 2026-12-02). Each test runs the real ci.sh
--exec in a throwaway HOME with an empty plan; `docker` on PATH is a stub.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

FAKE_DOCKER = r"""#!/usr/bin/env bash
# Logs every call. `docker ps` answers from files the test writes ($HOME/ps-run:
# "<id> <run label>" lines; $HOME/ps-lane: ids under an old lane label). A step's
# `docker run` can be made slow: a run that lasts.
# A container the test marks live ($HOME/containers/<id>) ends at `docker rm -f <id>`.
echo "$*" >> "$HOME/docker.log"
[ "$1" = run ] && [ -n "${FAKE_DOCKER_SLEEP:-}" ] && sleep "$FAKE_DOCKER_SLEEP"
if [ "$1" = rm ]; then
  for id in "$@"; do rm -f "$HOME/containers/$id"; done
fi
if [ "$1" = ps ]; then
  case "$*" in
    *"label=homeframe.ci.run="*)          # one run's containers: their ids
      want="$*"; want="${want#*label=homeframe.ci.run=}"; want="${want%% *}"
      awk -v w="$want" '$2 == w {print $1}' "$HOME/ps-run" 2>/dev/null ;;
    *"label=homeframe.ci.run "*|*"label=homeframe.ci.run --format"*) cat "$HOME/ps-run" 2>/dev/null ;;
    *"label=homeframe.ci.lane=1"*) cat "$HOME/ps-lane" 2>/dev/null ;;
  esac
fi
exit 0
"""


def _flock_free(path: Path) -> bool:
    return subprocess.run(["flock", "-n", str(path), "true"]).returncode == 0


class RunnerLaneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="hf-runner-lane-"))
        self.lane = self.home / "ci" / "lanes" / "1"
        (self.lane / "repo" / "scripts").mkdir(parents=True)
        (self.lane / "logs").mkdir()
        shutil.copy(REPO / "scripts" / "ci.sh", self.lane / "repo" / "scripts" / "ci.sh")
        shutil.copy(REPO / "scripts" / "ci_flaky.py", self.lane / "repo" / "scripts" / "ci_flaky.py")
        (self.lane / "files.list").write_bytes(b"scripts/ci.sh\0")
        plan = subprocess.run(["python3", "scripts/ci_select.py", "--format", "sh"], cwd=REPO, input="",
                              capture_output=True, text=True, check=True).stdout
        (self.lane / "plan.sh").write_text(
            plan + 'declare -- CI_UIQA_MODE="none"\ndeclare -- CI_ADMIN_CRAWL="0"\ndeclare -- CI_DEMO_SITE="0"\n'
            'declare -- KEEP_GOING="0"\ndeclare -- RED="0"\ndeclare -- CI_DEB13="0"\nLANE=1\nTAIL=40\n'
            'LOGDIR="$HOME/ci/lanes/1/logs"\nEXEC_FILES="$HOME/ci/lanes/1/files.list"\n')
        self.bin = self.home / "bin"
        self.bin.mkdir()
        (self.bin / "docker").write_text(FAKE_DOCKER)
        (self.bin / "docker").chmod(0o755)
        self.procs: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for p in self.procs:
            if p.poll() is None:
                os.killpg(p.pid, 9)
                p.wait()
        shutil.rmtree(self.home, ignore_errors=True)

    def env(self, **extra: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CI_", "UIQA_"))}
        env.update(HOME=str(self.home), PATH=f"{self.bin}:{env['PATH']}")
        env.update(extra)
        return env

    def start(self, **extra: str) -> subprocess.Popen:
        p = subprocess.Popen(["bash", "scripts/ci.sh", "--exec", str(self.lane / "plan.sh")],
                             cwd=self.lane / "repo", env=self.env(**extra), stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             start_new_session=True)   # its own group, as sshd gives it
        self.procs.append(p)
        return p

    def test_a_run_ends_promptly_and_frees_the_lane(self) -> None:
        t0 = time.monotonic()
        out, _ = self.start().communicate(timeout=30)
        self.assertIn("::ci-done:: 0", out)
        # The keepalive's sleep must not keep the channel open after the run.
        self.assertLess(time.monotonic() - t0, 10)
        self.assertTrue(_flock_free(self.lane / "run.lock"))

    def test_a_second_run_in_a_held_lane_touches_nothing(self) -> None:
        held = subprocess.Popen(["flock", str(self.lane / "run.lock"), "sleep", "60"], start_new_session=True)
        self.procs.append(held)
        end = time.monotonic() + 5
        while _flock_free(self.lane / "run.lock") and time.monotonic() < end:
            time.sleep(0.1)
        (self.lane / "logs" / "theirs.log").write_text("the other run's log")
        p = self.start(CI_LANE_WAIT="1")
        out, _ = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 2, out)
        self.assertIn("still runs another run", out)
        self.assertNotIn("::ci-done::", out)
        self.assertTrue((self.lane / "logs" / "theirs.log").exists(), "its logs were cleared")
        self.assertTrue((self.lane / "repo" / "scripts" / "ci.sh").exists())

    def fake_old_run(self) -> subprocess.Popen:
        """A run of an older ci.sh in lane 1 (no run.lock), as `ps` shows it."""
        p = subprocess.Popen(["bash", "-c", f'exec -a "bash scripts/ci.sh --exec {self.lane / "plan.sh"}" sleep 60'],
                             start_new_session=True)
        self.procs.append(p)
        time.sleep(0.3)
        return p

    def test_an_older_run_whose_client_is_gone_is_stopped_by_its_own_group(self) -> None:
        old = self.fake_old_run()                # its parent is not sshd: orphaned
        (self.home / "ps-lane").write_text("oldcrawl\n")
        out, _ = self.start().communicate(timeout=30)
        self.assertIn("::ci-done:: 0", out)
        self.assertIn(f"stopping run {old.pid}, whose client is gone", out)
        self.assertIsNotNone(old.wait(timeout=5))
        self.assertIn("rm -f oldcrawl", (self.home / "docker.log").read_text())

    def claim(self, **extra: str) -> subprocess.CompletedProcess:
        """lane_claim as the client sends it over ssh before it copies the tree."""
        text = (REPO / "scripts" / "ci.sh").read_text()
        func = text[text.index("lane_claim() {"):]
        func = func[:func.index("\n}\n") + 3]
        return subprocess.run(["bash", "-s"], input=f"{func}\nlane_claim 1\n", env=self.env(**extra),
                              capture_output=True, text=True, timeout=60)

    def test_an_orphaned_run_with_a_live_container_frees_the_lane(self) -> None:
        # Issue 80: the orphan's `docker run` client outlives the TERM to its
        # group (it passes the signal to its container and waits for it), and
        # it holds run.lock, inherited from the run, as long as the container
        # lives. Its container must go by the run's id for the lane to free.
        (self.home / "containers").mkdir()
        old = self.home / "old" / "scripts"
        old.mkdir(parents=True)
        (old / "ci.sh").write_text(
            'exec 7>"$HOME/ci/lanes/1/run.lock"; flock 7\n'
            'id="1.$$.$(awk \'{print $22}\' /proc/$$/stat)"\n'
            'echo "c-orphan $id" >> "$HOME/ps-run"; touch "$HOME/containers/c-orphan"\n'
            '( trap "" TERM; while [ -e "$HOME/containers/c-orphan" ]; do sleep 0.1; done ) &\n'
            'touch "$HOME/old-started"; wait\n')
        orphan = subprocess.Popen(["bash", str(old / "ci.sh"), "--exec", str(self.lane / "plan.sh")],
                                  env=self.env(), start_new_session=True)
        self.procs.append(orphan)
        end = time.monotonic() + 10
        while not (self.home / "old-started").exists() and time.monotonic() < end:
            time.sleep(0.1)
        self.assertFalse(_flock_free(self.lane / "run.lock"), "the orphan holds the lane")
        # Another run's container in the same lane, still going, is not touched.
        alive = subprocess.Popen(["sleep", "60"], start_new_session=True)
        self.procs.append(alive)
        start = Path(f"/proc/{alive.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        with (self.home / "ps-run").open("a") as fh:
            fh.write(f"c-live 1.{alive.pid}.{start}\n")

        claimed = self.claim(CI_LANE_WAIT="10")
        self.assertEqual(claimed.returncode, 0, claimed.stdout + claimed.stderr)
        self.assertIn(f"stopping run {orphan.pid}, whose client is gone", claimed.stdout)
        self.assertIsNotNone(orphan.wait(timeout=5))
        log = (self.home / "docker.log").read_text()
        self.assertIn(f"label=homeframe.ci.run=1.{orphan.pid}.", log)
        self.assertIn("rm -f c-orphan", log)
        self.assertNotIn("rm -f c-live", log)
        self.assertFalse((self.home / "containers" / "c-orphan").exists())
        self.assertTrue(_flock_free(self.lane / "run.lock"), "the orphan's docker client still holds the lane")
        out, _ = self.start().communicate(timeout=30)
        self.assertIn("::ci-done:: 0", out)

    def test_an_older_run_whose_client_is_connected_is_left_alone(self) -> None:
        old = self.fake_old_run()
        (self.home / "logs.marker").write_text("x")
        p = self.start(CI_LANE_WAIT="2", CI_LIVE_PARENT="^python")   # its parent stands in for sshd
        out, _ = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 2, out)
        self.assertIn("client connected", out)
        self.assertIsNone(old.poll(), "a connected run must be left alone")
        log = self.home / "docker.log"
        self.assertNotIn("rm -f", log.read_text() if log.exists() else "")

    def test_only_containers_of_runs_that_are_gone_are_removed(self) -> None:
        alive = subprocess.Popen(["sleep", "60"], start_new_session=True)
        self.procs.append(alive)
        start = Path(f"/proc/{alive.pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        (self.home / "ps-run").write_text(f"gone 1.999999.12345\nlive 1.{alive.pid}.{start}\nother 2.999999.1\n")
        out, _ = self.start().communicate(timeout=30)
        self.assertIn("::ci-done:: 0", out)
        log = (self.home / "docker.log").read_text()
        self.assertIn("rm -f gone", log)
        self.assertNotIn("rm -f live", log)      # a run still going in the lane's id space
        self.assertNotIn("rm -f other", log)     # another lane's

    def test_a_run_whose_client_is_gone_stops_itself(self) -> None:
        plan = self.lane / "plan.sh"
        plan.write_text(plan.read_text() + "CI_DOCS_MODE=full\n")   # a step that runs a container
        p = self.start(CI_KEEPALIVE="1", FAKE_DOCKER_SLEEP="60")
        end = time.monotonic() + 10
        while _flock_free(self.lane / "run.lock") and time.monotonic() < end:
            time.sleep(0.1)
        self.assertFalse(_flock_free(self.lane / "run.lock"), "the run holds its lane")
        log = self.home / "docker.log"
        end = time.monotonic() + 15                 # its step's container is going
        while not (log.exists() and "run --rm" in log.read_text()) and time.monotonic() < end:
            time.sleep(0.1)
        p.stdout.close()                       # the ssh channel goes away
        p.wait(timeout=15)
        end = time.monotonic() + 10
        while not _flock_free(self.lane / "run.lock") and time.monotonic() < end:
            time.sleep(0.2)
        self.assertTrue(_flock_free(self.lane / "run.lock"), "the lane stays held by a run nobody reads")
        # Its containers went by its own run id, and the next run in the lane is clean.
        log = (self.home / "docker.log").read_text()
        self.assertIn("--filter label=homeframe.ci.run=1.", log)
        (self.lane / "logs" / "old.log").write_text("from the stopped run")
        out, _ = self.start().communicate(timeout=30)
        self.assertIn("::ci-done:: 0", out)
        self.assertFalse((self.lane / "logs" / "old.log").exists())


if __name__ == "__main__":
    unittest.main()
