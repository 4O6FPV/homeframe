"""The demo's drift check (tools/demo/drift.py) and the capture's own helpers
(tools/demo/capture.py) that decide what a capture holds."""

import contextlib
import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from tools.demo import capture, drift

ROOT = Path(__file__).resolve().parents[3]
CAPTURE = ROOT / "frontend/demo/fixtures/capture.json"


def _capture(http=None, sockets=None, events=None, eink=None) -> dict:
    return {"captured_at": "2026-12-01T00:00:00+00:00", "about": "", "panels": {},
            "http": http or {}, "sockets": sockets or {}, "pictures": [],
            "eink": eink or [], "events": events or {}}


def _ok(body, status=200) -> dict:
    return {"status": status, "body": body}


class ShapeTest(unittest.TestCase):
    def test_values_do_not_matter_kinds_do(self):
        self.assertEqual(drift.shape({"a": 1, "b": "x"}), drift.shape({"a": 2.5, "b": "y"}))
        self.assertNotEqual(drift.shape({"a": 1}), drift.shape({"a": "1"}))

    def test_a_list_is_the_union_of_its_items(self):
        s = drift.shape([{"a": 1}, {"b": True}])
        self.assertEqual(set(s["list"]["obj"]), {"a", "b"})
        self.assertEqual(drift.shape([]), {"list": None})

    def test_an_object_keyed_by_data_is_a_map(self):
        s = drift.shape({"light.hall": {"state": "on"}, "lock.front": {"state": "locked"}})
        self.assertIn("map", s)
        self.assertEqual(set(s["map"]["obj"]), {"state"})


class DriftTest(unittest.TestCase):
    def test_the_same_capture_has_no_drift(self):
        committed = json.loads(CAPTURE.read_text(encoding="utf-8"))
        self.assertEqual(drift.drift(committed, committed), [])

    def test_other_values_are_no_drift(self):
        a = _capture({"/api/x": _ok({"n": 1, "when": "today", "items": [{"id": "a"}]})},
                     {"kitchen-window": [{"type": "hello", "v": 1}]})
        b = _capture({"/api/x": _ok({"n": 7, "when": "tomorrow", "items": [{"id": "b"}]})},
                     {"kitchen-window": [{"type": "hello", "v": 2}]})
        self.assertEqual(drift.drift(a, b), [])

    def test_a_key_added_removed_or_retyped_is_drift(self):
        a = _capture({"/api/x": _ok({"keep": 1, "gone": "x", "kind": 1})})
        b = _capture({"/api/x": _ok({"keep": 2, "new": [], "kind": "one"})})
        found = "\n".join(drift.drift(a, b))
        self.assertIn("GET /api/x .new: added (list)", found)
        self.assertIn("GET /api/x .gone: removed", found)
        self.assertIn("GET /api/x .kind: was num, now str", found)

    def test_an_endpoint_new_or_gone_and_a_status_change_are_drift(self):
        a = _capture({"/api/old": _ok({}), "/api/same": _ok({})})
        b = _capture({"/api/new": _ok({}), "/api/same": _ok({}, 404)})
        found = drift.drift(a, b)
        self.assertIn("GET /api/new: new (the server answers it; the demo does not have it)", found)
        self.assertIn("GET /api/old: gone (the demo has it; the capture no longer asks for it)", found)
        self.assertIn("GET /api/same: status 200 -> 404", found)

    def test_nested_items_and_frames(self):
        a = _capture(sockets={"hall-window": [{"type": "hello", "config": {"tiles": [{"k": "a"}]}}]})
        b = _capture(sockets={"hall-window": [{"type": "hello", "config": {"tiles": [{"k": "a", "x": 1}]}},
                                              {"type": "notes", "notes": []}]})
        found = drift.drift(a, b)
        self.assertIn("socket hall-window frame 'hello' .config.tiles[].x: added (num)", found)
        self.assertIn("socket hall-window frame 'notes': new", found)

    def test_null_on_one_side_and_an_empty_list_say_nothing(self):
        a = _capture({"/api/x": _ok({"camera": None, "items": []})})
        b = _capture({"/api/x": _ok({"camera": "front", "items": [{"a": 1}]})})
        self.assertEqual(drift.drift(a, b), [])

    def test_a_calendar_asked_at_another_moment_is_the_same_question(self):
        a = _capture({"/api/ha/calendar?end=2026-12-03T00%3A00%3A00.000Z&entity_ids=calendar.family"
                      "&start=2026-12-01T00%3A00%3A00.000Z": _ok({"events": []})})
        b = _capture({"/api/ha/calendar?end=2027-01-03T10%3A00%3A00.000Z&entity_ids=calendar.family"
                      "&start=2027-01-01T10%3A00%3A00.000Z": _ok({"events": []})})
        self.assertEqual(drift.drift(a, b), [])

    def test_an_id_the_server_minted_in_a_query_is_the_same_question(self):
        a = _capture({"/api/wallpapers?albums=bundled%2Cff2248ecda": _ok([])})
        b = _capture({"/api/wallpapers?albums=bundled%2C0a1b2c3d4e": _ok([])})
        self.assertEqual(drift.drift(a, b), [])
        c = _capture({"/api/wallpapers?albums=bundled": _ok([])})
        self.assertNotEqual(drift.drift(a, c), [])

    def test_events_eink_and_top_level_keys(self):
        a = _capture(events={"doorbell": [{"type": "alerts", "alerts": []}]})
        b = _capture(events={"doorbell": [{"type": "alerts", "alerts": [], "more": True}]},
                     eink=[{"file": "eink/hall-2.png", "room_id": "hall", "width": 800,
                            "height": 480, "levels": 2, "dither": "ordered"}])
        b["extra"] = 1
        found = drift.drift(a, b)
        self.assertIn("capture.json: top-level key 'extra' is new", found)
        self.assertIn("event doorbell frame 'alerts' .more: added (bool)", found)
        self.assertIn("e-ink eink/hall-2.png: new", found)

    def test_main_says_what_to_do_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp, "old.json"), Path(tmp, "new.json")
            old.write_text(json.dumps(_capture({"/api/x": _ok({"a": 1})})))
            new.write_text(json.dumps(_capture({"/api/x": _ok({"a": 1, "b": 2})})))
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                self.assertEqual(drift.main(["drift", str(old), str(old)]), 0)
                self.assertEqual(drift.main(["drift", str(old), str(new)]), 1)
                listed = _capture(eink=[{"file": "eink/none.png"}])
                old.write_text(json.dumps(listed))
                self.assertEqual(drift.main(["drift", str(old), str(old)]), 1)
            self.assertIn("GET /api/x .b: added (num)", said.getvalue())
            self.assertIn("Run scripts/demo-capture.sh", said.getvalue())
            self.assertIn("e-ink eink/none.png: listed but not committed", said.getvalue())


class CaptureHelpersTest(unittest.TestCase):
    def test_repeats_at_another_moment_are_dropped(self):
        http = {
            "/api/ha/calendar?end=2026-12-03T00%3A34%3A30.636Z&entity_ids=calendar.family"
            "&start=2026-12-01T00%3A34%3A30.636Z": _ok({"n": 1}),
            "/api/ha/calendar?end=2026-12-03T00%3A35%3A30.636Z&entity_ids=calendar.family"
            "&start=2026-12-01T00%3A35%3A30.636Z": _ok({"n": 2}),
            "/api/ha/calendar?end=2026-12-03T00%3A34%3A30.636Z&entity_ids=calendar.school"
            "&start=2026-12-01T00%3A34%3A30.636Z": _ok({"n": 3}),
            "/api/mealie/tonight?date=2026-12-01": _ok({}),
        }
        kept = capture.drop_repeats(http)
        self.assertEqual([e["body"].get("n") for e in kept.values()], [1, 3, None])

    def test_the_admin_gets_are_found_in_its_sources(self):
        found = capture.admin_gets(ROOT / "frontend/admin")
        for path in ("/api/updates", "/api/problem-report/settings", "/api/setup/have",
                     "/api/pair/waiting", "/api/window/templates", "/api/tv-hub/tvs"):
            self.assertIn(path, found)
        self.assertFalse([p for p in found if "${" in p or not p.startswith("/api/")])

    def test_fill_names_every_combination(self):
        self.assertEqual(capture.fill("/api/window/rooms/{room}?template={template}",
                                      {"room": ["hall", "a b"], "template": ["bedside"]}),
                         ["/api/window/rooms/hall?template=bedside",
                          "/api/window/rooms/a%20b?template=bedside"])

    def test_the_committed_capture_holds_no_minted_secret(self):
        text = CAPTURE.read_text(encoding="utf-8")
        self.assertEqual(capture.scrub(text), text)
        self.assertEqual(capture.scrub({"token": "abc"}), {"token": "demo"})

    def test_a_screen_waits_for_its_screen_state(self):
        """The rest the server's screen tick sends lands inside the capture
        however the tick falls (Recorder.wait_for)."""
        rec = capture.Recorder()
        rec.keys["kitchen"] = {"kitchen-window"}
        rec.sockets["kitchen-window"] = [{"type": "hello"}]

        class Page:
            waits = 0

            def wait_for_timeout(self, _ms):
                Page.waits += 1
                if Page.waits == 9:  # the tick, two seconds in
                    rec.sockets["kitchen-window"].append({"type": "screensaver"})

        self.assertTrue(rec.wait_for(Page(), "kitchen", "screensaver", 16))
        self.assertEqual(Page.waits, 9)
        self.assertFalse(rec.wait_for(Page(), "hall", "screensaver", 1))

    def test_the_browser_keeps_the_demos_clock(self):
        """capture.demo_now is demo/clock.py's moment, for the Playwright image."""
        env = {"HOMEFRAME_DEMO_NOW": "2026-06-16T09:00:00-04:00",
               "HOMEFRAME_DEMO_NOW_SINCE": "1000"}
        with unittest.mock.patch.dict("os.environ", env), \
                unittest.mock.patch.object(capture.time, "time", return_value=1060.0):
            self.assertEqual(capture.demo_now().isoformat(), "2026-06-16T13:01:00+00:00")


if __name__ == "__main__":
    unittest.main()
