"""Front-channel logout in a real browser (#239): what HTTP clients cannot show.

Run by scripts/oidc-providers.sh in the Playwright image, on the same network as
Homeframe and Keycloak, beside tools/ci/oidc_e2e.py, which writes
`<handoff>/ready.json` once Keycloak's client is set to front channel and then
waits for `<handoff>/done.json` (`{"failures": [...], "notes": [...]}`).

1. **Keycloak's own sign-out page.** Chromium signs in to Homeframe through
   Keycloak's login form, then signs out at Keycloak (its logout page and its
   confirm button). Keycloak's page frames Homeframe's front-channel address;
   the browser must load it (no `frame-ancestors` refusal), and the Homeframe
   session the browser had must be over, server side: its cookie, replayed
   from outside the browser, is refused.
2. **Another origin.** A page served from a made-up origin frames the same
   address. The browser must refuse to show it (`frame-ancestors`), while the
   same page's frame of its own origin loads: the control that shows a
   refusal would have been seen.

    python3 tools/ci/oidc_browser.py HANDOFF_DIR
"""

from __future__ import annotations

import functools
import http.server
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright

EVIL = "http://evil.oidc.internal:8000"


def serve_evil(frame_url: str) -> None:
    root = Path(tempfile.mkdtemp())
    (root / "self.html").write_text("<!DOCTYPE html><title>control</title><p>control")
    (root / "index.html").write_text(
        "<!DOCTYPE html><title>another site</title>"
        f'<iframe id="theirs" src="{frame_url}"></iframe>'
        '<iframe id="mine" src="/self.html"></iframe>'
    )
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    server = http.server.ThreadingHTTPServer(("0.0.0.0", 8000), handler)  # noqa: S104 - its network
    threading.Thread(target=server.serve_forever, daemon=True).start()


def main(handoff: Path) -> int:
    ready = handoff / "ready.json"
    deadline = time.monotonic() + 900
    while not ready.exists():
        if time.monotonic() > deadline:
            print("oidc-browser: nothing to check (no ready.json)")
            return 0
        time.sleep(1)
    time.sleep(0.5)
    cfg = json.loads(ready.read_text())
    hf, front = cfg["hf"], cfg["frontchannel"]
    failures: list[str] = []
    notes: list[str] = []

    def check(ok: bool, why: str) -> None:
        if not ok:
            failures.append(why)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            # --- 1. Keycloak's own sign-out page frames Homeframe -------------
            context = browser.new_context()
            page = context.new_page()
            console: list[str] = []
            page.on("console", lambda msg: console.append(msg.text))
            frames: list[int] = []
            page.on("response", lambda r: frames.append(r.status) if r.url.startswith(front) else None)

            page.goto(f"{hf}/api/auth/oidc/login")
            page.fill("#username", cfg["person"])
            page.fill("#password", cfg["password"])
            page.click("#kc-login")
            page.wait_for_url(f"{hf}/**", timeout=30_000)
            me = context.request.get(f"{hf}/api/auth/me")
            check(me.status == 200, f"Chromium is not signed in to Homeframe ({me.status})")
            signed_in = [c for c in context.cookies(hf)]
            cookie_header = "; ".join(f"{c['name']}={c['value']}" for c in signed_in)

            page.goto(f"{cfg['issuer']}/protocol/openid-connect/logout?" + urlencode(
                {"client_id": cfg["client_id"], "post_logout_redirect_uri": cfg["post_logout"]}))
            if page.locator("#kc-logout").count():
                page.click("#kc-logout")
            page.wait_for_url(cfg["post_logout"] + "*", timeout=30_000)

            check(frames == [200], f"the sign-out page loaded Homeframe's frame: {frames}")
            refused = [m for m in console if "frame-ancestors" in m or "Refused to frame" in m]
            check(not refused, f"Chromium refused the provider's frame: {refused}")
            outside = pw.request.new_context(extra_http_headers={"Cookie": cookie_header})
            after = outside.get(f"{hf}/api/auth/me")
            check(after.status != 200,
                  "the session the browser had still works after the provider's sign-out")
            outside.dispose()
            notes.append(f"Keycloak's page framed it ({len(frames)} load, HTTP {frames})")
            context.close()

            # --- 2. another origin may not frame it ---------------------------
            serve_evil(f"{front}?" + urlencode({"iss": cfg["issuer"], "sid": "any"}))
            context = browser.new_context()
            page = context.new_page()
            console = []
            page.on("console", lambda msg: console.append(msg.text))
            page.goto(f"{EVIL}/index.html")
            page.wait_for_timeout(2000)
            mine = page.frame_locator("#mine")
            control = mine.locator("p").inner_text(timeout=5000)
            check(control == "control", "the control frame of the page's own origin did not load")
            child = next((f for f in page.frames if f.url.startswith(front)
                          or f.url.startswith("chrome-error")), None)
            titled = ""
            if child is not None and not child.url.startswith("chrome-error"):
                try:
                    titled = child.title()
                except Exception:  # noqa: BLE001 - a blocked frame may not answer
                    titled = ""
            refused = [m for m in console if "frame-ancestors" in m]
            check(titled != "Signed out", "another origin's page showed Homeframe's frame")
            check(bool(refused), "Chromium did not say it refused the frame (frame-ancestors)")
            notes.append("another origin's frame refused by frame-ancestors; its control loaded")
            context.close()
        except Exception as exc:  # noqa: BLE001 - every failure is a result
            failures.append(f"{type(exc).__name__}: {str(exc)[:300]}")
        finally:
            browser.close()

    (handoff / "done.json.tmp").write_text(json.dumps({"failures": failures, "notes": notes}))
    (handoff / "done.json.tmp").rename(handoff / "done.json")
    print(f"oidc-browser: {'FAIL ' + str(failures) if failures else 'ok'}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
