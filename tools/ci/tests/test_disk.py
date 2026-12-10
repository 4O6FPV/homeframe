"""Room on the disk (docs/CI.md, "Disk"; issue 205): ci.sh asks where the steps
run before it copies anything, and stops with one plain line when the disk is
nearly full; scripts/ci-runner-prune.sh frees Docker's build cache and unused
volumes on a schedule.

`df` and `docker` on PATH are stubs that answer what the test wrote, and the
"runner" is the fake of test_lanes.py with one addition: it runs what ci.sh
sends it for the disk check, here, against the stub `df`.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.ci.tests import test_lanes   # the module: its tests are not run a second time from here

REPO = Path(__file__).resolve().parents[3]
GB = 1048576  # in df's 1K blocks

# `df -Pk DIR`: one file system for everything, FAKE_FREE_KB free (or per directory).
FAKE_DF = r"""#!/usr/bin/env bash
dir="${!#}"
free="$(cat "$FAKE_DIR/free-kb" 2>/dev/null || echo 99999999)"
mount=/
if [ -f "$FAKE_DIR/docker-free-kb" ] && [ "$dir" = /var/lib/docker ]; then
  free="$(cat "$FAKE_DIR/docker-free-kb")"; mount=/var/lib/docker
fi
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/fake 125000000 1 $free 1% $mount"
"""

FAKE_DOCKER = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/docker.calls"
case "$*" in
  "info -f {{.DockerRootDir}}") [ -f "$FAKE_DIR/no-docker" ] && exit 1; echo "${FAKE_DOCKER_ROOT:-/var/lib/docker}" ;;
  "version -f {{.Server.Version}}") echo "${FAKE_DOCKER_VERSION:-26.1.5}" ;;
  "builder prune"*) echo "Total reclaimed space: 12.3GB" ;;
  "volume prune"*) echo "Total reclaimed space: 1.2GB" ;;
esac
exit 0
"""

# The runner: as test_lanes.py's, and the disk check is run for real, here.
FAKE_SSH = r"""#!/usr/bin/env bash
case "$*" in
  *--exec*)
    touch "$FAKE_DIR/exec-ran"
    echo '::ci-done:: 0 1'
    ;;
  *"mkdir -p"*) touch "$FAKE_DIR/lane-claimed" ;;
  *" bash -s") exec bash -s ;;
esac
exit 0
"""


def stubs(bin_dir: Path) -> None:
    for name, text in (("df", FAKE_DF), ("docker", FAKE_DOCKER)):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)


class DiskLowTests(unittest.TestCase):
    """The function itself, as it is sent to the runner."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="hf-disk-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        stubs(self.bin)
        # Docker's directory exists on the "runner" (the check skips one that does not).
        self.docker_root = self.tmp / "docker"
        self.docker_root.mkdir()
        text = (REPO / "scripts/ci.sh").read_text()
        start = text.index("disk_low() {")
        self.func = text[start:text.index("\n}\n", start) + 3]

    def ask(self, call: str = "disk_low 10", **extra: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith("CI_")}
        env.update(PATH=f"{self.bin}:{env['PATH']}", FAKE_DIR=str(self.tmp), HOME=str(self.tmp),
                   FAKE_DOCKER_ROOT=str(self.docker_root))
        env.update(extra)
        return subprocess.run(["bash", "-s"], input=f"{self.func}\n{call}\n", env=env,
                              capture_output=True, text=True, timeout=30)

    def free(self, gb: float, name: str = "free-kb") -> None:
        (self.tmp / name).write_text(str(int(gb * GB)))

    def test_room_says_nothing(self) -> None:
        self.free(40)
        out = self.ask()
        self.assertEqual((out.returncode, out.stdout), (0, ""), out.stderr)

    def test_a_nearly_full_disk_is_one_plain_line(self) -> None:
        self.free(3.9)
        out = self.ask()
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertEqual(len(out.stdout.strip().splitlines()), 1)
        self.assertIn("the disk is nearly full", out.stdout)
        # One file system holds both places a run writes: said once.
        self.assertEqual(out.stdout.count("3 GB free on /"), 1)
        self.assertIn("a run needs 10 GB (CI_MIN_FREE_GB)", out.stdout)
        self.assertIn("Nothing was run", out.stdout)
        self.assertIn("scripts/ci-runner-prune.sh", out.stdout)

    def test_dockers_own_disk_counts_when_it_is_another(self) -> None:
        if not Path("/var/lib/docker").is_dir():
            self.skipTest("no /var/lib/docker here to stand in for the runner's")
        self.free(40)
        # The stub df answers for /var/lib/docker by that name.
        (self.tmp / "docker-free-kb").write_text(str(2 * GB))
        out = self.ask(FAKE_DOCKER_ROOT="/var/lib/docker")
        self.assertEqual(out.returncode, 3, out.stdout + out.stderr)
        self.assertIn("2 GB free on /var/lib/docker", out.stdout)

    def test_the_threshold_is_the_callers_and_zero_turns_it_off(self) -> None:
        self.free(3)
        self.assertEqual(self.ask("disk_low 2").returncode, 0)
        self.assertEqual(self.ask("disk_low 4").returncode, 3)
        self.assertEqual(self.ask("disk_low 0").returncode, 0)
        self.assertEqual(self.ask("disk_low nonsense").returncode, 0)

    def test_what_cannot_be_read_stops_no_run(self) -> None:
        self.free(1)
        (self.bin / "df").write_text("#!/bin/sh\nexit 1\n")
        out = self.ask()
        self.assertEqual((out.returncode, out.stdout), (0, ""), out.stderr)
        # No Docker to ask: the lane's own disk is still read.
        stubs(self.bin)
        (self.tmp / "no-docker").touch()
        self.assertEqual(self.ask().returncode, 3)


class RunStopsTests(unittest.TestCase):
    """The real ci.sh against the fake runner: a full disk there stops the run
    before a lane's tree is touched, red, and says why."""

    setUp = test_lanes.LaneTests.setUp
    tearDown = test_lanes.LaneTests.tearDown
    lane = test_lanes.LaneTests.lane
    runner = test_lanes.LaneTests.runner
    env = test_lanes.LaneTests.env

    def run_ci(self, free_gb: float, **extra: str) -> subprocess.CompletedProcess:
        self.runner(3)
        (self.bin / "ssh").write_text(FAKE_SSH)
        stubs(self.bin)
        (self.tmp / "free-kb").write_text(str(int(free_gb * GB)))
        return subprocess.run(["bash", "scripts/ci.sh", "--base", "HEAD"], cwd=self.repo,
                              env=self.env(**extra), capture_output=True, text=True, timeout=120)

    def test_a_full_runner_runs_nothing_and_says_so(self) -> None:
        out = self.run_ci(3.2)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("the disk is nearly full", out.stdout)
        self.assertIn("3 GB free on /", out.stdout)
        self.assertIn("CI-RED", out.stdout)
        self.assertFalse((self.tmp / "lane-claimed").exists(), "the lane was touched")
        self.assertFalse((self.tmp / "exec-ran").exists(), "the steps ran")
        record = json.loads((self.state / "last.json").read_text())
        self.assertIn({"name": "runner", "status": "fail"},
                      [{"name": s["name"], "status": s["status"]} for s in record["steps"]])

    def test_room_runs_as_before(self) -> None:
        out = self.run_ci(40)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("nearly full", out.stdout)
        self.assertIn("CI-GREEN", out.stdout)
        self.assertTrue((self.tmp / "exec-ran").exists())

    def test_the_threshold_can_be_moved_or_turned_off(self) -> None:
        # Red first: a green run of this tree would be the next one's result.
        out = self.run_ci(30, CI_MIN_FREE_GB="50")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("a run needs 50 GB", out.stdout)
        out = self.run_ci(3.2, CI_MIN_FREE_GB="0")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue((self.tmp / "exec-ran").exists())


class PruneScriptTests(unittest.TestCase):
    SCRIPT = REPO / "scripts/ci-runner-prune.sh"

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="hf-prune-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        stubs(self.bin)

    def prune(self, *args: str, **extra: str) -> tuple[subprocess.CompletedProcess, list[str]]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("CI_")}
        env.update(PATH=f"{self.bin}:{env['PATH']}", FAKE_DIR=str(self.tmp))
        env.update(extra)
        out = subprocess.run(["bash", str(self.SCRIPT), *args], env=env, capture_output=True, text=True, timeout=30)
        calls = self.tmp / "docker.calls"
        return out, calls.read_text().splitlines() if calls.exists() else []

    def test_it_removes_old_build_cache_and_unnamed_unused_volumes_only(self) -> None:
        out, calls = self.prune()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("builder prune -f --filter until=72h", calls)
        self.assertIn("volume prune -f", calls)
        # Never the named caches (-a / --all), never images, containers or everything.
        for call in calls:
            self.assertNotRegex(call, r"(^| )(-a|--all|-af)( |$)")
            self.assertNotRegex(call, r"^(system|image|container|network) prune")
        self.assertIn("GB free on Docker's disk", out.stdout)
        self.assertIn("GB free now", out.stdout)

    def test_an_old_docker_keeps_its_volumes(self) -> None:
        # Before 23, `volume prune` removed named volumes too: the runs' caches.
        out, calls = self.prune(FAKE_DOCKER_VERSION="20.10.24")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertFalse([c for c in calls if c.startswith("volume prune")])
        self.assertIn("volumes kept", out.stdout)

    def test_a_dry_run_removes_nothing(self) -> None:
        out, calls = self.prune("--dry-run")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertFalse([c for c in calls if "prune" in c])
        self.assertIn("dry run", out.stdout)

    def test_how_long_cache_is_kept_can_be_set(self) -> None:
        _out, calls = self.prune(CI_PRUNE_KEEP_HOURS="24")
        self.assertIn("builder prune -f --filter until=24h", calls)
        out, calls = self.prune(CI_PRUNE_KEEP_HOURS="soon")
        self.assertEqual(out.returncode, 2)

    def test_the_docs_say_how_it_is_scheduled(self) -> None:
        docs = (REPO / "docs/CI.md").read_text()
        self.assertIn("scripts/ci-runner-prune.sh", docs)
        self.assertIn("ci-runner-prune.timer", docs)     # a systemd user timer; the runner has no cron
        self.assertIn("enable-linger", docs)
        self.assertIn("CI_MIN_FREE_GB", docs)


if __name__ == "__main__":
    unittest.main()
