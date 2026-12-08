"""The offline page (#134): what the wall shows, and rings, with its server down.

No JS runner here: these hold the agent's half — the page on disk, the data
file it reads, and when the kiosk is sent to it. The page's own behavior is
checked on a screen.
"""

from __future__ import annotations

import json

from hadash_agent.kiosk import ensure_kiosk_home
from hadash_agent.offline import DATA_PREFIX, OfflinePage, clean_alarms

ALARMS = {
    "revision": 7,
    "upcoming": [
        {"id": "b", "at": 1_800_000_600_000, "label": "Later", "sound": "chime",
         "rise_seconds": 60, "volume": 80, "snooze_minutes": 9},
        {"id": "a", "at": 1_800_000_000_000, "label": "Wake up", "sound": "bells"},
        {"id": "junk", "at": "soon"},
        "not an alarm",
    ],
    "ringing": [],
}


def _data(page: OfflinePage) -> dict:
    raw = page.data.read_text()
    assert raw.startswith(DATA_PREFIX)
    return json.loads(raw[len(DATA_PREFIX):].strip().rstrip(";"))


def test_the_page_and_its_data_are_put_in_the_state_dir(tmp_path) -> None:
    page = OfflinePage(tmp_path)
    assert page.install() is True
    assert "Reconnecting to Homeframe" in page.page.read_text()
    assert page.url.startswith("file:///") and page.url.endswith("/offline/index.html")
    # Loadable before the first server reply: an empty alarms block.
    assert _data(page) == {
        "alarms": {"revision": 0, "upcoming": [], "ringing": []}, "hour12": None,
    }


def test_the_alarms_block_is_written_sorted_and_cleaned(tmp_path) -> None:
    page = OfflinePage(tmp_path)
    page.install()
    assert page.update(server_url="http://192.0.2.71:8080/", kiosk_path="/panel",
                       token="tok", panel_id="bedroom", alarms=ALARMS) is True
    data = _data(page)
    assert data["serverUrl"] == "http://192.0.2.71:8080"
    assert data["boardUrl"] == "http://192.0.2.71:8080/panel?token=tok"
    assert data["panelId"] == "bedroom"
    assert [a["id"] for a in data["alarms"]["upcoming"]] == ["a", "b"]
    assert data["alarms"]["upcoming"][0] == {
        "id": "a", "at": 1_800_000_000_000, "label": "Wake up",
    }
    assert data["alarms"]["revision"] == 7
    assert "ringingSince" not in data


def test_an_unchanged_block_is_not_written_again(tmp_path) -> None:
    page = OfflinePage(tmp_path)
    page.install()
    args = {"server_url": "http://s", "kiosk_path": "/panel", "token": "t",
            "panel_id": "p", "alarms": ALARMS}
    assert page.update(**args) is True
    assert page.update(**args) is False
    # A reply without the block keeps the last one.
    assert page.update(**{**args, "alarms": None}) is False
    assert [a["id"] for a in _data(page)["alarms"]["upcoming"]] == ["a", "b"]


def test_a_ring_in_progress_is_stamped_once(tmp_path) -> None:
    now = {"t": 1_800_000_000.0}
    page = OfflinePage(tmp_path, clock=lambda: now["t"])
    page.install()
    ringing = {**ALARMS, "ringing": ["a"]}
    page.update(server_url="http://s", kiosk_path="/p", token="t", panel_id="p",
                alarms=ringing)
    assert _data(page)["ringingSince"] == 1_800_000_000_000
    now["t"] += 30
    page.update(server_url="http://s", kiosk_path="/p", token="t", panel_id="p",
                alarms=ringing)
    assert _data(page)["ringingSince"] == 1_800_000_000_000
    page.update(server_url="http://s", kiosk_path="/p", token="t", panel_id="p",
                alarms=ALARMS)
    assert "ringingSince" not in _data(page)


def test_the_data_survives_a_restart_of_the_agent(tmp_path) -> None:
    page = OfflinePage(tmp_path)
    page.install()
    page.update(server_url="http://s", kiosk_path="/panel", token="t", panel_id="p",
                alarms=ALARMS)
    again = OfflinePage(tmp_path)
    assert again.state["kioskPath"] == "/panel"
    assert again.update(server_url="http://s", kiosk_path="/panel", token="t",
                        panel_id="p", alarms=ALARMS) is False


def test_a_label_cannot_end_the_statement(tmp_path) -> None:
    # U+2028 ends a line in JavaScript; written raw, it would end the
    # assignment and the page would load no data at all.
    page = OfflinePage(tmp_path)
    page.update(server_url="http://s", kiosk_path="/p", token="t", panel_id="p",
                alarms={"upcoming": [{"id": "x", "at": 1, "label": "night\u2028light"}]})
    assert "\u2028" not in page.data.read_text()
    assert _data(page)["alarms"]["upcoming"][0]["label"] == "night\u2028light"
    assert clean_alarms("junk") == {"revision": 0, "upcoming": [], "ringing": []}


class _Kiosk:
    def __init__(self, url, committed=None):
        self.url = url
        self.committed = committed
        self.navigated: list[str] = []
        self.shown = 0

    def current_url(self):
        return self.url

    def committed_url(self):
        return self.committed

    def navigate(self, target):
        self.navigated.append(target)
        return True

    def show_local(self):
        self.shown += 1
        return True

    def prune_extra_pages(self, keep_url_prefix):
        return 0


SERVER = "http://192.0.2.71:8080"
OFFLINE = "file:///var/lib/hadash-agent/offline/index.html"
ARGS = {"server_url": SERVER, "kiosk_path": "/panel", "token": "tok", "offline_url": OFFLINE}


def test_a_blank_browser_with_the_server_down_gets_the_offline_page() -> None:
    kiosk = _Kiosk("about:blank")
    assert ensure_kiosk_home(kiosk, **ARGS, server_down=True) == "sent-offline"
    assert kiosk.shown == 1 and kiosk.navigated == []


def test_chromiums_error_page_for_our_server_gets_the_offline_page() -> None:
    kiosk = _Kiosk(f"{SERVER}/panel?token=tok", committed="chrome-error://chromewebdata/")
    assert ensure_kiosk_home(kiosk, **ARGS, server_down=True) == "sent-offline"
    # With the server answering the same page is left to the old rules.
    kiosk = _Kiosk(f"{SERVER}/panel?token=tok", committed=f"{SERVER}/panel?token=tok")
    assert ensure_kiosk_home(kiosk, **ARGS, server_down=False) == "home"
    assert kiosk.shown == 0


def test_the_offline_page_is_left_while_the_server_is_down() -> None:
    kiosk = _Kiosk(OFFLINE, committed=OFFLINE)
    assert ensure_kiosk_home(kiosk, **ARGS, server_down=True) == "offline"
    assert kiosk.shown == 0 and kiosk.navigated == []


def test_an_offline_page_that_never_loaded_is_shown_again() -> None:
    kiosk = _Kiosk(OFFLINE, committed="chrome-error://chromewebdata/")
    assert ensure_kiosk_home(kiosk, **ARGS, server_down=True) == "sent-offline"


def test_the_offline_page_is_not_home_once_the_server_answers() -> None:
    kiosk = _Kiosk(OFFLINE, committed=OFFLINE)
    assert ensure_kiosk_home(kiosk, **ARGS, server_down=False) == "sent-home"
    assert kiosk.navigated == [f"{SERVER}/panel?token=tok"]


def test_with_no_board_known_yet_the_offline_page_still_shows() -> None:
    kiosk = _Kiosk("about:blank")
    args = {**ARGS, "kiosk_path": None}
    assert ensure_kiosk_home(kiosk, **args, server_down=True) == "sent-offline"
    assert ensure_kiosk_home(kiosk, **args, server_down=False) == "unconfigured"


def test_a_kiosk_that_cannot_show_local_pages_keeps_the_old_rules() -> None:
    class Old(_Kiosk):
        show_local = None  # type: ignore[assignment]

    kiosk = Old("about:blank")
    assert ensure_kiosk_home(kiosk, **ARGS, server_down=True) == "sent-home"


def test_navigate_still_refuses_local_files_and_show_local_is_one_page() -> None:
    from hadash_agent.kiosk import KioskController

    opened = []

    def opener(url, _timeout, method="GET"):
        opened.append(url)
        return b"[]"

    kiosk = KioskController(opener=opener)
    assert kiosk.navigate("file:///etc/passwd") is False
    assert kiosk.show_local() is False, "no page registered"
    kiosk.local_page = OFFLINE
    assert kiosk.show_local() is True
    assert any("/json/new?file:///var/lib/hadash-agent/offline/index.html" in u for u in opened)


RULED = {
    **ALARMS,
    "zone": "America/Chicago",
    "covered_ms": 48 * 3_600_000,
    "rules": [
        {"id": "a", "label": "Wake up", "enabled": True, "time": "06:30", "days": [0, 1, 2, 3, 4, 9],
         "once_at": None, "skip_at": None, "sound": "bells", "sounds": ["bells", "chime"],
         "rise_seconds": 60, "volume": 80, "snooze_minutes": 9, "extra": "dropped"},
        "junk",
        {"id": 3},
    ],
}


def test_the_rules_reach_the_page_so_it_rings_past_48_hours(tmp_path) -> None:
    """#187: the page works later rings out from each alarm's rule."""
    now = {"t": 1_800_000_000.0}
    page = OfflinePage(tmp_path, clock=lambda: now["t"])
    page.update(server_url="http://s", kiosk_path="/p", token="t", panel_id="p", alarms=RULED)
    block = _data(page)["alarms"]
    assert block["zone"] == "America/Chicago" and block["covered_ms"] == 48 * 3_600_000
    assert [r["id"] for r in block["rules"]] == ["a"]
    rule = block["rules"][0]
    assert rule["days"] == [0, 1, 2, 3, 4] and "extra" not in rule and rule["sounds"] == ["bells", "chime"]
    assert block["blockAt"] == 1_800_000_000_000


def test_the_count_starts_where_the_block_changed_and_is_not_rewritten_every_report(tmp_path) -> None:
    now = {"t": 1_800_000_000.0}
    page = OfflinePage(tmp_path, clock=lambda: now["t"])
    args = {"server_url": "http://s", "kiosk_path": "/p", "token": "t", "panel_id": "p"}
    page.update(**args, alarms=RULED)
    now["t"] += 600
    assert page.update(**args, alarms=RULED) is False
    assert _data(page)["alarms"]["blockAt"] == 1_800_000_000_000
    # An hour on it is stamped again, so the page's idea of "covered" stays near the truth.
    now["t"] += 3600
    assert page.update(**args, alarms=RULED) is True
    assert _data(page)["alarms"]["blockAt"] == 1_800_004_200_000
    changed = {**RULED, "revision": 8}
    now["t"] += 60
    page.update(**args, alarms=changed)
    assert _data(page)["alarms"]["blockAt"] == 1_800_004_260_000


def test_a_block_without_rules_is_what_it_was(tmp_path) -> None:
    page = OfflinePage(tmp_path)
    page.update(server_url="http://s", kiosk_path="/p", token="t", panel_id="p", alarms=ALARMS)
    block = _data(page)["alarms"]
    assert set(block) == {"revision", "upcoming", "ringing"}
