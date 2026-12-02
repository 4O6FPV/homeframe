"""How many browsers the crawl may run at once, decided while it runs.

The crawl is mostly waiting (the settles after each press, the 9 s a board is
given to build its heavy pages): one browser keeps well under a core busy.
Its timing checks (PRESS, LONG, GHOST) are what a crowded host breaks. So the
gate does not take a fixed job count from the number of busy CI lanes (three
crawls at one board each left an 8-core runner at load 1.3 for 55 minutes,
2026-12-02); it starts another browser only when the host has room for one:

  cpu   the cores the rest of the host is using now (/proc/stat, minus this
        container's own cgroup), plus what this crawl's browsers use (their
        measured average, never below JOB_CPU each) and one more, stay
        within CPU_TARGET of the cores
  mem   MemAvailable stays above JOB_MEM_MB + MEM_RESERVE_MB
  host  a runner-wide pool of browser slots (flock'd files in UIQA_SLOTS_DIR,
        shared by every lane's crawl): never more than its size at once
  cap   never more than max_jobs (UIQA_MAX_JOBS) in this crawl

A crawl always keeps one job going, so a busy host slows it and never stalls
it. Admission is one job per ADMIT_EVERY seconds: a browser takes its memory
and CPU in its first seconds, and the next decision should see them.

Every knob is an environment variable (UIQA_JOB_CPU, UIQA_JOB_MEM_MB,
UIQA_CPU_TARGET, UIQA_MEM_RESERVE_MB), so a host can be tuned without a change.
"""
from __future__ import annotations

import fcntl
import os
import time

# Measured on the runner (8 vCPU, 2026-12-02): twelve crawl browsers kept 3.5
# cores busy, about 0.3 each, with bursts to a core while a page loads; the
# floor is set above that.
JOB_CPU = float(os.environ.get("UIQA_JOB_CPU") or 0.5)
JOB_MEM_MB = int(os.environ.get("UIQA_JOB_MEM_MB") or 450)
MEM_RESERVE_MB = int(os.environ.get("UIQA_MEM_RESERVE_MB") or 1200)
CPU_TARGET = float(os.environ.get("UIQA_CPU_TARGET") or 0.7)
ADMIT_EVERY = 4.0


def ncpu() -> int:
    return os.cpu_count() or 1


def _host_ticks() -> tuple[int, int]:
    """(busy, total) jiffies of the whole host (/proc/stat is not namespaced)."""
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:]]
    idle = v[3] + (v[4] if len(v) > 4 else 0)
    total = sum(v[:8])
    return total - idle, total


def _own_usec() -> int | None:
    """CPU this container has used (cgroup v2, as docker runs it), in µs."""
    try:
        with open("/sys/fs/cgroup/cpu.stat") as f:
            for line in f:
                if line.startswith("usage_usec "):
                    return int(line.split()[1])
    except OSError:
        pass
    return None


def mem_available_mb() -> int | None:
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        pass
    return None


class Probe:
    """CPU in use since the last look: the host's, and this container's own."""

    def __init__(self):
        self.t = time.monotonic()
        self.busy, self.total = _host_ticks()
        self.own = _own_usec()

    def sample(self) -> tuple[float, float | None]:
        """(host busy cores, own busy cores) since the last sample."""
        t = time.monotonic()
        busy, total = _host_ticks()
        own = _own_usec()
        dt_total = max(total - self.total, 1)
        host = (busy - self.busy) / dt_total * ncpu()
        mine = None
        if own is not None and self.own is not None and t > self.t:
            mine = (own - self.own) / 1e6 / (t - self.t)
        self.t, self.busy, self.total, self.own = t, busy, total, own
        return host, mine


_HELD_FDS: set[int] = set()


def close_inherited() -> None:
    """In a forked job: let go of the parent's slot descriptors. A flock is held
    while any copy of its descriptor is open, so a job that kept them would hold
    every slot taken before it started until it ended (seen: "7 running, the
    host's 8 slots are taken")."""
    for fd in list(_HELD_FDS):
        try:
            os.close(fd)
        except OSError:
            pass
    _HELD_FDS.clear()


class Slots:
    """A runner-wide pool of browser slots: files slot-0..N-1 in a shared
    directory, each held with flock while a job runs (the kernel lets go of a
    lock when its holder dies, so a lost run never keeps a slot)."""

    def __init__(self, path: str | None, size: int):
        self.path, self.size, self.held = path, size, {}
        if path:
            os.makedirs(path, exist_ok=True)

    def take(self, key) -> bool:
        if not self.path:
            return True
        for i in range(self.size):
            p = os.path.join(self.path, f"slot-{i}")
            try:
                fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o666)
            except OSError:
                continue
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                continue
            self.held[key] = fd
            _HELD_FDS.add(fd)
            return True
        return False

    def give(self, key) -> None:
        fd = self.held.pop(key, None)
        if fd is not None:
            _HELD_FDS.discard(fd)
            os.close(fd)  # closing the only descriptor drops the lock


class Admission:
    """Whether one more job may start now (see the module docstring). The
    scheduler calls tick() every second or two; the CPU figures are smoothed
    over those ticks, so one busy second neither opens nor shuts the door."""

    def __init__(self, max_jobs: int, slots: Slots | None = None, adaptive: bool = True, log=print):
        self.max_jobs = max(1, max_jobs)
        # Not adaptive: max_jobs at once (and the slots), whatever the host does.
        self.adaptive = adaptive
        self.slots = slots or Slots(None, 0)
        self.log = log
        self.probe = Probe()
        self.last_admit = 0.0
        self.per_job = JOB_CPU
        self.others = None
        self.peak = 0
        self.why = ""

    def tick(self, running: int) -> None:
        host, mine = self.probe.sample()
        others = max(0.0, host - (mine or 0.0))
        self.others = others if self.others is None else 0.5 * self.others + 0.5 * others
        if mine is not None and running:
            # This crawl's browsers, learned as they run (never below the floor).
            self.per_job = max(JOB_CPU, 0.8 * self.per_job + 0.2 * mine / running)

    def may_start(self, running: int, key) -> bool:
        """Take a slot and say yes, or say no (self.why says why)."""
        if running >= self.max_jobs:
            self.why = f"at the cap ({self.max_jobs})"
            return False
        if running == 0:
            # Never stall: one job always runs. It takes a slot when one is free.
            self.slots.take(key)
            return self._admit(running)
        if not self.adaptive:
            if not self.slots.take(key):
                self.why = f"the host's {self.slots.size} browser slots are taken"
                return False
            return self._admit(running)
        if time.monotonic() - self.last_admit < ADMIT_EVERY or self.others is None:
            self.why = ""  # letting the last one start: not worth a line
            return False
        want = self.others + (running + 1) * self.per_job
        room = CPU_TARGET * ncpu()
        if want > room:
            self.why = f"cpu: others {self.others:.1f} + {running + 1} x {self.per_job:.2f} > {room:.1f} cores"
            return False
        mem = mem_available_mb()
        if mem is not None and mem < JOB_MEM_MB + MEM_RESERVE_MB:
            self.why = f"memory: {mem} MB available"
            return False
        if not self.slots.take(key):
            self.why = f"the host's {self.slots.size} browser slots are taken"
            return False
        return self._admit(running)

    def _admit(self, running: int) -> bool:
        self.last_admit = time.monotonic()
        self.peak = max(self.peak, running + 1)
        self.why = ""
        return True

    def done(self, key) -> None:
        self.slots.give(key)
