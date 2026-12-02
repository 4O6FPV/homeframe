"""The crawl's job scheduling (tools/uiqa/crawl/capacity.py, gate.run_pool):
`python3 -m unittest tools.uiqa.tests.test_capacity`."""
import copy
import os
import pickle
import tempfile
import time
import unittest
from unittest import mock

from tools.uiqa.crawl import capacity, gate


def _square(x):
    return [{"name": f"n{x}", "fails": [], "surfaces": 0, "presses": 0, "sequences": 0, "seconds": 0,
             "load": [0, 0, 0], "x": x * x}]


def _hold():
    capacity.close_inherited()   # as gate._job does
    time.sleep(5)


def _boom(_x):
    raise RuntimeError("the browser went away")


class Slots(unittest.TestCase):
    def test_a_full_pool_refuses_and_a_given_slot_is_free_again(self):
        with tempfile.TemporaryDirectory() as d:
            lane1, lane2 = capacity.Slots(d, 2), capacity.Slots(d, 2)
            self.assertTrue(lane1.take("a"))
            self.assertTrue(lane2.take("b"))
            self.assertFalse(lane2.take("c"))
            lane1.give("a")
            self.assertTrue(lane2.take("c"))

    def test_a_job_forked_later_does_not_keep_a_given_slot(self):
        import multiprocessing
        with tempfile.TemporaryDirectory() as d:
            mine = capacity.Slots(d, 1)
            self.assertTrue(mine.take("a"))
            child = multiprocessing.get_context("fork").Process(target=_hold)
            child.start()
            try:
                time.sleep(0.3)
                mine.give("a")
                self.assertTrue(capacity.Slots(d, 1).take("b"))
            finally:
                child.terminate()
                child.join()

    def test_no_directory_is_no_limit(self):
        s = capacity.Slots(None, 0)
        self.assertTrue(all(s.take(i) for i in range(50)))


class Admission(unittest.TestCase):
    def adm(self, others, mem=8000, **kw):
        a = capacity.Admission(kw.pop("max_jobs", 8), **kw)
        a.others = others
        a.last_admit = 0.0
        p = mock.patch.object(capacity, "mem_available_mb", return_value=mem)
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(capacity, "ncpu", return_value=8)
        q.start()
        self.addCleanup(q.stop)
        return a

    def test_one_job_always_runs_however_busy_the_host(self):
        self.assertTrue(self.adm(others=40.0, mem=10).may_start(0, "k"))

    def test_another_starts_only_while_the_cores_have_room(self):
        self.assertTrue(self.adm(others=1.0).may_start(3, "k"))       # 1 + 4 x 0.5 = 3 <= 5.6
        a = self.adm(others=4.0)
        self.assertFalse(a.may_start(3, "k"))                          # 4 + 2 = 6 > 5.6
        self.assertIn("cpu", a.why)

    def test_and_only_while_memory_has_room(self):
        a = self.adm(others=0.0, mem=capacity.JOB_MEM_MB + capacity.MEM_RESERVE_MB - 1)
        self.assertFalse(a.may_start(1, "k"))
        self.assertIn("memory", a.why)

    def test_never_past_the_cap(self):
        a = self.adm(others=0.0, max_jobs=2)
        self.assertFalse(a.may_start(2, "k"))

    def test_one_at_a_time_so_the_next_look_sees_the_last(self):
        a = self.adm(others=0.0)
        self.assertTrue(a.may_start(1, "a"))
        self.assertFalse(a.may_start(2, "b"))
        a.last_admit = time.monotonic() - capacity.ADMIT_EVERY - 1
        self.assertTrue(a.may_start(2, "b"))

    def test_a_fixed_count_ignores_the_load(self):
        a = self.adm(others=40.0, max_jobs=4, adaptive=False)
        self.assertTrue(a.may_start(3, "k"))
        self.assertFalse(a.may_start(4, "k"))

    def test_the_slots_bound_every_crawl_on_the_host(self):
        with tempfile.TemporaryDirectory() as d:
            other = capacity.Slots(d, 2)
            other.take("x")
            other.take("y")
            a = self.adm(others=0.0, slots=capacity.Slots(d, 2))
            self.assertFalse(a.may_start(1, "k"))
            self.assertIn("slots", a.why)

    def test_the_probe_reads_this_host(self):
        p = capacity.Probe()
        time.sleep(0.05)
        host, _mine = p.sample()
        self.assertGreaterEqual(host, 0.0)
        self.assertLessEqual(host, (os.cpu_count() or 1) + 0.5)


class Pool(unittest.TestCase):
    def test_results_come_back_in_the_work_s_order_and_a_crash_is_red(self):
        work = [("a", _square, (2,)), ("b", _boom, (0,)), ("c", _square, (3,))]
        adm = capacity.Admission(3, adaptive=False)
        got = gate.run_pool(work, [2, 1, 0], adm, poll=0.05, log=lambda _s: None)
        self.assertEqual(got[0][0]["x"], 4)
        self.assertEqual(got[2][0]["x"], 9)
        self.assertEqual(got[1][0]["name"], "b")
        self.assertTrue(got[1][0]["fails"][0].startswith("CRASH b: RuntimeError: the browser went away"))
        self.assertEqual(set(got.seconds), {"a", "b", "c"})

    def test_timings_are_kept_for_the_next_run(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.json")
            adm = capacity.Admission(2, adaptive=False)
            got = gate.run_pool([("a", _square, (1,))], [0], adm, poll=0.05, log=lambda _s: None)
            gate.save_timings(path, {"old": 5.0}, got)
            self.assertEqual(set(gate.load_timings(path)), {"a", "old"})
        self.assertEqual(gate.load_timings(os.path.join(d, "gone.json")), {})


class Variants(unittest.TestCase):
    def test_a_job_s_copy_of_the_base_state_keeps_the_board_s_sequences(self):
        cfg = pickle.loads(pickle.dumps(gate.SETS["fast"]))   # what a pool hands a job
        base = copy.deepcopy(gate.BASE)
        self.assertEqual(gate.variant_name("kitchen", base), "kitchen")
        self.assertEqual(gate.variant_sequences("kitchen", cfg, base), list(gate.SETS["fast"]["sequences"]["kitchen"]))
        self.assertTrue(gate.variant_sequences("phone", cfg, base))
        cold = next(v for v in cfg["variants"]["kitchen"] if v["name"] == "cold")
        self.assertEqual(gate.variant_name("kitchen", cold), "kitchen@cold")
        self.assertTrue(gate.variant_sequences("kitchen", cfg, cold))
        large = next(v for v in cfg["variants"]["kitchen"] if v["name"] == "larger-text")
        self.assertEqual(gate.variant_sequences("kitchen", cfg, large), [])


if __name__ == "__main__":
    unittest.main()
