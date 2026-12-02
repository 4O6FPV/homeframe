"""The crawl gate's verdicts (tools/uiqa/crawl): what the crawl may press, and
what fails a board. `python3 -m unittest tools.uiqa.tests.test_crawl_gate`."""
import unittest

from tools.uiqa.crawl.engine import kind
from tools.uiqa.crawl import gate, sequences
from tools.uiqa.crawl.gate import judge, retime, triage


def ctl(cls, label="", **kw):
    return {"cls": cls, "label": label, "tag": "BUTTON", "path": kw.pop("path", ""), "entry": kw.pop("entry", None),
            "camera": kw.pop("camera", None), **kw}


class WhatItPresses(unittest.TestCase):
    def test_opens_but_never_acts(self):
        self.assertEqual(kind(ctl("hd-win__more")), "nav")
        self.assertEqual(kind(ctl("hd-win__tile hd-win__tile--light")), "nav")
        self.assertIsNone(kind(ctl("hd-win__tile hd-win__tile--scene")))
        self.assertIsNone(kind(ctl("hd-win__switch", "Kitchen")))
        self.assertIsNone(kind(ctl("hd-win__chip", "Relax", path="hd-win__chip<hd-win__chips")))
        self.assertEqual(kind(ctl("hd-win__chip", "Rooms", entry="rooms")), "nav")
        self.assertEqual(kind(ctl("hd-win__chip", "Patio", camera="patio")), "swap")
        self.assertIsNone(kind(ctl("hd-win__row-open", "Front door lock")))
        self.assertEqual(kind(ctl("hd-win__pill", "Front door unlocked")), "nav")
        self.assertEqual(kind(ctl("hd-search__field", "Search music")), "kbd")
        # The media stage: its pages open; the TV's keys, transport and the rooms' levels never.
        self.assertEqual(kind(ctl("hd-win__chip", "Watch something")), "nav")
        # An in-place expander is a swap, not a page.
        self.assertEqual(kind(ctl("hd-roomchip hd-roomchip--more", "More rooms (4)")), "swap")
        self.assertEqual(kind(ctl("hd-win__chip", "Find music")), "nav")
        self.assertIsNone(kind(ctl("hd-win__chip is-round", "Play or pause")))
        self.assertIsNone(kind(ctl("hd-win__dpad-key is-up", "Up")))
        self.assertIsNone(kind(ctl("hd-slider hd-slider--horizontal hd-win__room-volume", "Volume")))


def board(surfaces=None, edges=None):
    a = {"vw": 1920, "offscreen": [], "tinyText": []}
    return {"surfaces": surfaces or {"board": {"audit": a}}, "edges": edges or []}


class WhatFails(unittest.TestCase):
    def test_a_clean_board_passes(self):
        e = {"from": "board", "control": "More", "cls": "hd-win__more", "kind": "nav", "feedback_ms": 30,
             "changed": True, "long_ms": 0, "back_lands": True, "back_feedback_ms": 40}
        self.assertEqual(judge("x", board(edges=[e])), [])

    def test_each_check(self):
        a = {"vw": 1920, "overlap": [["A", "B", 4, 4]], "small": [["c", "x", 30, 30]], "raw": [["c", "light.x"]],
             "tinyText": [["c", "t", 9]], "offscreen": [["CTL x", "y", 1900, 1990, 100]]}
        fails = judge("x", board(surfaces={"board": {"audit": a}}, edges=[
            {"from": "board", "control": "A", "cls": "c", "kind": "nav", "feedback_ms": None, "changed": False,
             "long_ms": 300, "back_lands": False, "back_landed_on": "House", "flags": ["blank"]}]))
        kinds = sorted({f.split(" ")[0] for f in fails})
        self.assertEqual(kinds, ["BACK", "FIT", "FRAME", "LONG", "OPEN", "PRESS", "TCH", "TXT"])

    def test_a_right_to_left_name_not_isolated_fails(self):
        a = {"vw": 1920, "offscreen": [], "tinyText": [], "bidi": [["hd-win__name", "שירה (אורחת) is home"]]}
        fails = judge("x", board(surfaces={"board": {"audit": a}}))
        self.assertEqual(len(fails), 1)
        self.assertTrue(fails[0].startswith("BIDI board: not isolated"))
        self.assertIn("שירה", fails[0])
        self.assertEqual(judge("x", board(surfaces={"board": {"audit": {**a, "bidi": []}}})), [])

    def test_a_closed_layer_left_on_the_glass_fails(self):
        base = {"from": "House", "control": "Close", "cls": "hd-win__close", "kind": "nav", "feedback_ms": 30,
                "changed": True, "long_ms": 0, "back": "hd-win__close", "back_lands": True, "back_to_board": True,
                "back_leave_ms": 180, "back_left_on": [], "back_open_layers": 0, "back_repainted": True}
        self.assertEqual(judge("x", board(edges=[base])), [])
        for bad in ({"back_leave_ms": 900}, {"back_left_on": ["closing:House"]}, {"back_open_layers": 1},
                    {"back_repainted": False}):
            fails = judge("x", board(edges=[{**base, **bad}]))
            self.assertEqual([f.split(" ")[0] for f in fails], ["GHOST"], bad)

    def test_a_long_task_on_a_busy_host_warns_and_a_huge_one_still_fails(self):
        base = {"from": "House", "control": "Music mode", "cls": "hd-win__chip", "kind": "nav", "feedback_ms": 30,
                "changed": True, "back_lands": True}
        quiet = judge("x", board(edges=[{**base, "long_ms": 340, "load_per_core": 0.8}]))
        self.assertEqual([f.split(" ")[0] for f in quiet], ["LONG"])
        busy = judge("x", board(edges=[{**base, "long_ms": 340, "load_per_core": 8.6}]))
        self.assertEqual([f.split(" ")[0] for f in busy], ["WARN-LONG"])
        red, shown, _ = triage(busy, strict_set=True)
        self.assertEqual(red, [])
        self.assertEqual(len(shown), 1)
        huge = judge("x", board(edges=[{**base, "long_ms": 900, "load_per_core": 8.6}]))
        self.assertEqual([f.split(" ")[0] for f in huge], ["LONG"])

    def test_a_layer_out_of_step_with_its_model_fails(self):
        e = {"from": "House", "control": "Recipes", "cls": "hd-win__chip", "kind": "nav", "feedback_ms": 30,
             "changed": True, "long_ms": 0, "back_lands": True, "layer_bad": ["House (page) shown: inert"],
             "back_layer_bad": ["Recipes (page) parked: left on is-closing"]}
        fails = judge("x", board(edges=[e]))
        self.assertEqual([f.split(" ")[0] for f in fails], ["LAYER", "LAYER"])

    def test_a_slow_moment_is_pressed_again_and_judged_on_the_median(self):
        # A quiet host: the long task is judged (a busy one warns; see below).
        from unittest import mock
        patcher = mock.patch.object(gate, "host_load_per_core", lambda: 0.5)
        patcher.start()
        self.addCleanup(patcher.stop)
        class Fake:
            def __init__(self, longs):
                self.longs = longs
            def retime(self, edge, times):
                return [{"long_ms": v, "feedback_ms": 40} for v in self.longs[:times]]
        once = {"from": "House", "control": "Music mode", "cls": "hd-win__chip", "kind": "nav", "feedback_ms": 30,
                "changed": True, "long_ms": 395, "path": []}
        noisy = board(edges=[dict(once)])
        retime(Fake([0, 0, 94, 0]), noisy, log=lambda s: None)
        self.assertEqual(judge("x", noisy), [])
        self.assertEqual(noisy["edges"][0]["samples"]["long_ms"], [395, 0, 0, 94, 0])
        slow = board(edges=[dict(once)])
        retime(Fake([380, 410, 390, 400]), slow, log=lambda s: None)
        self.assertEqual([f.split(" ")[0] for f in judge("x", slow)], ["LONG"])

    def test_a_lost_retime_on_a_busy_host_warns_and_on_a_quiet_one_fails(self):
        from unittest import mock

        class Lost:
            def retime(self, edge, times):
                return []
        once = {"from": "Watch something#1", "control": "Find music", "cls": "hd-win__chip", "kind": "nav",
                "feedback_ms": 13, "changed": True, "long_ms": 214, "path": []}
        for load, want in ((3.6, "WARN-LONG"), (0.5, "LONG")):
            with mock.patch.object(gate, "host_load_per_core", lambda load=load: load):
                b = board(edges=[dict(once)])
                retime(Lost(), b, log=lambda s: None)
                self.assertEqual([f.split(" ")[0] for f in judge("x", b)], [want])

    def test_a_slow_way_back_is_gone_through_again_and_judged_on_the_median(self):
        # "Window AC Off (back): still drawn 415.7 ms" at load 14.5 on the
        # 8-core runner (2026-12-01): one late frame on a busy host, not a ghost.
        from unittest import mock
        load = {"now": 0.5}
        patcher = mock.patch.object(gate, "host_load_per_core", lambda: load["now"])
        patcher.start()
        self.addCleanup(patcher.stop)
        class Fake:
            def __init__(self, leaves):
                self.leaves = leaves
            def retime(self, edge, times):
                raise AssertionError("not a slow press")
            def retime_back(self, edge, times):
                return self.leaves[:times]
        once = {"from": "board", "control": "Window AC Off", "cls": "hd-win__tile", "kind": "nav", "feedback_ms": 30,
                "changed": True, "long_ms": 0, "path": [], "back": "hd-win__close", "back_lands": True,
                "back_leave_ms": 415.7, "back_left_on": [], "back_open_layers": 0, "back_repainted": True}
        noisy = board(edges=[dict(once)])
        retime(Fake([170, 180, 165, 175]), noisy, log=lambda s: None)
        self.assertEqual(judge("x", noisy), [])
        self.assertEqual(noisy["edges"][0]["back_samples"], [415.7, 170, 180, 165, 175])
        # Slow every time on a quiet host: a ghost.
        slow = board(edges=[dict(once)])
        retime(Fake([420, 430, 410, 440]), slow, log=lambda s: None)
        self.assertEqual([f.split(" ")[0] for f in judge("x", slow)], ["GHOST"])
        # Slow every time on a busy host: a warning, up to LEAVE_HARD_MS.
        load["now"] = 2.6
        busy = board(edges=[dict(once)])
        retime(Fake([420, 430, 410, 440]), busy, log=lambda s: None)
        self.assertEqual([f.split(" ")[0] for f in judge("x", busy)], ["WARN-GHOST"])
        huge = board(edges=[dict(once)])
        retime(Fake([900, 950, 1000, 990]), huge, log=lambda s: None)
        self.assertEqual([f.split(" ")[0] for f in judge("x", huge)], ["GHOST"])
        # A layer left on for good is never a timing.
        left = board(edges=[{**once, "back_leave_ms": 120, "back_left_on": ["closing:Window AC"]}])
        retime(Fake([]), left, log=lambda s: None)
        self.assertEqual([f.split(" ")[0] for f in judge("x", left)], ["GHOST"])

    def test_a_slow_back_press_is_pressed_again_and_judged_on_the_median(self):
        # "PRESS House#1 > Recipes (back): 168.9 ms" at load 16 on 8 cores (2026-12-02).
        class Fake:
            def __init__(self, feeds):
                self.feeds = feeds
            def retime(self, edge, times):
                raise AssertionError("not a slow press")
            def retime_back(self, edge, times):
                self.back_feedbacks = self.feeds[:times]
                return [200] * times
        once = {"from": "House#1", "control": "Recipes", "cls": "hd-win__chip", "kind": "nav", "feedback_ms": 20,
                "changed": True, "long_ms": 0, "path": [], "back": "hd-win__back", "back_lands": True,
                "back_feedback_ms": 168.9, "back_leave_ms": 205.4, "back_left_on": [], "back_open_layers": 1,
                "back_repainted": True}
        noisy = board(edges=[dict(once)])
        retime(Fake([20, 15, 30, 18]), noisy, log=lambda s: None)
        self.assertEqual(judge("x", noisy), [])
        self.assertEqual(noisy["edges"][0]["back_feedback_samples"], [168.9, 20, 15, 30, 18])
        self.assertEqual(noisy["edges"][0]["back_leave_ms"], 205.4)   # in budget: not re-judged
        slow = board(edges=[dict(once)])
        retime(Fake([150, 160, 170, None]), slow, log=lambda s: None)
        self.assertEqual([f.split(" ")[0] for f in judge("x", slow)], ["PRESS"])

    def test_below_the_fold_is_scrolling_not_a_fault(self):
        a = {"vw": 390, "offscreen": [["CTL x", "y", 20, 100, 1400]], "tinyText": []}
        self.assertEqual(judge("phone", board(surfaces={"board": {"audit": a}})), [])


class Invariants(unittest.TestCase):
    def test_an_edge_broken_invariant_fails(self):
        e = {"from": "House#1", "control": "Recipes", "cls": "hd-win__chip", "kind": "nav", "feedback_ms": 30,
             "changed": True, "long_ms": 0, "inv": [["HALF-DRAWN", "hd-win__overlay opacity 0.400"]],
             "back_inv": [["TWO-TOPS", "a | b"]]}
        fails = judge("x", board(edges=[e]))
        self.assertEqual(fails, ["INV House#1 > Recipes: HALF-DRAWN hd-win__overlay opacity 0.400",
                                 "INV House#1 > Recipes (back): TWO-TOPS a | b"])

    def test_sequences_end_where_they_say(self):
        ok = {"name": "more-double", "where": "House", "expect": "House", "inv": []}
        wrong = {"name": "house-reentry", "where": "board", "expect": "House", "inv": [["NAV-STACKED", "x"]]}
        skipped = {"name": "close-reopen:meals", "skipped": "prelude: x not on the glass"}
        self.assertEqual(sequences.judge([ok, wrong, skipped]), [
            "SEQ house-reentry: ended on board, not House", "INV seq house-reentry: NAV-STACKED x",
            "SEQ close-reopen:meals: skipped (prelude: x not on the glass)"])

    def test_a_probe_s_sentences_fail_the_sequence(self):
        r = {"name": "mm-press-scroll", "where": "House", "expect": "House", "inv": [],
             "probe": ["1 screen(s) left in the document: hd-detail hd-detail--musicmode is-parked"]}
        self.assertEqual(sequences.judge([r]), [
            "SEQ mm-press-scroll: 1 screen(s) left in the document: hd-detail hd-detail--musicmode is-parked"])

    def test_music_mode_press_intent_is_in_the_fast_set(self):
        # Built ahead on a press, shown by the click, let go by a drag, a cancel or a
        # scroll (frontend pages/music-mode/intent.js): each way, on the wall and the phone.
        fast = gate.SETS["fast"]
        for name in ("mm-press-open", "mm-press-scroll", "mm-press-cancel", "mm-drag-early", "mm-scroll-then-tap", "mm-quick-tap"):
            self.assertIn(name, fast["sequences"]["kitchen"])
        for name in ("mm-press-open", "mm-press-scroll", "mm-scroll-then-tap"):
            self.assertIn(name, fast["sequences"]["phone"])
        pre, steps, expect = sequences.SEQUENCES["mm-press-scroll"]
        self.assertEqual(steps[0][0], "press")
        self.assertIn("probe", expect)

    def test_every_fast_sequence_exists(self):
        self.assertTrue(set(sequences.FAST) <= set(sequences.SEQUENCES))
        self.assertTrue(set(sequences.PHONE_FAST) <= set(sequences.SEQUENCES))

    def test_each_glitch_has_its_sequence_in_the_fast_set(self):
        # One per item of the 2026-11-28 glitch round, so none can come back unseen.
        fast = gate.SETS["fast"]
        self.assertIn("night-midslide", fast["sequences"]["kitchen"])        # THEME-MIDMOVE
        self.assertIn("greet-photo", fast["sequences"]["kitchen"])           # IMG-POP
        self.assertIn("photo-card", fast["sequences"]["kitchen"])            # IMG-POP
        self.assertIn("scroll-fast-back", fast["sequences"]["phone"])        # SCROLL-JUMP
        self.assertIn(gate.COLD, fast["variants"]["kitchen"])                # PLACEHOLDER-DRAWN
        self.assertTrue(all(k in sequences.SEQUENCES for k in gate.COLD["sequences"]))
        self.assertIn("doors-grow", gate.COLD["sequences"])                  # SHEET-GREW
        # The frame watch rides in the watch every settle reads.
        from tools.uiqa.crawl.engine import WATCH
        for code in ("SHEET-GREW", "PLACEHOLDER-DRAWN", "IMG-POP", "THEME-MIDMOVE", "SCROLL-JUMP"):
            self.assertIn(code, WATCH)
        self.assertNotIn("__GLITCHES__", WATCH)

    def test_right_to_left_is_crawled_and_judged(self):
        # Arabic, laid out right to left: the wall, the tablet and the phone in the
        # fast set, every board in the full one, and each theme mirrored.
        fast = gate.SETS["fast"]["variants"]
        for board in ("kitchen", "phone", "livingtab"):
            self.assertIn(gate.RTL, fast[board])
        self.assertIn(gate.RTL, gate.SETS["full"]["variants"]["*"])
        self.assertIn("rtl", gate.A11Y_VARIANTS)
        self.assertTrue(gate.THEME_CONTRAST["fast"]["rtl"])
        self.assertIn("locale=ar", gate.RTL["query"])
        audit = {"vw": 1920, "dir": "ltr"}
        result = {"surfaces": {"board": {"audit": audit}}, "edges": [], "expect_dir": "rtl"}
        self.assertEqual(gate.judge("kitchen", result), ["DIR board: laid out ltr, not rtl"])
        audit["dir"] = "rtl"
        self.assertEqual(gate.judge("kitchen", result), [])

    def test_the_media_stage_is_crawled(self):
        # The living room tablet's evening face: crawled in the fast set, on every board in the full.
        self.assertIn(gate.STAGE, gate.SETS["fast"]["variants"]["livingtab"])
        self.assertIn("livingtab", gate.SETS["fast"]["boards"])
        self.assertIn(gate.STAGE, gate.SETS["full"]["variants"]["*"])
        from tools.uiqa.crawl import engine
        self.assertIn("stage", engine.ROOTS)
        self.assertIn("SLIDER-LENS", engine.INVARIANTS)
        # The tablet's own keyboard: Back puts it away first.
        self.assertTrue(gate.STAGE["android"])
        self.assertEqual(set(gate.STAGE["sequences"]), set(sequences.NATIVE_SEQUENCES))

    def test_a_glitch_found_between_settles_fails(self):
        r = {"name": "greet-photo", "where": "board", "expect": "board",
             "inv": [["IMG-POP", "hd-win__greet > hd-win__greet-photo drawn before it loaded"]]}
        self.assertEqual(sequences.judge([r]), ["INV seq greet-photo: IMG-POP hd-win__greet > hd-win__greet-photo drawn before it loaded"])

    def test_a_slow_picture_arrives_late(self):
        import os, tempfile, time, urllib.request
        root = tempfile.mkdtemp()
        srv, port = gate.serve(root)
        try:
            t0 = time.time()
            body = urllib.request.urlopen(f"http://127.0.0.1:{port}/__slow/250/__still/front.svg?w=320").read()
            self.assertGreaterEqual(time.time() - t0, 0.24)
            self.assertIn(b"<svg", body)
        finally:
            srv.shutdown()


class KnownFailing(unittest.TestCase):
    def setUp(self):
        self.saved = gate.KNOWN[:]
        gate.KNOWN[:] = [{"bug": "X1", "match": r"^INV .*HALF-DRAWN", "fast": True, "why": "w"},
                         {"bug": "X2", "match": r"^SEQ more-double", "fast": False, "why": "w"}]

    def tearDown(self):
        gate.KNOWN[:] = self.saved

    def test_known_is_set_aside_and_the_rest_is_red(self):
        red, xfail, xpass = triage(["INV a > b: HALF-DRAWN x", "OPEN a > b: nothing changed"], strict_set=True)
        self.assertEqual(red, ["OPEN a > b: nothing changed"])
        self.assertEqual(xfail, ["XFAIL [X1] INV a > b: HALF-DRAWN x"])
        self.assertEqual(xpass, [])

    def test_a_strict_mark_not_seen_is_xpass_only_where_strict(self):
        self.assertEqual(len(triage([], strict_set=True)[2]), 1)
        self.assertIn("X1", triage([], strict_set=True)[2][0])
        self.assertEqual(triage([], strict_set=False)[2], [])

    def test_the_real_marks_catch_what_the_gate_prints(self):
        gate.KNOWN[:] = self.saved
        # M1, L1 (core/layer.js, steps 1) and L6 (step 3) are fixed: what they printed is red again.
        fixed = ["INV seq back-reopen-timed:recipes@60: NAV-STACKED hd-win__overlay.is-page over another page",
                 "INV board > Rooms: LAYER-TRANSIENT hd-win__overlay.is-swap still is-swap",
                 "INV House#1 > Music mode: ANIM-FILL-HELD hd-detail-in on hd-detail.hd-detail--musicmode"]
        self.assertEqual(triage(fixed, strict_set=False)[0], fixed)

    def test_the_real_marks_compile_and_name_a_bug(self):
        import re
        for k in self.saved:
            re.compile(k["match"])
            self.assertTrue(k["bug"] and k["why"])


class SlowTail(unittest.TestCase):
    """GLASS-TAIL-STUCK is a timing: a tail that ends a little later is a busy host."""

    def crawl(self, answers):
        from unittest import mock
        from tools.uiqa.crawl import engine
        c = engine.Crawl.__new__(engine.Crawl)
        c.invariants, c.log = True, (lambda s: None)
        c.settle = lambda: 0
        seq = iter(answers)
        c.ev = lambda js: None if js == engine.WATCH else next(seq)
        p = mock.patch.object(engine.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)
        return c

    def test_a_tail_that_ends_is_not_stuck(self):
        stuck = {"violations": [["GLASS-TAIL-STUCK", "x"], ["LAYER-X", "y"]]}
        c = self.crawl([stuck, stuck, {"violations": [["LAYER-X", "y"]]}])
        self.assertEqual(c.check(), [["LAYER-X", "y"]])

    def test_a_tail_that_never_ends_is(self):
        stuck = {"violations": [["GLASS-TAIL-STUCK", "x"]]}
        from tools.uiqa.crawl import engine
        c = self.crawl([stuck] * (engine.TAIL_RECHECKS + 1))
        self.assertEqual(c.check(), [["GLASS-TAIL-STUCK", "x"]])


if __name__ == "__main__":
    unittest.main()


class BackOnAPhone(unittest.TestCase):
    def test_only_the_page_in_front_goes_to_its_top(self):
        # The page under keeps its place: scrolling it too was the crawl's own
        # SCROLL-JUMP (phone, 2026-11-28), and would hide a Back that loses it.
        from tools.uiqa.crawl.engine import BACK_TO_TOP
        self.assertIn(":not(.is-under) > .hd-win__sheet", BACK_TO_TOP)
        self.assertIn(":not(.is-parked)", BACK_TO_TOP)
        self.assertIn("__hfScrollBy", BACK_TO_TOP)


class NativeKeysOnABoardWithoutRecipes(unittest.TestCase):
    """The bedside has no Recipes: its stage's keyboard sequences type in Find
    music's search instead of being skipped (a red SEQ on every full run)."""

    class Fake:
        def __init__(self, present, titles):
            self.present, self.titles, self.tapped = present, list(titles), []

        def close_all(self):
            return True

        def check(self):
            return []

        def ev(self, js):
            if js.startswith(sequences.AT[:10]):
                return [1, 1] if any(p in js for p in self.present) else None
            return None

        def tap(self, *at, **kw):
            self.tapped.append(at)

        def sig(self):
            return self.titles.pop(0) if len(self.titles) > 1 else self.titles[0]

    def test_find_music_stands_in_and_back_is_judged_against_it(self):
        from unittest import mock
        fake = self.Fake(present=["hd-win__more", "[data-entry='music']", "hd-search__field", "hd-win__back"],
                         titles=["House / Find music#1", "House / Find music#1"])
        with mock.patch.object(sequences.time, "sleep"):
            r = sequences.run_one(fake, "native-keys-back")
        self.assertIsNone(r["skipped"])
        self.assertEqual(r["expect"], "Find music")
        self.assertEqual(sequences.judge([r]), [])

    def test_a_back_that_leaves_still_fails(self):
        from unittest import mock
        fake = self.Fake(present=["hd-win__more", "[data-entry='recipes']", "hd-search__field", "hd-win__back"],
                         titles=["House / Recipes#1", "House#1"])
        with mock.patch.object(sequences.time, "sleep"):
            r = sequences.run_one(fake, "native-keys-back")
        self.assertEqual(sequences.judge([r]), ["SEQ native-keys-back: ended on House, not Recipes"])
