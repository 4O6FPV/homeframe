"""tvcrawl's logic without a TV: focus parsing, the graph's bookkeeping, expectations, latency."""
import unittest

from tools.tvcrawl import crawl, latency
from tools.tvcrawl.device import Device, focus_of, ident

DUMP = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?><hierarchy rotation="0">
<node index="0" text="" class="android.view.View" package="app.homeframe.tv" focused="false" bounds="[0,0][1920,1080]">
<node index="1" text="" content-desc="" class="android.view.View" package="app.homeframe.tv" focused="true" bounds="[1540,916][1672,1020]">
<node index="0" text="Search" class="android.widget.TextView" package="app.homeframe.tv" focused="false" bounds="[1560,990][1650,1010]" />
</node>
<node index="2" text="Rooms &amp; volume" class="android.view.View" package="app.homeframe.tv" focused="false" bounds="[273,933][481,999]" />
</node></hierarchy>"""


class FocusTest(unittest.TestCase):
    def test_label_comes_from_the_text_inside(self):
        f = focus_of(DUMP)
        self.assertEqual(f["label"], "Search")
        self.assertEqual(f["bounds"], "[1540,916][1672,1020]")
        self.assertEqual(f["n_focused"], 1)
        self.assertEqual(ident(f), "Search@[1540,916][1672,1020]")

    def test_nothing_focused(self):
        self.assertIsNone(focus_of(DUMP.replace('focused="true"', 'focused="false"')))

    def test_two_focused_are_counted(self):
        two = DUMP.replace('text="Rooms &amp; volume" class="android.view.View" package="app.homeframe.tv" focused="false"',
                           'text="Rooms &amp; volume" class="android.view.View" package="app.homeframe.tv" focused="true"')
        self.assertEqual(focus_of(two)["n_focused"], 2)
        self.assertEqual(focus_of(two)["label"], "Rooms & volume")

    def test_ok_and_volume_keys_are_never_plain_keys(self):
        dev = Device({"serial": "x", "adb": ["true"]})
        for k in ("OK", "VOLUME_UP", "MENU", "POWER"):
            with self.assertRaises(ValueError):
                dev.key(k)


class GraphTest(unittest.TestCase):
    def test_an_arrow_its_opposite_does_not_undo_is_reported(self):
        g = crawl.Graph()
        g.note("Search", "UP", "poster9", "Cameras")
        g.note("YouTube", "RIGHT", "Plex", "YouTube")
        g.note("YouTube", "LEFT", "YouTube", None)            # the row's end holds: fine
        kinds = [a["kind"] for a in g.anomalies]
        self.assertEqual(kinds, ["not_reversible"])
        self.assertEqual(g.anomalies[0]["back_to"], "Cameras")

    def test_paths_use_the_edges_found(self):
        g = crawl.Graph()
        g.note("A", "RIGHT", "B", "A")
        g.note("B", "RIGHT", "C", "B")
        self.assertEqual(g.path("A", "C"), ["RIGHT", "RIGHT"])
        self.assertEqual(g.path("C", "A"), ["LEFT", "LEFT"])
        self.assertIsNone(g.path("A", "Z"))


class ExpectTest(unittest.TestCase):
    def test_expectations(self):
        f = {"label": "Search", "bounds": "[1,1][2,2]", "n_focused": 1}
        saved = {"s": dict(f), "o": {"label": "Cameras", "bounds": "[0,0][1,1]", "n_focused": 1}}
        self.assertIsNone(crawl.matches(f, {"label": "Sea"}, saved))
        self.assertIsNotNone(crawl.matches(f, {"label": "All apps"}, saved))
        self.assertIsNone(crawl.matches(f, {"same_as": "s"}, saved))
        self.assertIsNotNone(crawl.matches(f, {"same_as": "o"}, saved))
        self.assertIsNotNone(crawl.matches(f, {"not_same_as": "s"}, saved))
        self.assertIsNotNone(crawl.matches(None, {}, saved))
        self.assertIsNotNone(crawl.matches(dict(f, n_focused=2), {}, saved))


def _trace(events):
    lines = []
    for ts, tid, ph, name in events:
        thread = "RenderThread" if tid == "101" else "pp.homeframe.tv"
        lines.append(f" {thread}-{tid} (  100) [001] ...1 {ts:.6f}: tracing_mark_write: {ph}|100" + (f"|{name}" if ph == "B" else ""))
    return "\n".join(lines)


class LatencyTest(unittest.TestCase):
    def test_key_down_to_the_next_frame_drawn(self):
        t = _trace([
            (10.000, "100", "B", "deliverInputEvent src=0x0 eventTimeNano=9995000000 id=0x1"), (10.001, "100", "E", ""),
            (10.003, "100", "B", "deliverInputEvent src=0x0 eventTimeNano=9995000000 id=0x2"), (10.004, "100", "E", ""),   # its key up
            (10.020, "101", "B", "DrawFrame"), (10.025, "101", "E", ""),
            (12.000, "100", "B", "deliverInputEvent src=0x0 eventTimeNano=11999000000 id=0x3"), (12.001, "100", "E", ""),
            (13.500, "101", "B", "DrawFrame"), (13.505, "101", "E", ""),    # 1.5 s later: an edge, nothing changed
        ])
        ps = latency.presses(t, "100")
        self.assertEqual(len(ps), 2)
        self.assertAlmostEqual(ps[0]["drawn_ms"], 30.0, places=0)
        self.assertFalse(ps[0]["no_change"])
        self.assertTrue(ps[1]["no_change"])
        j = latency.judge(ps, {"median_ms": 60, "max_no_change": 0})
        self.assertEqual(j["timed"], 1)
        self.assertEqual(len(j["fails"]), 1)          # the edge press is over max_no_change
        self.assertEqual(latency.judge(ps, {"median_ms": 20})["fails"], ["median 30.0 ms > 20"])


class RestTest(unittest.TestCase):
    def test_thumb_diff_tells_a_ghost_from_a_still_screen(self):
        base = bytes([40] * (96 * 54))
        self.assertEqual(crawl.thumb_diff(base, base), {"mean": 0.0, "changed": 0.0})
        # a dark panel left at half opacity over the right third: many pixels move a little
        ghost = bytes(20 if (i % 96) > 64 else 40 for i in range(96 * 54))
        d = crawl.thumb_diff(base, ghost)
        self.assertGreater(d["mean"], 6)
        self.assertEqual(d["changed"], 0.0)            # 20 levels: under the "changed" step...
        # ...but a highlight drawn elsewhere moves a few pixels a lot
        hi = bytearray(base); hi[100:130] = bytes([250] * 30)
        self.assertGreater(crawl.thumb_diff(base, bytes(hi))["changed"], 0.005)
        self.assertEqual(crawl.thumb_diff(b"", base)["mean"], 255.0)

    def test_focus_must_be_one_element_on_screen(self):
        ok = {"label": "x", "bounds": "[10,10][100,100]", "n_focused": 1}
        self.assertIsNone(crawl.focus_visible(ok))
        self.assertIn("no size", crawl.focus_visible(dict(ok, bounds="[10,10][10,100]")))
        self.assertIn("off screen", crawl.focus_visible(dict(ok, bounds="[1930,10][2000,100]")))
        self.assertIn("2 elements", crawl.focus_visible(dict(ok, n_focused=2)))
        self.assertIsNotNone(crawl.focus_visible(None))

    def test_same_element_allows_a_clipped_box(self):
        a = {"label": "❚❚", "bounds": "[744,464][828,548]", "n_focused": 1}
        self.assertTrue(crawl.same_element(a, dict(a, bounds="[744,494][828,548]")))
        self.assertFalse(crawl.same_element(a, dict(a, bounds="[900,464][984,548]")))
        self.assertFalse(crawl.same_element(a, dict(a, label="⏭")))

    def test_burst_refuses_ok_off_target(self):
        dev = Device({"serial": "x", "adb": ["true"]})
        dev.focus = lambda: {"label": "Plex", "bounds": "[0,0][1,1]", "n_focused": 1, "package": ""}
        self.assertFalse(dev.burst(["OK", "BACK"], ok_on="Search"))
        self.assertFalse(dev.burst(["OK"], ok_on=None))
        with self.assertRaises(ValueError):
            dev.burst(["VOLUME_UP"])


class RemotesAndSoakTest(unittest.TestCase):
    def test_activity_on_both_androids(self):
        from tools.tvcrawl.device import activity_of
        self.assertEqual(activity_of("  mResumedActivity: ActivityRecord{e799479 u0 app.homeframe.tv/.HomeActivity t7666}"), "app.homeframe.tv/.HomeActivity")
        self.assertEqual(activity_of("      topResumedActivity=ActivityRecord{e799479 u0 app.homeframe.tv/.HomeActivity t7666}"), "app.homeframe.tv/.HomeActivity")
        self.assertEqual(activity_of(""), "")

    def test_sofabaton_reports_are_what_its_hub_sends(self):
        import json
        lines = [json.loads(x) for x in Device.hid_script(["DOWN", "OK", "BACK", "HOME"]).splitlines()]
        reports = [x["report"] for x in lines if x["command"] == "report"]
        self.assertEqual(reports[0], [1, 0, 0, 0x51, 0, 0, 0, 0, 0])     # keyboard Down arrow
        self.assertEqual(reports[2], [2, 0x41, 0x00])                    # consumer Menu Pick = OK
        self.assertEqual(reports[4], [2, 0x24, 0x02])                    # AC Back
        self.assertEqual(reports[6], [2, 0x23, 0x02])                    # AC Home
        with self.assertRaises(ValueError):
            Device.hid_script(["MENU"])                                  # a Shield's Sleep menu: never

    def test_sofabaton_refuses_ok_off_target(self):
        dev = Device({"serial": "x", "adb": ["true"]})
        dev.focus = lambda: {"label": "Lights", "bounds": "[0,0][1,1]", "n_focused": 1, "package": ""}
        self.assertFalse(dev.sofabaton(["OK"], ok_on="Search"))
        self.assertFalse(dev.sofabaton(["PLAY_PAUSE"]))

    def test_server_requests_are_test_chips_only(self):
        dev = Device({"serial": "x", "adb": ["true"], "tv_id": "office", "command_cmd": ["true"]})
        self.assertIsNone(crawl.send_command(dev, {"kind": "info", "seconds": 60}))
        self.assertIsNone(crawl.send_command(dev, {"clear": True}))
        self.assertIn("only sends test chips", crawl.send_command(dev, {"action": "open_app"}))
        self.assertIn("no command_cmd", crawl.send_command(Device({"serial": "x"}), {"kind": "info"}))

    def test_a_chip_waits_for_a_still_remote(self):
        log = "\n".join([
            "11-27 18:43:10.763  9 9 I HFKeys  : key KEYCODE_DPAD_RIGHT dev=Sofabaton",
            "11-27 18:43:11.573  9 9 I HFKeys  : key KEYCODE_DPAD_LEFT dev=Sofabaton",
            "11-27 18:43:13.183  9 9 I HomeframeChip: home: test-tv-info takes the remote: ok"])
        self.assertIsNone(crawl.chip_waited(log, 1400))
        self.assertIn("after a key", crawl.chip_waited(log, 2000))
        self.assertIn("no chip", crawl.chip_waited("", 1400))

    def test_soak_plan_never_presses_ok(self):
        import random
        from tools.tvcrawl import soak
        keys = {k for b in soak.plan(random.Random(3), 2000) for k in b}
        self.assertTrue(keys <= {"UP", "DOWN", "LEFT", "RIGHT", "BACK", "HOME"})
        self.assertEqual(soak.plan(random.Random(3), 50), soak.plan(random.Random(3), 50))   # replayable

    def test_soak_memory_trend(self):
        from tools.tvcrawl import soak
        flat = [{"pss": 180_000 + (i % 3) * 2000} for i in range(24)]
        self.assertIsNone(soak.judge_memory(flat))
        leak = [{"pss": 180_000 + i * 4000} for i in range(24)]
        self.assertIn("grew", soak.judge_memory(leak))



class PseudoLocaleTest(unittest.TestCase):
    def test_strings_xml_text_and_plain_text_told_apart(self):
        from tools.tvcrawl.device import pseudo_report, texts_of
        xml = """<hierarchy><node text="[Ûþ ñéxţ one two]" package="app.homeframe.tv" />
<node text="Home Assistant offline" package="app.homeframe.tv" />
<node text="21°" package="app.homeframe.tv" /><node text="Plex" package="app.homeframe.tv" />
<node text="Home Assistant offline" package="app.homeframe.tv" />
<node text="Some other app" package="com.example" /></hierarchy>"""
        texts = texts_of(xml, "app.homeframe.tv")
        self.assertEqual(texts, ["[Ûþ ñéxţ one two]", "Home Assistant offline", "21°", "Plex"])
        self.assertEqual(pseudo_report(texts), {"pseudo": ["[Ûþ ñéxţ one two]"], "plain": ["Home Assistant offline"]})

    def test_set_locale_takes_tags_only(self):
        calls = []
        dev = Device({"serial": "x", "adb": ["true"]})
        dev.sh = lambda cmd, timeout=40: calls.append(cmd) or "rc=0\n"
        self.assertIsNone(dev.set_locale("en-XA"))
        self.assertIsNone(dev.set_locale(""))
        self.assertIn("set-app-locales app.homeframe.tv --locales 'en-XA'", calls[0])
        self.assertIn("--locales ''", calls[1])
        with self.assertRaises(ValueError):
            dev.set_locale("en'; reboot; '")
        dev.sh = lambda cmd, timeout=40: "Unknown command: set-app-locales\nrc=255\n"
        self.assertIn("Android 13+", dev.set_locale("en-XA"))

    def test_pseudo_check_required_fails_without_pseudo_text(self):
        dev = Device({"serial": "x", "adb": ["true"]})
        dev.texts = lambda: ["Up next", "At home"]
        w = crawl.walk(dev, [{"pseudo_check": "required"}], log=lambda *_: None)
        self.assertEqual(len(w["failed"]), 1)
        dev.texts = lambda: ["[Ûþ ñéxţ one two]", "Weather loading"]
        w = crawl.walk(dev, [{"pseudo_check": "required"}], log=lambda *_: None)
        self.assertEqual(w["failed"], [])
        self.assertEqual(w["steps"][0]["pseudo"]["plain"], ["Weather loading"])

    def test_a_shot_step_saves_the_screen_in_the_runs_folder(self):
        import os
        import tempfile
        dev = Device({"serial": "x", "adb": ["true"]})
        saved = []
        dev.screencap = lambda path: saved.append(path)
        with tempfile.TemporaryDirectory() as out:
            w = crawl.walk(dev, [{"shot": "calendar"}], log=lambda *_: None, shots=out)
            self.assertEqual(saved, [os.path.join(out, "calendar.png")])
        self.assertEqual(w["failed"], [])
        crawl.walk(dev, [{"shot": "x"}], log=lambda *_: None)
        self.assertEqual(len(saved), 1, "no folder, no picture")

    def test_the_calendar_and_lists_pages_open_as_a_command_does(self):
        calls = []
        dev = Device({"serial": "x", "adb": ["true"]})
        dev.sh = lambda cmd, timeout=40: calls.append(cmd) or ""
        dev.open_screen("calendar")
        dev.open_screen("lists")
        self.assertIn("--es screen calendar", calls[0])
        self.assertIn("--es screen lists", calls[1])

    def test_shows_and_hides_look_at_texts_and_descriptions(self):
        from tools.tvcrawl.device import labels_of
        xml = DUMP.replace('content-desc="" class="android.view.View" package="app.homeframe.tv" focused="true"',
                           'content-desc="Calendar" class="android.view.View" package="app.homeframe.tv" focused="true"')
        labels = labels_of(xml, "app.homeframe.tv")
        self.assertIn("Calendar", labels)
        self.assertIn("Search", labels)
        self.assertIsNone(crawl.shown_or_hidden(labels, ["Calendar", "Rooms"], ["Lists"]))
        self.assertIn("not on screen", crawl.shown_or_hidden(labels, "Lists", []))
        self.assertIn("should not be", crawl.shown_or_hidden(labels, [], "Calendar"))

    def test_the_demo_house_and_its_guest_view(self):
        calls = []
        dev = Device({"serial": "x", "adb": ["true"]})
        dev.sh = lambda cmd, timeout=40: calls.append(cmd) or ""
        dev.demo("guest")
        dev.demo(False)
        self.assertIn("--ez demo true --ez demo_guest true", calls[0])
        self.assertIn("--ez demo false --ez demo_guest false", calls[1])
        with self.assertRaises(ValueError):
            dev.demo("yes")


if __name__ == "__main__":
    unittest.main()
