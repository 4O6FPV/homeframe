"""The accessibility audit's verdicts (tools/uiqa/crawl/a11y.py) and how the
gate reads them. `python3 -m unittest tools.uiqa.tests.test_a11y`."""
import json
import os
import unittest

from tools.uiqa.crawl import a11y, gate

ROOT = os.path.join(os.path.dirname(__file__), "..", "..", "..")


def stop(cls="hd-win__chip", label="Rooms", inside=True, shown=True, field=False):
    return {"cls": cls, "label": label, "inside": inside, "shown": shown, "field": field, "w": 60, "h": 60}


class Verdicts(unittest.TestCase):
    def test_nothing_found_is_nothing_failed(self):
        self.assertEqual(a11y.judge("board", None), [])
        self.assertEqual(a11y.judge("board", {"axe": [], "focus": {"stops": [stop()], "end": "body", "unreachable": []}}), [])

    def test_an_axe_violation_names_its_rule_and_where(self):
        found = a11y.judge("Find music#1", {"axe": [["button-name", "critical", 2, [["button.x", "no name"]]]]})
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("A11Y Find music#1: button-name [critical] x2: button.x (no name)"))

    def test_the_keyboard_three_ways(self):
        focus = {"stops": [stop("hd-win__tile", "Lights", inside=False), stop("hd-search__field", "Search", shown=False)],
                 "end": "body", "unreachable": [["hd-win__chip", "Garden"]]}
        found = a11y.judge("Doors#1", {"focus": focus})
        self.assertEqual([f.split(":")[1].strip().split(" ")[0] for f in found], ["Tab", "no", "not"])
        self.assertTrue(all(f.startswith("FOCUS Doors#1") for f in found))

    def test_the_walk_waits_out_a_time_field_and_goes_past_fields(self):
        # Scripted page answers: a field, the same time field three times (its parts), a button, the end.
        answers = iter([True, stop("hda-input", "Name", field=True), {"again": True}, {"again": True},
                        stop("hda-btn", "Save"), {"end": "body"}, []])

        def ev(js):
            return next(answers)

        res = a11y.audit(ev, lambda: None, past_fields=True)
        self.assertEqual([s["label"] for s in res["focus"]["stops"]], ["Name", "Save"])
        self.assertEqual(res["focus"]["end"], "body")
        # Without past_fields a field ends the walk there, and nothing is judged unreachable.
        answers = iter([True, stop("hda-input", "Name", field=True), []])
        res = a11y.audit(lambda js: next(answers), lambda: None)
        self.assertEqual((res["focus"]["end"], res["focus"]["unreachable"]), ("field", []))
        self.assertIn("again: true", a11y.FOCUS_STEP)

    def test_reduced_motion(self):
        found = a11y.judge("board", {"motion": [["hd-win__sheet", "rise", 220, False]]})
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("MOTION board: "))

    def test_the_audit_runs_on_the_top_layer(self):
        # The same top layer audit.js judges: the detail screen, else the top sheet, else the board.
        self.assertIn(".hd-detail", a11y.ROOT)
        self.assertIn(".hd-win__overlay", a11y.ROOT)
        self.assertNotIn("__ROOT__", a11y.AXE + a11y.FOCUS_STEP + a11y.FOCUS_END)

    def test_judged_at_wcag_a_and_aa(self):
        self.assertEqual(a11y.TAGS, ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])


class TheGateReadsIt(unittest.TestCase):
    def test_a_surface_audit_fails_the_board(self):
        a = {"vw": 1920, "offscreen": [], "tinyText": []}
        audit = {"axe": [["nested-interactive", "serious", 1, [["button.r", "focusable descendants"]]]]}
        fails = gate.judge("kitchen", {"surfaces": {"Find music#1": {"audit": a, "a11y": audit}}, "edges": []})
        self.assertEqual(len(fails), 1)
        self.assertTrue(fails[0].startswith("A11Y Find music#1: nested-interactive"))

    def test_no_axe_is_red_not_silent(self):
        fails = gate.judge("kitchen", {"surfaces": {}, "edges": [], "axe_missing": True})
        self.assertEqual(len(fails), 1)
        self.assertIn("axe-core not found", fails[0])

    def test_the_variants_audited(self):
        self.assertEqual(set(gate.A11Y_VARIANTS), {gate.BASE["name"], gate.EDGE["name"], gate.STAGE["name"], gate.RTL["name"],
                                                    gate.FAMILY_CALENDAR["name"], gate.FAMILY_MONTH["name"],
                                                gate.ARRANGED["name"]})
        # The family calendar (#57): its legend, toggles and side-by-side view, and its month (#81),
        # audited on the fast set.
        self.assertIn(gate.FAMILY_CALENDAR, gate.SETS["fast"]["variants"]["standalone"])
        self.assertIn(gate.FAMILY_MONTH, gate.SETS["fast"]["variants"]["standalone"])
        self.assertTrue(gate.REDUCED["reduced"])
        # The fast set audits the kitchen and the phone (their day) and the tablet's stage,
        # and runs the tablet once with reduced motion asked for.
        fast = gate.SETS["fast"]["variants"]
        self.assertIn(gate.REDUCED, fast["livingtab"])
        self.assertIn(gate.STAGE, fast["livingtab"])


    def test_every_shipped_theme_is_judged_for_contrast(self):
        with open(os.path.join(ROOT, "frontend", "src", "harness", "themes.json")) as f:
            shipped = sorted(json.load(f))
        self.assertEqual(sorted(gate.THEMES), shipped)
        self.assertEqual(gate.PHASES, ("day", "night"))


if __name__ == "__main__":
    unittest.main()
