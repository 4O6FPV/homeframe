"""Outage checks (#134): what a wall shows when its server or the house's Home
Assistant goes away, and how it comes back. Against a real Homeframe, the demo
image (deploy/Dockerfile `--target demo`) started with its outage control
(demo/run.py `HOMEFRAME_DEMO_CONTROL_PORT`), which stops and starts the real
server process and the demo house's Home Assistant; nothing is faked in the
page.

  python3 -m tools.uiqa.crawl.outage OUT --server http://127.0.0.1:8080 --control http://127.0.0.1:8125

scripts/uiqa-outage.sh runs it on the CI runner (`step outage` in ci.sh).

The page is reached as `http://homeframe.lan:<port>` (mapped to the server by
the browser's resolver), not 127.0.0.1: a LAN address is not a secure context,
so the page has no service worker, as on a wall that talks plain HTTP to a
server in the house. The checks (each failure printed as `OUT-<n>: ...`):

  OUT-1  Server stopped. The bedside screen, with an alarm a minute or so
         ahead, loses its server (the process killed). Within QUIET_S the pill
         says "Reconnecting…" (never a browser error page, never blank glass,
         never a reload); the clock keeps time across a minute; the alarm rings
         at its time with the server still down (the page's own ring,
         frontend core/alarms.js localRings); Dismiss silences it there.
  OUT-2  Server back. The server started again (it rings the alarm late on
         start, alarms/service.py): the page is connected and the pill gone
         within BACK_S, the Dismiss pressed while it was away reaches the server
         (the alarm no longer rings there) and the page does not ring it again.
  OUT-3  Home Assistant away, the server up: within HA_S the pill says Home
         Assistant isn't answering, the page stays connected to its server (no
         reconnect loop, no reload), and once Home Assistant is back the pill
         is gone within HA_BACK_S. A reload of the page in the middle of it
         brings the notice back within RELOAD_S. (A tap with Home Assistant away is refused
         at once with the reason by the server, ha/service.py OFFLINE_WORDS.)

Exit 1 on any OUT line. Writes OUT/outage.json, its timeline and screenshots.
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import sys
import time
import urllib.request
from urllib.parse import urlsplit

QUIET_S = 8.0
BACK_S = 60.0
HA_S = 45.0
HA_BACK_S = 60.0
# After a reload with Home Assistant still away: the page connects and says so.
RELOAD_S = 15.0
# The page rings by itself LOCAL_RING_GRACE_MS after the time, on a 5 s tick.
RING_LATE_S = 40.0
PANEL = "bedroom"
# The demo house's zone (its Home Assistant's, backend/tests/doubles/mock_ha.py).
HOUSE_ZONE = "America/New_York"
HOST = "homeframe.lan"
DEMO_USER = "demo"
DEMO_PASSWORD = "homeframe-demo"  # noqa: S105 - the demo's public account (demo/seed.py)

SAMPLE = r"""(() => {
  const s = document.querySelector('.hd-status');
  const body = document.body;
  return {
    href: location.href,
    pill: s && !s.hidden ? (s.textContent || '') : '',
    state: s?.dataset.state || '',
    ring: Boolean(document.querySelector('.hd-alarm-ring')),
    text: (body?.innerText || '').slice(0, 4000),
    error: Boolean(document.querySelector('#main-frame-error, .neterror, body.neterror')),
    blank: !body || (body.innerText || '').trim() === '',
    marker: window.__outageMarker || '',
  };
})()"""


class Admin:
    """The demo's admin account over plain HTTP (stdlib: it runs in the Playwright image)."""

    def __init__(self, server: str):
        self.server = server.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""

    def call(self, method: str, path: str, body: dict | None = None, timeout: float = 10) -> tuple[int, object]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.server + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.csrf:
            req.add_header("X-CSRF-Token", self.csrf)
        try:
            with self.opener.open(req, timeout=timeout) as resp:  # noqa: S310 - the test's own server
                raw = resp.read()
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw)
            except ValueError:
                return error.code, raw.decode(errors="replace")

    def sign_in(self) -> None:
        status, body = self.call("POST", "/api/auth/login", {"username": DEMO_USER, "password": DEMO_PASSWORD})
        if status != 200 or not isinstance(body, dict):
            raise RuntimeError(f"sign-in refused: {status} {body}")
        self.csrf = body.get("csrf_token", "")


def control(base: str, verb: str, method: str = "POST") -> str:
    req = urllib.request.Request(base.rstrip("/") + "/" + verb, data=b"" if method == "POST" else None, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - loopback control
        return resp.read().decode()


def wait_up(server: str, timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(server.rstrip("/") + "/healthz", timeout=2):  # noqa: S310
                return True
        except urllib.error.HTTPError:
            return True
        except OSError:
            time.sleep(0.5)
    return False


def next_minute_epoch_ms(now_s: float, lead_s: float = 45.0) -> int:
    """The first whole minute at least `lead_s` ahead, in epoch ms."""
    at = (int(now_s + lead_s) // 60 + 1) * 60
    return at * 1000


def clock_texts(epoch_s: float, zone: str) -> set[str]:
    """How a clock may print that minute: 12- or 24-hour, in the house's zone."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    t = datetime.fromtimestamp(epoch_s, ZoneInfo(zone))
    return {f"{t.hour % 12 or 12}:{t.minute:02d}", f"{t.hour:02d}:{t.minute:02d}", f"{t.hour}:{t.minute:02d}"}


def judge_offline(timeline: list, stopped_at: float, marker: str) -> list[str]:
    """The pill and the glass while the server is away: [(epoch_s, sample), ...]."""
    fails = []
    after = [(t, s) for t, s in timeline if t >= stopped_at]
    quiet = next((t for t, s in after if "Reconnecting" in s["pill"] or "Offline" in s["pill"]), None)
    if quiet is None or quiet - stopped_at > QUIET_S:
        fails.append(f"no \"Reconnecting…\" within {QUIET_S:.0f} s of the server stopping"
                     + (f" (took {quiet - stopped_at:.1f} s)" if quiet else ""))
    if any(s["error"] for _, s in after):
        fails.append("a browser error page was shown")
    if any(s["blank"] for _, s in after):
        fails.append("the glass went blank")
    if any(s["marker"] != marker for _, s in after):
        fails.append("the page reloaded while the server was away")
    wordings = []
    for _, s in after:
        if s["pill"] and (not wordings or wordings[-1] != s["pill"]):
            wordings.append(s["pill"])
    flips = sum(1 for a, b in zip(wordings, wordings[1:]) if a.split("·")[0] != b.split("·")[0]
                and not ("Reconnecting" in a and ("Reconnecting" in b or "Offline" in b)))
    if flips:
        fails.append(f"the pill flipped wording: {wordings}")
    return fails


class Glass:
    def __init__(self, pw, server: str, out: str, zone: str):
        port = urlsplit(server).port or 80
        self.base = f"http://{HOST}:{port}"
        self.out = out
        self.browser = pw.chromium.launch(args=[
            f"--host-resolver-rules=MAP {HOST} 127.0.0.1",
            "--autoplay-policy=no-user-gesture-required",
        ])
        # In the house's zone, as a screen in the house is: the clock is read off the glass.
        self.ctx = self.browser.new_context(viewport={"width": 1024, "height": 600}, timezone_id=zone)
        self.page = self.ctx.new_page()
        self.timeline: list = []
        # What the page asked of the alarms API and what came back: the evidence when
        # an offline press does not land.
        self.answers: list = []
        self.page.on("response", self._answer)
        self.page.on("requestfailed", lambda r: self._failed(r))

    def _answer(self, response) -> None:
        if "/api/alarms" in response.url and response.request.method == "POST":
            self.answers.append((time.time(), response.request.method, response.url.split("/api/")[-1],
                                 response.status))

    def _failed(self, request) -> None:
        if "/api/alarms" in request.url:
            self.answers.append((time.time(), request.method, request.url.split("/api/")[-1], "failed"))

    def ev(self, js):
        return self.page.evaluate(js)

    def sample(self) -> dict:
        try:
            s = self.ev(SAMPLE)
        except Exception as error:  # noqa: BLE001 - a navigation in flight
            s = {"href": "", "pill": "", "state": "", "ring": False, "text": "", "error": False,
                 "blank": False, "marker": "?", "why": str(error)[:120]}
        self.timeline.append((time.time(), s))
        return s

    def watch(self, seconds: float, until=None, every: float = 0.25) -> dict | None:
        end = time.time() + seconds
        while time.time() < end:
            s = self.sample()
            if until and until(s):
                return s
            self.page.wait_for_timeout(every * 1000)
        return None

    def shot(self, name: str) -> None:
        try:
            self.page.screenshot(path=os.path.join(self.out, f"{name}.png"))
        except Exception:  # noqa: BLE001 - a picture is a nice-to-have
            pass

    def close(self):
        self.browser.close()


def run(server: str, control_url: str, out: str, log=print) -> dict:
    from playwright.sync_api import sync_playwright

    fails: list[str] = []
    report: dict = {"checks": {}}
    tokens = json.loads(control(control_url, "tokens", "GET"))
    token = tokens.get(PANEL)
    if not token:
        return {"fails": [f"OUT-0: the demo has no {PANEL} screen token"], "checks": {}}
    admin = Admin(server)
    admin.sign_in()

    with sync_playwright() as pw:
        zone = HOUSE_ZONE
        glass = Glass(pw, server, out, zone)
        try:
            glass.page.goto(f"{glass.base}/panel?token={token}")
            ok = glass.watch(30, until=lambda s: "/dashboards/" in s["href"] and s["state"] == "connected")
            if not ok:
                fails.append("OUT-0: the bedside screen never connected")
                return {"fails": fails, "checks": report["checks"]}
            marker = glass.ev("window.__outageMarker = Math.random().toString(36).slice(2)")
            glass.shot("0-connected")

            # ---- OUT-1: an alarm a minute or so ahead, then the server stopped.
            at_ms = next_minute_epoch_ms(time.time())
            from datetime import datetime
            from zoneinfo import ZoneInfo
            local = datetime.fromtimestamp(at_ms / 1000, ZoneInfo(zone))
            status, body = admin.call("POST", "/api/alarms", {
                "label": "Outage check", "time": f"{local.hour:02d}:{local.minute:02d}", "days": [],
                "panels": [PANEL], "skip_when_away": False, "rise_seconds": 0,
            })
            if status not in (200, 201) or not isinstance(body, dict):
                fails.append(f"OUT-1: could not set the alarm: {status} {body}")
                return {"fails": fails, "checks": report["checks"]}
            made = next((a for a in body.get("alarms", []) if a.get("label") == "Outage check"), None)
            entry = next((u for u in body.get("upcoming", []) if made and u.get("alarm_id") == made["id"]), None)
            if not entry:
                fails.append(f"OUT-1: the new alarm is not upcoming: {body.get('upcoming')}")
                return {"fails": fails, "checks": report["checks"]}
            at_s = entry["at"] / 1000
            if not 20 <= at_s - time.time() <= 180:
                fails.append(f"OUT-1: the alarm is due in {at_s - time.time():.0f} s, not about a minute "
                             f"(the house's zone is not {zone}?)")
                return {"fails": fails, "checks": report["checks"]}
            # The page has heard it (kept for a reload, alarm-ring.js LAST_KEY).
            heard = None
            for _ in range(40):
                heard = glass.ev(f"localStorage.getItem('hadash.alarms.last.{PANEL}') || ''")
                if made["id"] in heard:
                    break
                glass.page.wait_for_timeout(250)
            if made["id"] not in (heard or ""):
                fails.append("OUT-1: the page never heard of the new alarm")
            stopped_at = time.time()
            control(control_url, "server/stop")
            log(f"outage: server stopped; alarm due in {at_s - time.time():.0f} s")
            glass.watch(max(QUIET_S + 2, 12))
            glass.shot("1-reconnecting")
            # The clock keeps time: wait for the alarm's minute and look for it on the glass.
            seen_minute = glass.watch(max(0.0, at_s - time.time()) + RING_LATE_S,
                                      until=lambda s: s["ring"])
            ring_at = glass.timeline[-1][0] if seen_minute else None
            minute_texts = clock_texts(at_s, zone)
            if not any(any(m in s["text"] for m in minute_texts) for t, s in glass.timeline if t >= at_s):
                fails.append(f"OUT-1: the clock did not show {sorted(minute_texts)[0]} with the server away")
            fails += [f"OUT-1: {f}" for f in judge_offline(glass.timeline, stopped_at, marker)]
            if not ring_at:
                fails.append(f"OUT-1: the alarm did not ring within {RING_LATE_S:.0f} s of its time with the server down")
            else:
                glass.shot("1-ringing")
                report["checks"]["ring_late_s"] = round(ring_at - at_s, 1)
                glass.page.click(".hd-alarm-ring [data-action='dismiss']")
                gone = glass.watch(3, until=lambda s: not s["ring"])
                if not gone:
                    fails.append("OUT-1: Dismiss did not silence the ring with the server away")

            # ---- OUT-2: the server back.
            started_at = time.time()
            control(control_url, "server/start")
            if not wait_up(server, 90):
                fails.append("OUT-2: the server did not start again")
            back = glass.watch(BACK_S + 30, until=lambda s: s["state"] == "connected" and not s["pill"])
            if not back:
                fails.append(f"OUT-2: not connected with the pill gone within {BACK_S:.0f} s of the server")
            else:
                report["checks"]["back_after_start_s"] = round(time.time() - started_at, 1)
                glass.shot("2-back")
            if ring_at:
                still = None
                admin.sign_in()
                for _ in range(20):
                    status, state = admin.call("GET", "/api/alarms")
                    still = [r for r in (state or {}).get("ringing", []) if r.get("alarm_id") == made["id"]]
                    if status == 200 and not still:
                        break
                    glass.page.wait_for_timeout(500)
                if still:
                    sent = [(round(t - started_at, 1), path, status) for t, _m, path, status in glass.answers]
                    fails.append("OUT-2: the Dismiss pressed offline never reached the server (it still rings); "
                                 f"the page's alarm requests since the start: {sent[-6:]}")
                if glass.watch(6, until=lambda s: s["ring"]):
                    fails.append("OUT-2: the page rang the dismissed alarm again on reconnect")
            if made:
                admin.call("DELETE", f"/api/alarms/{made['id']}")

            # ---- OUT-3: Home Assistant away, the server up.
            control(control_url, "ha/stop")
            ha_at = time.time()
            said = glass.watch(HA_S, until=lambda s: "Home Assistant" in s["pill"])
            if not said:
                fails.append(f"OUT-3: nothing said Home Assistant is away within {HA_S:.0f} s")
            else:
                report["checks"]["ha_said_s"] = round(time.time() - ha_at, 1)
                glass.shot("3-ha-away")
            during = [s for t, s in glass.timeline if t >= ha_at]
            if any(s["marker"] != marker for s in during):
                fails.append("OUT-3: the page reloaded with Home Assistant away")
            if any(s["state"] and s["state"] != "connected" for s in during):
                fails.append("OUT-3: the page lost its server with only Home Assistant away")
            if said:
                # The outage in progress, across the page's own reload: the
                # notice must come back at once, not after the wait again.
                glass.page.reload()
                again = glass.watch(RELOAD_S, until=lambda s: "Home Assistant" in s["pill"])
                if not again:
                    fails.append(f"OUT-3: after a reload the Home Assistant notice did not return within {RELOAD_S:.0f} s")
                else:
                    report["checks"]["ha_said_after_reload_s"] = round(time.time() - ha_at, 1)
                marker = glass.ev("window.__outageMarker = Math.random().toString(36).slice(2)")
            control(control_url, "ha/start")
            ha_back = time.time()
            if not glass.watch(HA_BACK_S, until=lambda s: s["state"] == "connected" and "Home Assistant" not in s["pill"]):
                fails.append(f"OUT-3: the Home Assistant notice did not clear within {HA_BACK_S:.0f} s of it coming back")
            else:
                report["checks"]["ha_back_s"] = round(time.time() - ha_back, 1)
        finally:
            with open(os.path.join(out, "timeline.json"), "w") as fh:
                json.dump([[t, {k: v for k, v in s.items() if k != "text"}] for t, s in glass.timeline], fh)
            with open(os.path.join(out, "alarm-requests.json"), "w") as fh:
                json.dump(glass.answers, fh, indent=1)
            glass.close()
    return {"fails": fails, "checks": report["checks"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out")
    ap.add_argument("--server", default="http://127.0.0.1:8080")
    ap.add_argument("--control", default="http://127.0.0.1:8125")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    result = run(args.server, args.control, args.out)
    with open(os.path.join(args.out, "outage.json"), "w") as fh:
        json.dump(result, fh, indent=2)
    for fail in result["fails"]:
        print(fail if fail.startswith("OUT-") else f"OUT: {fail}")
    print(f"outage: {len(result['fails'])} failure(s); {json.dumps(result['checks'])}")
    return 1 if result["fails"] else 0


if __name__ == "__main__":
    sys.exit(main())
