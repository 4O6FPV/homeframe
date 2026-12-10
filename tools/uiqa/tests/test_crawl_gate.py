"""The crawl gate's verdicts (tools/uiqa/crawl): what the crawl may press, and
what fails a board. `python3 -m unittest tools.uiqa.tests.test_crawl_gate`."""
import unittest
from unittest import mock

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
        # Dinner's ready messages the household and closes the menu: never pressed,
        # in any language (the pseudo-locale's label too).
        self.assertIsNone(kind(ctl("hd-win__chip", "[Ðíññéŕ'š ŕéáðý ~~~~]", entry="dinner")))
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
        # Passed on the retries: said, with the numbers, never silently (issue 94).
        self.assertEqual([f.split(" ")[0] for f in judge("x", noisy)], ["WARN-LONG"])
        self.assertIn("[395, 0, 0, 94, 0]", judge("x", noisy)[0])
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
        self.assertEqual([f.split(" ")[0] for f in judge("x", noisy)], ["WARN-GHOST"])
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
        self.assertEqual([f.split(" ")[0] for f in judge("x", noisy)], ["WARN-PRESS"])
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

    def test_a_kids_screen_is_crawled(self):
        # docs/PERMISSIONS.md: the kitchen as the Kid profile is served it, in the fast set.
        self.assertIn(gate.KID, gate.SETS["fast"]["variants"]["kitchen"])
        self.assertIn(gate.KID, gate.SETS["full"]["variants"]["kitchen"])
        self.assertIn("access=kid", gate.KID["query"])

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
        # A screen's own language switched while it runs (runtime/screen-language.js):
        # the kitchen, judged right to left after the switch.
        self.assertIn(gate.SCREEN_LANGUAGE, fast["kitchen"])
        self.assertIn("relocale=ar", gate.SCREEN_LANGUAGE["query"])
        self.assertEqual(gate.SCREEN_LANGUAGE["dir"], "rtl")
        audit = {"vw": 1920, "dir": "ltr"}
        result = {"surfaces": {"board": {"audit": audit}}, "edges": [], "expect_dir": "rtl"}
        self.assertEqual(gate.judge("kitchen", result), ["DIR board: laid out ltr, not rtl"])
        audit["dir"] = "rtl"
        self.assertEqual(gate.judge("kitchen", result), [])

    def test_an_arranged_board_is_crawled_and_audited(self):
        # #121: a board its household arranged (sizes, a pin, rules), on the
        # kitchen's wall in English and Arabic and on a phone-sized glass, every
        # time the board's code changes; with the accessibility audit.
        fast = gate.SETS["fast"]["variants"]
        self.assertIn(gate.ARRANGED, fast["kitchen"])
        self.assertIn(gate.ARRANGED_RTL, fast["kitchen"])
        self.assertIn(gate.ARRANGED, fast["pocket"])
        self.assertIn("arranged", gate.A11Y_VARIANTS)
        self.assertEqual(gate.ARRANGED_RTL["dir"], "rtl")
        self.assertIn("arrange=1", gate.ARRANGED["query"])

    def test_a_rooms_board_on_a_phone_is_crawled_and_judged(self):
        # #89: the tablet app on a phone (412 x 915 CSS px), one board upright in the
        # fast set; upright and on its side, Larger text and Arabic in the full one,
        # with the bedside clock and the family calendar.
        self.assertIn("pocket", gate.SETS["fast"]["boards"])
        self.assertEqual(gate.SETS["fast"]["variants"].get("pocket", gate.SETS["fast"]["variants"]["*"]), [gate.BASE, gate.ARRANGED])
        full = gate.SETS["full"]["variants"]
        for board in ("pocket", "pocket-land", "pocket-bedside", "pocket-family"):
            self.assertIn(board, gate.SETS["full"]["boards"])
            self.assertIn(gate.LARGE_TEXT, full[board])
            self.assertIn(gate.RTL, full[board])
            self.assertTrue(gate.PROFILES[board]["cut"])
        self.assertIn(gate.FAMILY_CALENDAR, full["pocket-family"])
        self.assertIn(gate.FAMILY_MONTH, full["pocket-family"])

    def test_the_family_calendar_is_crawled_mirrored_and_grown(self):
        # #129: the all-day band, a feed's lane, meals and the repeat editor,
        # in Arabic and in larger text, on the fast set's house without HA.
        fast = gate.SETS["fast"]["variants"]["standalone"]
        self.assertIn(gate.FAMILY_RTL, fast)
        self.assertIn(gate.FAMILY_LARGE, fast)
        self.assertEqual(gate.FAMILY_RTL["dir"], "rtl")
        self.assertIn("calendar=side", gate.FAMILY_LARGE["query"])
        self.assertIn("text=larger", gate.FAMILY_LARGE["query"])
        self.assertLess(gate.PROFILES["pocket"]["w"], gate.PROFILES["pocket"]["h"])
        self.assertGreater(gate.PROFILES["pocket-land"]["w"], gate.PROFILES["pocket-land"]["h"])
        # Text cut by its box ("Bedroom Spea"): a failure on a phone, a warning elsewhere.
        audit = {"vw": 412, "cut": [["", "Bedroom Speaker", 6]]}
        result = {"surfaces": {"board": {"audit": audit}}, "edges": []}
        self.assertEqual(gate.judge("pocket", result), ['FIT board: cut by its box [["", "Bedroom Speaker", 6]]'])
        warned = gate.judge("kitchen", result)
        self.assertEqual(len(warned), 1)
        self.assertTrue(warned[0].startswith("WARN-CUT kitchen board"))
        red, xfail, _ = gate.triage(warned, strict_set=False)
        self.assertEqual((red, len(xfail)), ([], 1))
        # The bottom row run off the glass with nothing that scrolls to it.
        audit = {"vw": 915, "vh": 412, "offscreen": [["hd-win__tile-label", "Fan", 30, 120, 470]]}
        result = {"surfaces": {"board": {"audit": audit}}, "edges": []}
        self.assertEqual(gate.judge("pocket-land", result),
                         ['FIT board: below the glass, out of reach [["hd-win__tile-label", "Fan", 30, 120, 470]]'])
        self.assertEqual(gate.judge("kitchen", result), [])

    def test_larger_text_is_crawled_in_the_morning_and_a_line_given_up_is_said(self):
        # 2026-12-09, 05:13 UTC: the fixture's events follow the real clock, and
        # from 05:00 the morning brief's lines no longer all fit in larger text.
        # The crawl of that board is pinned there, whatever hour it runs at.
        self.assertEqual(gate.FAMILY_LARGE["clock"], "05:15")
        script = gate.clock_script(gate.FAMILY_LARGE["clock"])
        self.assertIn("5, 15)", script)
        self.assertIn("window.Date = Shifted", script)
        self.assertNotIn("performance", script)
        # The line with no room, clipped away whole (audit.js `dropped`): a warning.
        audit = {"vw": 1280, "vh": 800, "offscreen": [], "dropped": [["", "6:15 AM · Team offsite in the city", -407, 30]]}
        result = {"surfaces": {"board": {"audit": audit}}, "edges": []}
        warned = gate.judge("standalone", result)
        self.assertEqual(len(warned), 1)
        self.assertTrue(warned[0].startswith("WARN-DROPPED standalone board"))
        red, xfail, _ = gate.triage(warned, strict_set=False)
        self.assertEqual((red, len(xfail)), ([], 1))
        # The same line where the audit still sees it on the glass's edge: red as before.
        audit = {"vw": 1280, "vh": 800, "offscreen": [["", "6:15 AM · Team offsite in the city", -407, 30, 400]]}
        result = {"surfaces": {"board": {"audit": audit}}, "edges": []}
        self.assertEqual(len([f for f in gate.judge("standalone", result) if f.startswith("FIT board: off the glass")]), 1)

    def test_the_smallest_wall_glass_keeps_its_tiles_under_a_finger(self):
        # #206: a 5-inch 800 x 480 panel, music playing (the Now Playing card up),
        # in the stylesheet's look, under a header-strip theme and a hero theme:
        # the tiles, the top row and the card are judged, in every set.
        self.assertEqual((gate.PROFILES["panel5"]["w"], gate.PROFILES["panel5"]["h"], gate.PROFILES["panel5"]["dpr"]), (800, 480, 1))
        for name in ("fast", "full", "edge", "rtl", "large"):
            for board, variants in gate.PANELS.items():
                self.assertIn(board, gate.SETS[name]["boards"])
                self.assertEqual(gate.SETS[name]["variants"][board], variants)
        self.assertEqual([v["name"] for v in gate.PANEL5], ["music", "music-clear", "music-paper", "clear"])
        for variant in gate.PANEL5[:3]:
            self.assertIn("music=1", variant["query"])
        # #250: Clear with five tiles and no music, whose values were cut at the foot.
        self.assertNotIn("music=1", gate.PANEL5[3]["query"])
        for board, variants in gate.PANELS.items():
            for variant in variants:
                self.assertIs(variant["crawl"], False)
                want = ["camera-fit"] if board.endswith("-cams") or board.endswith("-cams-tall") else ["tiles-reach"]
                self.assertEqual(gate.variant_sequences(board, gate.SETS["fast"], variant), want)
        # #208: the same panel upright, under a theme of each layout, and with the bedside face.
        self.assertEqual((gate.PROFILES["panel5-tall"]["w"], gate.PROFILES["panel5-tall"]["h"]), (480, 800))
        self.assertEqual([v["name"] for v in gate.PANEL5_TALL], ["plain", "clear", "mono", "linen", "paper"])
        self.assertEqual((gate.PROFILES["panel5-bedside"]["w"], gate.PROFILES["panel5-bedside"]["h"]), (800, 480))
        self.assertEqual((gate.PROFILES["panel5-crowd"]["w"], gate.PROFILES["panel5-crowd"]["h"]), (800, 480))
        _, _, expect = sequences.SEQUENCES["tiles-reach"]
        self.assertEqual(expect["where"], "board")
        for words in ("elementFromPoint", ".hd-win__tiles > .hd-win__tile", ".hd-win__now", "not whole on the glass", "hd-win__tile-value", "is cut off"):
            self.assertIn(words, expect["probe"])
        # What the probe returns is a failure, worded as it was found.
        r = {"name": "tiles-reach", "where": "board", "expect": "board", "inv": [],
             "probe": ['a tap on tile "Kitchen speaker" at 435,366 lands on div.hd-win__now'], "frames": {"n": 30, "p50": 16.7, "p90": 17, "max": 20}}
        self.assertEqual(len(sequences.judge([r])), 1)
        self.assertTrue(sequences.judge([r])[0].startswith('SEQ tiles-reach: a tap on tile "Kitchen speaker" at 435,366 lands on div.hd-win__now'))


    def test_a_camera_on_the_smallest_wall_glass_is_judged_for_its_picture(self):
        # #245: the 800 x 480 panel with six cameras, lying down (the stylesheet's look and
        # Clear) and upright: the camera's sheet opened from its tile, then the probe.
        self.assertEqual((gate.PROFILES["panel5-cams"]["w"], gate.PROFILES["panel5-cams"]["h"]), (800, 480))
        self.assertEqual((gate.PROFILES["panel5-cams-tall"]["w"], gate.PROFILES["panel5-cams-tall"]["h"]), (480, 800))
        self.assertEqual([v["name"] for v in gate.PANEL5_CAMS], ["plain", "clear", "larger", "larger-clear"])
        # #250: the bigger glasses, where the box has the picture's shape.
        for board, size in (("desk-cams", (1280, 720)), ("kitchen-cams", (1920, 1080)), ("tablet-cams-tall", (768, 1024))):
            self.assertEqual((gate.PROFILES[board]["w"], gate.PROFILES[board]["h"]), size)
        self.assertEqual([v["name"] for v in gate.PANEL5_CAMS_TALL], ["plain"])
        pre, _, expect = sequences.SEQUENCES["camera-fit"]
        self.assertIn(".hd-win__tile--camera", pre[0][0])
        self.assertEqual(expect["where"], "Front door")
        for words in ("is cropped", "objectFit", "chips are on", "under a", "the close", "elementFromPoint", "hd-win__tile-label", "--hd-touch-min"):
            self.assertIn(words, expect["probe"])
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

        def wait_still(self, min_s=0.0, max_s=4.0):
            return min_s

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


class JudgedOnTheFramesDrawn(unittest.TestCase):
    """Issue 94: a timing over budget is weighed against the frames the browser
    actually drew, on a busy host only; the page's own jank is never excused."""

    def edge(self, **kw):
        return {"from": "House#1", "control": "Recipes", "cls": "hd-win__chip", "kind": "nav", "feedback_ms": 20,
                "changed": True, "long_ms": 0, "path": [], **kw}

    def test_frames_drawn_late_on_a_busy_host_widen_the_budget_with_the_numbers(self):
        # A press felt at 130 ms with every other frame at 40 ms, load 3/core: x2.4.
        e = self.edge(feedback_ms=130, frame_p50=40.0, load_per_core=3.0)
        fails = judge("x", board(edges=[e]))
        self.assertEqual([f.split(" ")[0] for f in fails], ["WARN-PRESS"], fails)
        self.assertIn("frames drawn at 40.0 ms (x2.4)", fails[0])
        # Past even that: red.
        e = self.edge(feedback_ms=300, frame_p50=40.0, load_per_core=3.0)
        self.assertEqual([f.split(" ")[0] for f in judge("x", board(edges=[e]))], ["PRESS"])

    def test_late_frames_on_a_quiet_host_are_the_pages_own_jank(self):
        e = self.edge(feedback_ms=130, frame_p50=40.0, load_per_core=0.3)
        fails = judge("x", board(edges=[e]))
        self.assertEqual([f.split(" ")[0] for f in fails], ["PRESS"], fails)
        self.assertIn("frames at 40.0 ms", fails[0])

    def test_one_long_task_stretches_one_frame_not_the_median(self):
        # A page that blocks 700 ms once on a busy host: its other frames are on
        # time, so the frames excuse nothing and the task is red.
        e = self.edge(long_ms=700, frames={"n": 50, "p50": 16.7, "p90": 17.1, "max": 700}, load_per_core=3.0)
        self.assertEqual([f.split(" ")[0] for f in judge("x", board(edges=[e]))], ["LONG"])

    def test_a_starved_renderer_long_task_warns_with_its_frames(self):
        # LONG 629 ms at load 3.4/core with the frames at 55 ms (x3.3): the host.
        e = self.edge(long_ms=629, frame_p50=55.0, load_per_core=3.4)
        fails = judge("x", board(edges=[e]))
        self.assertEqual([f.split(" ")[0] for f in fails], ["WARN-LONG"], fails)

    def test_retime_takes_the_median_of_the_tries_frames(self):
        from unittest import mock

        class Fake:
            def retime(self, edge, times):
                return [{"long_ms": 0, "feedback_ms": f, "frames": {"p50": p}} for f, p in
                        ((120, 33.0), (125, 40.0), (118, 50.0), (130, 45.0))[:times]]
        e = self.edge(feedback_ms=140, frames={"n": 60, "p50": 35.0})
        b = board(edges=[e])
        with mock.patch.object(gate, "host_load_per_core", lambda: 2.5):
            retime(Fake(), b, log=lambda s: None)
        self.assertEqual(b["edges"][0]["frame_p50"], 40.0)
        self.assertEqual([f.split(" ")[0] for f in judge("x", b)], ["WARN-PRESS"])


class SequencesRetriedOnlyWhenTheBrowserWasBehind(unittest.TestCase):
    """Issue 94: a sequence that fails while the browser drew late is run once
    more and, passing, is a WARN with both tries' numbers; failing twice, red.
    One that fails with its frames on time is red at once."""

    LATE = {"n": 80, "p50": 30.0, "p90": 60.0, "max": 400.0}
    ON_TIME = {"n": 80, "p50": 16.7, "p90": 17.0, "max": 20.0}

    def run_with(self, tries):
        from unittest import mock
        calls = []

        def one(crawl, name):
            r = {"name": name, "skipped": None, "expect": "House", "inv": [], "probe": [], **tries[len(calls)]}
            calls.append(name)
            return r
        crawl = mock.Mock()
        with mock.patch.object(sequences, "run_one", one):
            out = sequences.run(crawl, ["back-reopen-back:recipes"])
        return out, calls

    def test_late_then_right_is_a_warning(self):
        out, calls = self.run_with([{"where": "Recipes", "frames": self.LATE}, {"where": "House", "frames": self.ON_TIME}])
        self.assertEqual(len(calls), 2)
        fails = sequences.judge(out)
        self.assertEqual([f.split(" ")[0] for f in fails], ["WARN-SEQ"], fails)
        self.assertIn("ended on Recipes, not House", fails[0])
        self.assertIn("p90 60.0", fails[0])

    def test_late_and_wrong_twice_is_red(self):
        out, calls = self.run_with([{"where": "Recipes", "frames": self.LATE}, {"where": "Recipes", "frames": self.LATE}])
        self.assertEqual(len(calls), 2)
        fails = sequences.judge(out)
        self.assertEqual([f.split(" ")[0] for f in fails], ["SEQ"], fails)

    def test_wrong_on_time_is_red_at_once(self):
        out, calls = self.run_with([{"where": "Recipes", "frames": self.ON_TIME}])
        self.assertEqual(len(calls), 1)
        fails = sequences.judge(out)
        self.assertEqual([f.split(" ")[0] for f in fails], ["SEQ"], fails)
        self.assertIn("on time, not retried", fails[0])

    def test_the_waits_that_wait_for_a_landing_are_completion_waits(self):
        # The reopen-then-Back and the night switch's steps wait for the glass to
        # land, not a fixed time a loaded host outruns.
        steps = sequences.SEQUENCES["back-reopen-back:recipes"][1]
        self.assertIsInstance(steps[1][1], sequences.still)
        self.assertEqual(steps[0][1], 100)   # the race itself stays timed
        night = sequences.SEQUENCES["night-midslide"][1]
        self.assertEqual(night[0][1], 60)
        self.assertIsInstance(night[1][2], sequences.still)


class ASkipWhileBehindIsRetriedToo(unittest.TestCase):
    def test_a_step_not_on_the_glass_while_the_browser_was_behind(self):
        from unittest import mock
        tries = [{"skipped": ".hd-win__more not on the glass", "where": "House",
                  "frames": {"n": 30, "p50": 66.7, "p90": 250.0, "max": 6549.8}},
                 {"skipped": None, "where": "House", "frames": {"n": 80, "p50": 16.7, "p90": 17.0, "max": 20.0}}]
        calls = []

        def one(crawl, name):
            r = {"name": name, "expect": "House", "inv": [], "probe": [], **tries[len(calls)]}
            calls.append(name)
            return r
        with mock.patch.object(sequences, "run_one", one):
            out = sequences.run(mock.Mock(), ["night-midslide"])
        self.assertEqual(len(calls), 2)
        self.assertEqual([f.split(" ")[0] for f in sequences.judge(out)], ["WARN-SEQ"])


class ARetimeReachesWhatTheCrawlReached(unittest.TestCase):
    """Issue 152: on the phone in larger text the house menu's lower rows
    (People, Chores, Timers) are under the fold. The crawl scrolled to them for
    the first press; the retime did not, was "lost" every time, and one slow
    try on a busy host ("Chores (back): still drawn 613.2 ms" at load 1.1 a
    core) was judged alone, red."""

    class Glass:
        """A sheet with one row in view and one under the fold, until scrolled to."""
        def __new__(cls, leaves=(), gone=False):
            from tools.uiqa.crawl.engine import Crawl

            class Stub(Crawl):
                def __init__(self):
                    self.scroll, self.scrolled, self.tapped, self.leaves = False, [], [], list(leaves)
                    self.asked = []
                    self.rows = [] if gone else ["Send a photo", "Chores"]

                def controls(self):
                    return [{"i": i, "label": label, "cls": "hd-win__chip is-on", "x": 10, "y": 100 * i,
                             "hittable": label != "Chores" or bool(self.scrolled)} for i, label in enumerate(self.rows)]

                def ev(self, js):
                    self.scrolled.append(js)
                    self.asked.append(js)

                def tap(self, x, y, hold=0.06):
                    self.tapped.append((x, y))

                def close_all(self):
                    self.scrolled.clear()   # the menu opens at its top again
                    return True

                def sig(self):
                    return "board"

                def settle(self, max_s=4.0):
                    return 0

                def go_back(self, parent_key):
                    return "hd-win__back", {"leave_ms": self.leaves.pop(0), "feedback_ms": 20,
                                            "frames": {"n": 63, "p50": 16.7, "p90": 16.7, "max": 16.8}}, True

                def press(self, k, label, after=1.2, still=False):
                    self.tapped.append((k["x"], k["y"]))
                    return {"long_ms": 0, "feedback_ms": 30, "frames": {"p50": 16.7}}
            return Stub()

    EDGE = {"from": "House#1", "path": [{"label": "Send a photo", "cls": "hd-win__chip"}], "control": "Chores",
            "cls": "hd-win__chip"}

    def setUp(self):
        from unittest import mock
        from tools.uiqa.crawl import engine
        patcher = mock.patch.object(engine.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_way_back_under_the_fold_is_gone_through_again(self):
        from tools.uiqa.crawl.engine import SCROLL_TO
        glass = self.Glass(leaves=[180, 185.7, 181.4, 181.6])
        self.assertEqual(glass.retime_back(dict(self.EDGE), 4), [180, 185.7, 181.4, 181.6])
        self.assertEqual(len(glass.back_frames), 4)
        # Brought into view each time, then touched where it then is.
        self.assertEqual(glass.asked, [SCROLL_TO % 1] * 4)
        self.assertEqual(glass.tapped.count((10, 100)), 4)

    def test_a_press_under_the_fold_is_pressed_again(self):
        glass = self.Glass()
        samples = glass.retime(dict(self.EDGE), 4)
        self.assertEqual([s["feedback_ms"] for s in samples], [30] * 4)

    def test_a_step_of_the_way_there_under_the_fold_is_scrolled_to_on_a_wall_too(self):
        # explore() scrolls to what it presses on every glass; the way back to
        # it only did where the page scrolls (a phone).
        glass = self.Glass()
        self.assertFalse(glass.scroll)
        self.assertTrue(glass.replay([{"label": "Chores", "cls": "hd-win__chip"}]))
        self.assertEqual(glass.tapped, [(10, 100)])

    def test_what_is_not_there_is_still_lost(self):
        glass = self.Glass(gone=True)
        self.assertIsNone(glass.retime_back(dict(self.EDGE), 4))
        self.assertIsNone(glass.retime(dict(self.EDGE), 4))
        self.assertIsNone(glass.spot("Chores", "hd-win__chip"))

    def test_another_class_with_the_same_words_is_not_it(self):
        glass = self.Glass()
        self.assertIsNone(glass.spot("Chores", "hd-win__tile"))
        self.assertEqual(glass.spot("Send a photo", "hd-win__chip is-on")["label"], "Send a photo")

    def _judged(self, crawl, load):
        from unittest import mock
        once = {**self.EDGE, "kind": "nav", "feedback_ms": 30, "changed": True, "long_ms": 0,
                "back": "hd-win__back", "back_lands": True, "back_leave_ms": 613.2, "back_left_on": [],
                "back_open_layers": 1, "back_repainted": True,
                "back_frames": {"n": 67, "p50": 16.7, "p90": 16.7, "max": 316.6}}
        b = board(edges=[once])
        with mock.patch.object(gate, "host_load_per_core", lambda: load):
            retime(crawl, b, log=lambda s: None)
        return judge("phone", b), b["edges"][0]

    def test_the_run_that_went_red_is_a_warning_with_every_try(self):
        # The numbers of the red run, and of the same Back gone through again
        # on the runner at load 13.8 (11 cores).
        fails, edge = self._judged(self.Glass(leaves=[180, 185.7, 181.4, 181.6]), load=1.11)
        self.assertEqual([f.split(" ")[0] for f in fails], ["WARN-GHOST"])
        self.assertIn("[613.2, 180, 185.7, 181.4, 181.6]", fails[0])
        self.assertEqual(edge["back_load_per_core"], 1.11)
        self.assertNotIn("back_retime_lost", edge)

    def test_slow_every_time_is_a_ghost_at_that_load_and_on_a_quiet_host(self):
        # As strict as before: the median judges, and a load under
        # LOAD_SOFT_PER_CORE with frames on time excuses nothing.
        for load in (1.11, 0.2):
            fails, _ = self._judged(self.Glass(leaves=[590, 640, 602, 611]), load=load)
            self.assertEqual([f.split(" ")[0] for f in fails], ["GHOST"], load)
            self.assertIn("still drawn 611 ms", fails[0])

    def test_a_retime_still_lost_is_judged_on_its_one_try_and_says_so(self):
        fails, edge = self._judged(self.Glass(gone=True), load=1.11)
        self.assertEqual([f.split(" ")[0] for f in fails], ["GHOST"])
        self.assertIn("one try: the way to it was lost", fails[0])
        self.assertTrue(edge["back_retime_lost"])
        # Busy enough to be the host: a warning, and it still says it is one try.
        fails, _ = self._judged(self.Glass(gone=True), load=2.6)
        self.assertEqual([f.split(" ")[0] for f in fails], ["WARN-GHOST"])
        self.assertIn("one try", fails[0])
        # A lost retime of a slow press says so too.
        from unittest import mock
        b = board(edges=[{**self.EDGE, "kind": "nav", "feedback_ms": 20, "changed": True, "long_ms": 214}])
        with mock.patch.object(gate, "host_load_per_core", lambda: 0.5):
            retime(self.Glass(gone=True), b, log=lambda s: None)
        self.assertEqual([f.split(" ")[0] for f in judge("phone", b)], ["LONG"])
        self.assertIn("one try", judge("phone", b)[0])


class PickedJobsAndPhases(unittest.TestCase):
    """--only (scripts/ci.sh --crawl-only) and --first (the jobs red in the last
    crawl, first): the gate's own main with the crawls stood in for."""

    def run_gate(self, *argv, red=()):
        import contextlib
        import io
        import json
        import os
        import tempfile
        ran = []

        def item(name):
            ran.append(name)
            fails = ["INV board > x: IMG-POP y drawn before it loaded"] if name in red else []
            return [{"name": name, "fails": fails, "surfaces": 1, "presses": 1, "sequences": 0, "seconds": 1,
                     "load": [0.0, 0.0, 0.0]}]

        class Srv:
            def shutdown(self):
                pass
        patches = [
            mock.patch.object(gate, "serve", lambda root: (Srv(), 0)),
            mock.patch.object(gate, "_crawl_variant", lambda port, board, cfg, out, variant, cdp=None:
                              item(gate.variant_name(board, variant))),
            mock.patch.object(gate, "_phone_music", lambda port, which, devices=None, part="all":
                              [{"name": "phone-music", "fails": [], "seconds": 1}]),
            mock.patch.object(gate, "_theme_contrast", lambda port, theme, cfg, out, cdp: item(f"theme-{theme}")),
        ]
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack, contextlib.redirect_stdout(out):
            for p in patches:
                stack.enter_context(p)
            code = gate.main([tmp, tmp, "--set", "fast", "--jobs", "1", *argv])
            path = os.path.join(tmp, "gate.json")
            summary = {}
            if os.path.exists(path):
                with open(path) as fh:
                    summary = json.load(fh)
        return code, ran, out.getvalue(), summary

    def test_a_job_is_picked_by_its_report_name(self):
        self.assertTrue(gate.picked("kitchen@larger-text", ["kitchen@larger-text"]))
        self.assertFalse(gate.picked("kitchen", ["kitchen@larger-text"]))
        self.assertFalse(gate.picked("kitchen@larger-text", ["kitchen"]))       # `kitchen` is the kitchen by day
        self.assertTrue(gate.picked("kitchen", ["kitchen@*"]))
        self.assertTrue(gate.picked("kitchen@rtl", ["kitchen@*"]))
        self.assertFalse(gate.picked("kitchen-x@rtl", ["kitchen@*"]))
        self.assertTrue(gate.picked("phone-music:pixel", ["phone-music"]))
        self.assertTrue(gate.picked("theme-mono", ["x", "theme-mono"]))

    def test_only_runs_exactly_the_named_jobs(self):
        code, ran, out, summary = self.run_gate("--only", "kitchen@larger-text,phone")
        self.assertEqual((code, ran), (0, ["kitchen@larger-text", "phone"]))
        self.assertEqual(summary["only"], ["kitchen@larger-text", "phone"])
        self.assertIn("UIQA-CRAWL GREEN", out)
        code, ran, _, _ = self.run_gate("--only", "kitchen@*")
        self.assertEqual(code, 0)
        self.assertEqual(ran, [gate.variant_name("kitchen", v) for v in gate.SETS["fast"]["variants"]["kitchen"]])
        code, ran, _, _ = self.run_gate("--only", "theme-mono")
        self.assertEqual((code, ran), (0, ["theme-mono"]))

    def test_only_with_a_name_the_set_does_not_have_runs_nothing(self):
        code, ran, out, _ = self.run_gate("--only", "kitchen@no-such-state")
        self.assertEqual((code, ran), (2, []))
        self.assertIn("names no job of the fast set: kitchen@no-such-state", out)

    def test_first_runs_the_previously_red_jobs_and_stops_when_they_are_still_red(self):
        code, ran, out, summary = self.run_gate("--first", "kitchen@larger-text,kitchen@arranged", red=("kitchen@arranged",))
        self.assertEqual(code, 1)
        self.assertEqual(ran, ["kitchen@larger-text", "kitchen@arranged"])       # nothing else was crawled
        self.assertIn("phase 1 is red: the other", out)
        self.assertIn("UIQA-CRAWL RED (stopped after the jobs red in the last crawl:", out)
        self.assertEqual(summary["first"], ["kitchen@larger-text", "kitchen@arranged"])
        self.assertIn("kitchen", summary["not_run"])
        self.assertIn("theme-mono", summary["not_run"])
        self.assertNotIn("kitchen@arranged", summary["not_run"])
        # The report still names each job that ran, red or green.
        self.assertIn("== kitchen@larger-text: 1 surfaces, 1 presses, 0 sequences, 0 failures", out)
        self.assertIn("== kitchen@arranged: 1 surfaces, 1 presses, 0 sequences, 1 failures", out)

    def test_first_then_the_rest_when_they_are_green(self):
        whole, everything, _, _ = self.run_gate()
        code, ran, out, summary = self.run_gate("--first", "kitchen@larger-text,no-such-job")
        self.assertEqual((whole, code), (0, 0))
        self.assertEqual(ran[0], "kitchen@larger-text")
        self.assertEqual(sorted(ran), sorted(everything))                        # the whole set, each job once
        self.assertEqual(summary["not_run"], [])
        self.assertIn("phase 1 is green: phase 2 of 2", out)
        self.assertIn("UIQA-CRAWL GREEN", out)

    def test_a_red_job_in_the_second_phase_is_red_as_ever(self):
        code, _, out, summary = self.run_gate("--first", "kitchen@larger-text", red=("phone",))
        self.assertEqual(code, 1)
        self.assertEqual(summary["not_run"], [])
        self.assertIn("UIQA-CRAWL RED\n", out)                                   # not "stopped": the retry may run

    def test_an_invariant_s_evidence_is_kept(self):
        import os
        from tools.uiqa.crawl import engine
        here = os.path.dirname(gate.__file__)
        with open(os.path.join(here, "glitches.js")) as fh:
            glitches = fh.read()
        with open(os.path.join(here, "invariants.js")) as fh:
            invariants = fh.read()
        # IMG-POP says where the picture's bytes come from, its classes, its
        # neighbors and what is drawn over it; the watch hands that on whole.
        for words in ("first drawn unloaded:", "scheme(img)", "elementFromPoint", "its sibling", "frame(s) later"):
            self.assertIn(words, glitches)
        self.assertIn("if (w[2]) V.push(", invariants)
        self.assertTrue(callable(engine.Crawl.evidence_shot))
        # The picture of the glass is taken only on a finding, and never fails the crawl.
        c = engine.Crawl.__new__(engine.Crawl)
        c.out, c.log = "/nonexistent/never-made", (lambda s: None)
        c.c = mock.Mock()
        c.c.call.side_effect = RuntimeError("no browser")
        c.evidence_shot([["IMG-POP", "x"]])
        self.assertEqual(c.evidence, 1)
