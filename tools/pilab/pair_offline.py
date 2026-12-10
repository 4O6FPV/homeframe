#!/usr/bin/env python3
"""A new screen whose server cannot be reached at first, then can (#252).

    tools/pilab/pair_offline.py --cdp 127.0.0.1:9222 [--out DIR]

The agent's own adoption code from this tree (adopt.py, setup.py, kiosk.py)
against a real Chromium over DevTools and a stand-in for the server's pairing
API that is switched off and on. What a person standing at the Pi sees, in
order, each checked on the page itself:

1. server off: the agent's page, in words ("Can't reach Homeframe at ..."),
   never a blank or white page, and the agent does not claim a code is shown;
2. server on: the code, drawn, and only then "shown" told to the server;
3. server off again under the code: the code stays, with a line that says so;
4. server back: the line goes, the screen is adopted, the token delivered;
5. the browser's log lines carry neither the code nor the page's token.

It proves the path from the agent to the glass of a real browser. It does not
prove a Pi's boot (the kiosk unit starting the browser on its boot page, the
browser's DevTools port coming up late): boot-check.sh on the VM does the
boot, with a server that answers.

Prints one line a check (`ok` / `FAIL`) and exits with the number failed.
`--out` keeps a screenshot of each step.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import socket
import sys
import threading
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))

from hadash_agent import adopt, setup  # noqa: E402
from hadash_agent.kiosk import KioskController  # noqa: E402

CODE = "K7P-4QX"
TOKEN = "lab-device-token"  # noqa: S105 - a stand-in, for this run only

#: What is on the glass: which part of the page, its words, its background.
LOOK = """(() => {
  const up = [...document.querySelectorAll('main > section')].filter((s) => s.getClientRects().length);
  const text = (id) => { const el = document.getElementById(id);
    return el && el.getClientRects().length ? el.textContent.trim() : ''; };
  return JSON.stringify({
    href: location.href, ready: document.readyState,
    section: up.map((s) => s.id).join(','),
    words: (document.body ? document.body.innerText : '').trim().length,
    title: text('waitTitle'), wait: text('waitText'), code: text('codeText'), lost: text('lost'),
    background: getComputedStyle(document.documentElement).backgroundColor,
  });
})()"""


class Pairing:
    """The server's /api/pair/start and /api/pair/wait, enough of them."""

    def __init__(self) -> None:
        self.waits: list[dict] = []
        self.adopt_now = False
        self.httpd: ThreadingHTTPServer | None = None
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]

    def up(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/api/pair/start":
                    answer = {"pair_id": "lab", "secret": "lab-secret", "code": CODE, "expires_in": 600}
                else:
                    owner.waits.append(body)
                    time.sleep(1)  # the real one holds the call; this one a second
                    answer = (
                        {"status": "paired", "token": TOKEN, "panel_id": "lab"}
                        if owner.adopt_now
                        else {"status": "waiting"}
                    )
                data = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        ThreadingHTTPServer.allow_reuse_address = True
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def down(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


class NoAdvert:
    def start(self, *_a) -> None: ...
    def stop(self) -> None: ...


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cdp", default="127.0.0.1:9222", help="the browser's DevTools address")
    parser.add_argument("--out", type=Path, help="keep a screenshot of each step here")
    args = parser.parse_args()
    host, _, port = args.cdp.rpartition(":")
    if host not in ("127.0.0.1", "localhost"):
        parser.error("the agent talks to the browser on this machine only (127.0.0.1)")

    journal = io.StringIO()
    handler = logging.StreamHandler(journal)
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)

    failed = 0

    def check(ok: bool, what: str, detail: object = "") -> bool:
        nonlocal failed
        failed += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} {what}" + (f"  [{detail}]" if detail != "" else ""), flush=True)
        return ok

    kiosk = KioskController(cdp_port=int(port))
    if not kiosk.is_alive():
        print(f"FAIL no browser answers DevTools at {args.cdp}")
        return 1
    screen = adopt.Screen(kiosk)

    def look() -> dict:
        return kiosk.ask_page(LOOK) or {}

    def until(test, seconds: float) -> tuple[dict, float]:
        start = time.monotonic()
        seen: dict = {}
        while time.monotonic() - start < seconds:
            seen = look()
            if seen and test(seen):
                break
            time.sleep(0.25)
        return seen, time.monotonic() - start

    def shot(name: str) -> None:
        if args.out:
            data = kiosk.screenshot(quality=85)
            if data:
                args.out.mkdir(parents=True, exist_ok=True)
                (args.out / f"{name}.jpg").write_bytes(data)

    def dark(seen: dict) -> bool:
        # rgb(11, 14, 19): the page's own; anything light is the white page.
        numbers = [int(n) for n in "".join(c if c.isdigit() else " " for c in seen.get("background", "")).split()[:3]]
        return len(numbers) == 3 and max(numbers) < 60

    # The agent as a screen runs it, only less patient between tries.
    adopt.RETRY_SECONDS = 3
    server = Pairing()
    address = f"127.0.0.1:{server.port}"
    state = setup.SetupState()
    page = setup.serve(state)
    stopping = threading.Event()
    result: dict = {}

    def run() -> None:
        result["delivered"] = setup.adopt_configured(
            f"http://{address}",
            state=state,
            show=screen.show,
            notify=lambda _line: None,
            stop=stopping.is_set,
            adoption=partial(
                adopt.Adoption, rendered=screen.rendered, advertiser=NoAdvert(), name="pilab"
            ),
        )

    agent = threading.Thread(target=run, daemon=True)
    started = time.monotonic()
    agent.start()
    try:
        # 1. The server is not there.
        seen, took = until(lambda s: s.get("section") == "waiting" and "Can't reach" in s.get("title", ""), 15)
        check(
            seen.get("section") == "waiting" and seen.get("title") == f"Can't reach Homeframe at {address}",
            "server off: the screen says it cannot reach Homeframe, and where",
            f"{seen.get('title')!r} after {took:.1f} s",
        )
        check("Check this screen's network." in seen.get("wait", ""), "and what to check", seen.get("wait"))
        check(seen.get("href", "").startswith("http://127.0.0.1:") and seen.get("words", 0) > 20 and dark(seen),
              "the page is the agent's own, has words, and is dark (not a blank white page)",
              f"{seen.get('words')} characters, {seen.get('background')}")
        check(screen.rendered(CODE, 0) is False, "no code is claimed while there is none")
        check(not server.waits, "nothing was told to the server")
        shot("1-server-off")

        # 2. The server answers.
        server.up()
        seen, took = until(lambda s: s.get("code") == CODE, 30)
        check(seen.get("section") == "code" and seen.get("code") == CODE,
              "server on: the code is on the screen, by itself", f"after {took:.1f} s")
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not any(w.get("shown") for w in server.waits):
            time.sleep(0.25)
        check(any(w.get("shown") is True for w in server.waits), "the server is told the code is shown",
              [w.get("shown") for w in server.waits][:6])
        check(screen.rendered(CODE, 0) is True, "and the page says so itself")
        check(look().get("lost") == "", "no 'can't reach' line while the server answers")
        shot("2-code")

        # 3. The server goes away under the code.
        server.down()
        seen, took = until(lambda s: bool(s.get("lost")), 30)
        check(seen.get("code") == CODE and seen.get("lost", "").startswith(f"Can't reach Homeframe at {address}"),
              "server off again: the code stays, with a line that says the server is not answering",
              f"{seen.get('lost')!r} after {took:.1f} s")
        shot("3-code-server-lost")

        # 4. Back, and adopted.
        server.adopt_now = True
        server.up()
        agent.join(40)
        delivered = result.get("delivered") or {}
        check(not agent.is_alive() and delivered.get("device_token") == TOKEN,
              "server back: the screen is adopted and keeps what it was handed",
              f"{time.monotonic() - started:.0f} s in all")
    finally:
        stopping.set()
        server.down()
        page.shutdown()
        logging.getLogger().removeHandler(handler)

    # 5. What the journal would hold.
    lines = journal.getvalue()
    check("kiosk_navigated" in lines and "adopt_code_shown" in lines, "the agent logged what it did",
          f"{len(lines.splitlines())} lines")
    check(CODE not in lines and state.token not in lines and TOKEN not in lines,
          "neither the code, the page's token nor the device token is in the log")
    print(f"pair_offline: {'all checks ok' if not failed else f'{failed} check(s) failed'}")
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
