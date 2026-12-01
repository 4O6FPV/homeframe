"""The TV's demo house (tools/demo/app_house.py) from the web demo's own capture."""

import json
import unittest
from pathlib import Path

from tools.demo import app_house

ROOT = Path(__file__).resolve().parents[3]
CAPTURE = ROOT / "frontend/demo/fixtures/capture.json"
SAMPLES = ROOT / "backend/homeframe/pictures/samples"


class AppHouseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.capture = json.loads(CAPTURE.read_text(encoding="utf-8"))
        cls.house = app_house.build(cls.capture)

    def test_the_house_is_the_captured_one(self):
        states = self.house["states"]
        # what the web demo's screens were sent, state for state
        for frames in self.capture["sockets"].values():
            for frame in frames:
                if frame.get("type") == "states":
                    for entity_id, state in frame["states"].items():
                        self.assertEqual(states[entity_id]["s"], state["state"], entity_id)
        self.assertEqual(self.house["captured_at"], self.capture["captured_at"])
        self.assertTrue(self.house["events"])
        self.assertTrue(self.house["forecast"]["daily"] and self.house["forecast"]["hourly"])

    def test_every_entity_the_tv_config_names_is_in_the_house(self):
        config = self.house["bundle"]["config"]
        entities = config["entities"]
        named = [config["weather_entity"], config["climate_entity"], config["music_player"],
                 *config["calendars"], *config["quick_controls"], *config["room_lights"],
                 *config["music_players"], *entities["people"], entities["front_lock"],
                 entities["garage_door"], *entities["door_sensors"], *entities["timers"],
                 entities["plex_new"]]
        missing = [e for e in named if e and e not in self.house["states"]]
        self.assertEqual(missing, [])
        # the living room's own, as a new TV there gets them (backend tv/defaults.py)
        self.assertTrue(all(e.startswith("light.living_room") for e in config["room_lights"]))
        self.assertEqual(config["ha_transport"], "proxy")

    def test_pictures_and_art_are_all_there(self):
        for name in self.house["pictures"]:
            self.assertTrue((SAMPLES / name).exists(), name)
        art = self.house["plex"]["art"]
        sensor = self.house["states"][app_house.PLEX_SENSOR]["a"]
        rows = self.house["plex"]["rows"]
        posters = [i["poster"] for i in sensor["items"]] + [
            i["poster"] for row in rows.values() for i in row]
        for poster in posters:
            self.assertIn(poster.split("/")[3], art, poster)
        for item in sensor["items"]:
            self.assertIn(item["rating_key"], self.house["plex"]["details"])
        covers = self.house["music"]["covers"]
        for playlist in self.house["music"]["playlists"]:
            self.assertIn(playlist["image"].rsplit("/", 1)[1], covers)

    def test_nothing_points_off_the_device(self):
        text = json.dumps(self.house)
        self.assertNotIn("http://", text)
        self.assertNotIn("https://", text)


if __name__ == "__main__":
    unittest.main()
