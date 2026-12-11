#!/usr/bin/env python3
"""The agent sends the kiosk to a page on a slow link: what happens (#217).

    nav_check.py main    --cdp 127.0.0.1:9222 --marks DIR/marks.tsv [--out DIR]
    nav_check.py restart --cdp 127.0.0.1:9222 --marks DIR/marks.tsv

Runs the agent's own `KioskController` from this tree against a browser on
this machine and a stand-in server that takes its time. A Pi 3 on slow Wi-Fi
went from its dark Starting page to a light blank screen and then to its
board. Two things are held here:

The rule (agent/hadash_agent/kiosk.py `_open`). Within one server the page
that is up is navigated where it stands; from a file (the offline page, the
Starting page) and for a page that does not answer it is a new tab. `main`
checks, on the page and in the agent's log, which way each move went: a
slow board and the board's shell from a page of the server (in place), the
same from the offline page and the way back (a new tab), the code page, a
new code (only the #fragment changes), a reload, the code page to the board
as after an adoption (in place), a hung and a crashed page (a new tab), one
page left each time, and no token or code in the log.

The shell (frontend/runtime/index.html, served from this tree with a
stand-in style sheet that is slow and a stand-in app). Nothing is drawn
until the sheet has come, so what the glass shows meanwhile is the shell's
`color-scheme`. Sent in place from a file, by hand, so that Chromium keeps
no old picture: the shell as it was ("light dark") is white for as long as
the sheet takes, which is the control, and the shell as it is stays dark.
And with a light theme the page looks the same with either once it has
loaded: the same picture, byte for byte (kept in --out), and the same
colors for its controls.

`restart` is for a browser that has just been started again on its boot
page (a file): it is brought home in a new tab.

What the glass showed is not judged here: each stretch is written to --marks
(start, end, name, dark|white|any) for glass_watch.py, which watches the
compositor's output.

Stdlib and the agent's own vendored websocket client only.
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))

from hadash_agent import offline  # noqa: E402
from hadash_agent.kiosk import KioskController, ensure_kiosk_home  # noqa: E402

TOKEN = "lab-device-token"  # noqa: S105 - a stand-in, for this run only
SLOW = 6.0  # seconds the stand-in server waits before it answers for a board
SETTLE = 1.5  # for the glass to show what the page has drawn

#: The board's own shell, from this tree; its style sheet and its app are
#: stand-ins served here (`/slow.css`, `/app.js`).
SHELL = Path(__file__).resolve().parents[2] / "frontend" / "runtime" / "index.html"
SCHEME_NOW = '<meta name="color-scheme" content="dark" />'
SCHEME_BEFORE = '<meta name="color-scheme" content="light dark" />'
SHEET = "html,body{margin:0;height:100%;background:#0a1a3c;color:#e8e6df;font:28px sans-serif}div{padding:10px}"
LIGHT_SHEET = "html,body{margin:0;height:100%;background:#f4f1ea;color:#1c1b19;font:28px sans-serif}div{padding:10px}"
#: What the real app does first for a theme (core/theme.js), then something
#: to look at: text, controls, a scrollbar.
APP = """const q = new URLSearchParams(location.search);
const root = document.documentElement;
const palette = q.has('light') ? 'light' : 'dark';
root.dataset.theme = palette;
root.style.colorScheme = palette === 'light' ? 'light' : 'dark';
document.getElementById('hd-root').innerHTML =
  '<div id="what">shell ' + (q.get('n') || '') + '</div><div id="code"></div>' +
  '<input id="field" value="a field"> <select id="pick"><option>one</option></select> <button id="press">press</button>' +
  ' <input type="checkbox" checked> <input type="range"> <textarea id="area">area</textarea>' +
  '<div id="scroll" style="height:110px;width:320px;overflow:scroll"><div style="height:600px">scroll</div></div>';
"""

PAGE = """<!doctype html><meta charset="utf-8"><title>{title}</title>
<style>html,body{{margin:0;height:100%;background:{ground};color:#e8e6df;font:48px sans-serif}}
div{{padding:40px}}</style><div id="what">{title}</div><div id="code"></div>
<script>document.getElementById('code').textContent = location.hash.slice(1);</script>"""

LOOK = (
    "JSON.stringify({href: location.href, ready: document.readyState,"
    " what: (document.getElementById('what') || {}).textContent || '',"
    " code: (document.getElementById('code') || {}).textContent || '',"
    " background: getComputedStyle(document.body).backgroundColor})"
)


class Server:
    """A dark page at once, a board after `d` seconds, a code page."""

    def __init__(self) -> None:
        self.hits: list[str] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                return

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                query = parse_qs(url.query)
                owner.hits.append(url.path)
                kind = "text/html; charset=utf-8"
                if url.path == "/board":
                    time.sleep(float(query.get("d", ["0"])[0]))
                    body = PAGE.format(title="board " + query.get("n", [""])[0], ground="#0a1a3c")
                elif url.path == "/shell":
                    body = SHELL.read_text(encoding="utf-8")
                    if SCHEME_NOW not in body:
                        raise RuntimeError("the shell's color-scheme line is not the one this check knows")
                    if "before" in query:
                        body = body.replace(SCHEME_NOW, SCHEME_BEFORE)
                    sheet = f"/slow.css?d={query.get('css', ['0'])[0]}&r={len(owner.hits)}" + ("&light=1" if "light" in query else "")
                    body = body.replace('"./runtime.css"', f'"{sheet}"').replace('"./main.js"', '"/app.js"')
                elif url.path == "/slow.css":
                    time.sleep(float(query.get("d", ["0"])[0]))
                    body, kind = (LIGHT_SHEET if "light" in query else SHEET), "text/css"
                elif url.path == "/app.js":
                    body, kind = APP, "text/javascript"
                elif url.path == "/agent/code":
                    body = PAGE.format(title="code", ground="#0b0e13")
                elif url.path == "/dark":
                    body = PAGE.format(title="dark", ground="#0b0e13")
                elif url.path == "/white":
                    body = PAGE.format(title="white", ground="#ffffff")
                else:
                    self.send_error(404)
                    return
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("phase", choices=["main", "restart"])
    parser.add_argument("--cdp", default="127.0.0.1:9222", help="the browser's DevTools address")
    parser.add_argument("--marks", type=Path, help="append each stretch for glass_watch.py here")
    parser.add_argument("--out", type=Path, help="keep the light theme's two pictures here")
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

    def logged(since: int) -> str:
        return journal.getvalue()[since:]

    kiosk = KioskController(cdp_port=int(port))
    if not kiosk.is_alive():
        print(f"FAIL no browser answers DevTools at {args.cdp}")
        return 1
    server = Server()

    def look() -> dict:
        return kiosk.ask_page(LOOK) or {}

    def pages() -> list[dict]:
        return [t for t in (kiosk._targets() or []) if t.get("type") == "page"]  # noqa: SLF001

    def until(test, seconds: float) -> tuple[dict, float]:
        start = time.monotonic()
        seen: dict = {}
        while time.monotonic() - start < seconds:
            seen = look()
            if seen and test(seen):
                break
            time.sleep(0.2)
        return seen, time.monotonic() - start

    def on(prefix: str, what: str = ""):
        return lambda s: s.get("href", "").startswith(prefix) and s.get("ready") == "complete" and what in s.get("what", "")

    def mark(start: float, name: str, expect: str) -> None:
        if args.marks:
            with args.marks.open("a") as fh:
                fh.write(f"{start:.3f}\t{time.time():.3f}\t{name}\t{expect}\n")

    def put_up(url: str) -> None:
        """A page to start a stretch from, drawn and on the glass."""
        kiosk.navigate(url)
        until(on(url), 20)
        time.sleep(SETTLE)

    def send(name: str, go, landed, *, expect: str = "dark", wait: float = 40) -> dict:
        """One navigation, with the glass marked from just before it to
        after the new page has drawn. What was up meanwhile is the glass's
        to say: while a navigation is on its way, DevTools answers for the
        page that is coming, not for the one still drawn."""
        start = time.time()
        since = len(journal.getvalue())
        result = go()
        took = time.time() - start
        seen, waited = until(landed, wait)
        if not (seen and landed(seen)):
            listed = [(t.get("id", "")[:6], t.get("url", "").split("?")[0]) for t in pages()]
            print(f"     ({name}: not there after {waited:.0f} s; the page says {seen}, DevTools lists {listed})", flush=True)
        time.sleep(SETTLE)
        mark(start, name, expect)
        return {"result": result, "took": took, "seen": seen, "log": logged(since)}

    dark = f"{server.url}/dark"

    def board(n: str, d: float = SLOW) -> str:
        return f"{server.url}/board?d={d}&n={n}&token={TOKEN}"

    def shell(n: str, more: str = "", css: float = SLOW) -> str:
        """The board's shell at once, its style sheet `css` seconds later."""
        return f"{server.url}/shell?n={n}&css={css}{more}&token={TOKEN}"

    def how(run: dict) -> str:
        text = run["log"]
        for word in ("in-place", "new-page"):
            if word in text:
                return word
        return "?"

    def one_page(seconds: float = 10.0) -> int:
        """How many pages are open, once a page being closed has had time to go."""
        end = time.monotonic() + seconds
        while len(pages()) != 1 and time.monotonic() < end:
            time.sleep(0.25)
        return len(pages())

    if args.phase == "restart":
        # A browser just started: on its boot page, nowhere on the server.
        first = kiosk.current_url() or ""
        check(bool(first) and not first.startswith(server.url), "the browser is back up, on its boot page", first.split("?")[0])
        time.sleep(SETTLE)
        run = send(
            "after a restart, the boot page to the board",
            lambda: ensure_kiosk_home(kiosk, server_url=server.url, kiosk_path=f"/board?d={SLOW}&n=home", token=TOKEN),
            on(server.url + "/board", "board home"),
        )
        check(run["result"] == "sent-home" and how(run) == "new-page",
              "it is sent home in a new tab (the boot page is a file)", f"{run['result']}, {how(run)}")
        check(run["seen"].get("what", "").startswith("board home") and len(pages()) == 1, "the board is up, and it is the only page",
              f"{run['seen'].get('what')!r}, {len(pages())} page(s)")
        again = ensure_kiosk_home(kiosk, server_url=server.url, kiosk_path=f"/board?d={SLOW}&n=home", token=TOKEN)
        check(again == "home", "and it is left alone from then on", again)
        return finish(failed, journal, handler)

    import websocket  # the agent's own, vendored

    from hadash_agent.kiosk import _cdp_navigate

    def by_hand(url: str) -> bool:
        """In place whatever the rule says: Chromium keeps no old picture
        across origins, so the glass shows what the new page itself paints."""
        return _cdp_navigate(pages()[0]["webSocketDebuggerUrl"], url, origin=f"http://127.0.0.1:{port}") is None

    page = offline.OfflinePage(Path(tempfile.mkdtemp(prefix="nav-check-")))
    check(page.install(), "the agent's offline page is written")
    kiosk.local_page = page.url

    def to_offline() -> None:
        kiosk.show_local()
        until(on("file://"), 20)
        time.sleep(SETTLE)

    def went(run: dict, way: str, what: str, name: str) -> None:
        check(run["result"] is True and how(run) == way and run["seen"].get("what") == what and one_page() == 1,
              name, f"{how(run)}, {run['seen'].get('what')!r}, {len(pages())} page(s)")

    # 0. The glass's own control: a white page is seen as one.
    send("control, a white page", lambda: kiosk.navigate(f"{server.url}/white"), on(server.url + "/white"), expect="white")

    # 1. The shell before its style sheet, with no old picture kept (from a
    # file, in place, by hand). As it was: white, which is what the Pi
    # showed. As it is: dark.
    to_offline()
    run = send("control, the shell as it was, its style sheet slow", lambda: by_hand(shell("was", "&before=1")),
               on(server.url + "/shell", "shell was"), expect="white")
    check(run["seen"].get("what") == "shell was", "control: the shell as it was (light dark) loads", run["seen"].get("what"))
    to_offline()
    run = send("the shell as it is, its style sheet slow", lambda: by_hand(shell("is")), on(server.url + "/shell", "shell is"))
    check(run["seen"].get("what") == "shell is", "the shell as it is (dark) loads", run["seen"].get("what"))

    # 2. The rule, from a file: a new tab. To the shell, to a slow board,
    # and back to the offline page.
    to_offline()
    run = send("the offline page to the shell, its style sheet slow", lambda: kiosk.navigate(shell("two")), on(server.url + "/shell", "shell two"))
    went(run, "new-page", "shell two", "from the offline page (a file) the shell comes in a new tab")
    to_offline()
    run = send("the offline page to the shell as it was, its style sheet slow", lambda: kiosk.navigate(shell("old", "&before=1")),
               on(server.url + "/shell", "shell old"), expect="any")
    went(run, "new-page", "shell old", "and so does the shell as it was (the glass is said, not judged)")
    to_offline()
    run = send("the offline page to a slow board", lambda: kiosk.navigate(board("three")), on(server.url + "/board", "board three"))
    went(run, "new-page", "board three", "from the offline page a slow board comes in a new tab")
    run = send("the board to the offline page", kiosk.show_local, on("file://"))
    check(run["result"] is True and how(run) == "new-page" and run["seen"].get("href", "") == page.url and one_page() == 1,
          "the offline page goes up in a new tab", how(run))

    # 3. The rule, within the server: in place.
    put_up(dark)
    run = send("a page of the server to the shell, its style sheet slow", lambda: kiosk.navigate(shell("four")), on(server.url + "/shell", "shell four"))
    went(run, "in-place", "shell four", "from a page of the server the shell comes in place")
    put_up(dark)
    run = send("a page of the server to a slow board", lambda: kiosk.navigate(board("five")), on(server.url + "/board", "board five"))
    went(run, "in-place", "board five", "from a page of the server a slow board comes in place")
    check(run["took"] < 4, "and the agent does not wait for the server", f"navigate() took {run['took']:.1f} s")

    # 4. The code page: shown, a new code, a reload, then adopted.
    code = f"{server.url}/agent/code"
    run = send("the board to the code page", lambda: kiosk.navigate(code + "#K7P-4QX"), lambda s: s.get("code") == "K7P-4QX")
    check(run["seen"].get("code") == "K7P-4QX" and how(run) == "in-place", "the code page goes up in place, its code drawn",
          run["seen"].get("code"))
    hits = server.hits.count("/agent/code")
    run = send("a new code on the code page", lambda: kiosk.navigate(code + "#M2R-9WD"), lambda s: s.get("code") == "M2R-9WD", wait=15)
    check(run["seen"].get("code") == "M2R-9WD" and server.hits.count("/agent/code") == hits + 1 and how(run) == "in-place",
          "a new code (only the #fragment changes) is drawn: the page is loaded again",
          f"{run['seen'].get('code')!r}, {server.hits.count('/agent/code') - hits} load(s)")
    hits = server.hits.count("/agent/code")
    run = send("a reload of the code page", kiosk.reload, lambda s: server.hits.count("/agent/code") > hits and s.get("code") == "M2R-9WD", wait=15)
    check(run["result"] is True and server.hits.count("/agent/code") == hits + 1 and how(run) == "in-place" and len(pages()) == 1,
          "a reload loads the page again, once, in the same page", f"{server.hits.count('/agent/code') - hits} load(s), {how(run)}")
    run = send(
        "the code page to a slow board, as after an adoption",
        lambda: ensure_kiosk_home(kiosk, server_url=server.url, kiosk_path=f"/board?d={SLOW}&n=adopted", token=TOKEN),
        on(server.url + "/board", "board adopted"),
    )
    check(run["result"] == "sent-home" and how(run) == "in-place" and run["seen"].get("what", "").startswith("board adopted"),
          "an adopted screen leaves its code for the board in place", f"{run['result']}, {how(run)}")

    # 5. A renderer that hangs, and one that is gone.
    def to_page(method: str, params: dict) -> None:
        """One DevTools call nobody waits for."""
        try:
            sock = websocket.create_connection(pages()[0]["webSocketDebuggerUrl"], timeout=3, origin=f"http://127.0.0.1:{port}")
            sock.send(json.dumps({"id": 1, "method": method, "params": params}))
            time.sleep(0.5)
            sock.close()
        except Exception as exc:  # noqa: BLE001 - a page that dies may take the socket with it
            print(f"     ({method}: {type(exc).__name__})")

    to_page("Runtime.evaluate", {"expression": "for(;;){}"})
    time.sleep(1)
    check(kiosk.evaluate("'x'") is None, "a page is hung: it answers nothing")
    old = pages()[0]["id"]
    run = send("a hung page, replaced by a new tab", lambda: kiosk.navigate(board("unhung", 0)), on(server.url + "/board", "board unhung"),
               expect="any")
    why = [line for line in run["log"].splitlines() if "kiosk_navigate_new_page" in line]
    check(run["result"] is True and how(run) == "new-page" and "page-silent" in "".join(why),
          "the hung page is not sent anywhere: a new tab is opened", (why or ["?"])[0][-60:])
    one_page()
    now = pages()
    check(run["seen"].get("what") == "board unhung" and len(now) == 1 and now[0]["id"] != old,
          "the board is up in the new page, and the hung one is closed", f"{len(now)} page(s)")

    to_page("Page.crash", {})
    time.sleep(1.5)
    old = pages()[0]["id"] if pages() else ""
    run = send("a crashed page, replaced", lambda: kiosk.navigate(board("uncrashed", 0)), on(server.url + "/board", "board uncrashed"),
               expect="any")
    one_page()
    now = pages()
    check(run["result"] is True and how(run) == "new-page" and run["seen"].get("what") == "board uncrashed" and len(now) == 1 and now[0]["id"] != old,
          "a page whose renderer is gone is replaced by a new tab too", f"{how(run)}, {len(now)} page(s)")

    run = send("in place again, after the dead pages", lambda: kiosk.navigate(board("last", 2)), on(server.url + "/board", "board last"))
    went(run, "in-place", "board last", "in place again afterwards")

    # 6. A light theme, loaded: the shell as it was and as it is look the same.
    styles = (
        "JSON.stringify({scheme: getComputedStyle(document.documentElement).colorScheme,"
        " prefersDark: matchMedia('(prefers-color-scheme: dark)').matches,"
        " parts: ['field', 'pick', 'press', 'area', 'scroll', 'what'].map((id) => { const c = getComputedStyle(document.getElementById(id));"
        " return [id, c.color, c.backgroundColor, c.borderTopColor, c.colorScheme]; })})"
    )
    for palette, more in (("light", "&light=1"), ("dark", "")):
        seen = {}
        for name, which in (("before", "&before=1"), ("now", "")):
            kiosk.navigate(shell(f"{palette}", more + which, css=0))
            until(on(server.url + "/shell", f"shell {palette}"), 20)
            time.sleep(SETTLE)
            picture = kiosk.screenshot(quality=90) or b""
            seen[name] = (picture, kiosk.ask_page(styles))
            if args.out and picture:
                (args.out / f"{palette}-theme-shell-{name}.jpg").write_bytes(picture)
        (before, before_styles), (now, now_styles) = seen["before"], seen["now"]
        check(bool(now) and before == now, f"a {palette} theme, loaded, is the same picture with the shell as it was and as it is",
              f"{len(before)} and {len(now)} bytes")
        check(bool(now_styles) and before_styles == now_styles and now_styles.get("scheme") == palette,
              f"and its controls have the same colors, on a {palette} scheme", (now_styles or {}).get("scheme"))
    return finish(failed, journal, handler)


def finish(failed: int, journal: io.StringIO, handler: logging.Handler) -> int:
    logging.getLogger().removeHandler(handler)
    lines = journal.getvalue()
    ok = TOKEN not in lines and "K7P-4QX" not in lines and "M2R-9WD" not in lines
    failed += 0 if ok else 1
    print(f"{'ok  ' if ok else 'FAIL'} neither the token nor a code is in the log  [{len(lines.splitlines())} lines]")
    print("--- the agent's log")
    print(lines.rstrip())
    print(f"nav_check: {'all checks ok' if not failed else f'{failed} check(s) failed'}")
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
