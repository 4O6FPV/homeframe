"""Network-drop drill on a real panel: what the glass says while it cannot hear
the server, and how long it takes to come back.

  python3 -m tools.uiqa.drill --port 19222 [--match /dashboards/] [--offline 30] [--after 30]

The page's own network is cut over DevTools: `Network.emulateNetworkConditions`
offline for its requests, and, because that emulation leaves an open WebSocket
alone (tried on the desk, 2026-11-30: the socket never noticed), the page's
WebSocket is cut too: frames it sends are dropped and new sockets fail, which
is what a dead Wi-Fi looks like from the page (the pong never comes). Nothing
on the device is changed, and both are lifted however the run ends. A recorder samples the connection pill, the URL and the glass
every 250 ms; `judge` turns the timeline into a verdict against the product's
promise (docs/UI-STANDARDS.md ERR-4, the resilience drills of 2026-11-30):

- a quiet "Reconnecting…" within QUIET_BUDGET_S of the socket going down, never
  a browser error page, never a blank white glass, never a reload;
- one wording at a time: the pill does not flip between two texts while it
  retries;
- back (connected, pill gone) within RECOVER_BUDGET_S of the network.

On demand (it needs a live panel and its server), never in the fast gate;
`judge` is unit-tested (tools/uiqa/tests/test_drill.py).
"""
from __future__ import annotations

import argparse
import json
import sys
import time

QUIET_BUDGET_S = 6.5
RECOVER_BUDGET_S = 8.0
MAX_WORDINGS = 2  # the quiet line, then the full one; a third is a flip

CUT = r"""(() => {
  const P = WebSocket.prototype;
  if (!window.__drillWs) {
    window.__drillWs = { send: P.send, Real: window.WebSocket };
    P.send = function (data) { if (window.__drillCut) return; return window.__drillWs.send.call(this, data); };
    const Real = window.WebSocket;
    const Fake = function (url, protocols) {
      if (!window.__drillCut) return new Real(url, protocols);
      const dead = { readyState: 3, send() {}, close() {} };
      setTimeout(() => { dead.onerror?.({}); dead.onclose?.({ code: 1006 }); }, 50);
      return dead;
    };
    Fake.prototype = Real.prototype;
    Object.assign(Fake, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
    window.WebSocket = Fake;
  }
  window.__drillCut = true;
  return 'cut';
})()"""

RESTORE = r"""(() => { window.__drillCut = false; return 'restored'; })()"""

RECORDER = r"""(() => {
  if (window.__drill) clearInterval(window.__drill.timer);
  const tl = [];
  const marker = Math.random().toString(36).slice(2);
  const sample = () => {
    const s = document.querySelector('.hd-status');
    const body = document.body;
    const bg = body ? getComputedStyle(body).backgroundColor : '';
    tl.push([Date.now(), {
      href: location.href, pill: s && !s.hidden ? (s.textContent || '') : '',
      state: s?.dataset.state || '', level: s?.dataset.level || '',
      white: bg === 'rgb(255, 255, 255)' && (body?.innerText || '').trim() === '',
    }]);
    if (tl.length > 4000) tl.splice(0, 1000);
  };
  window.__drill = { tl, marker, timer: setInterval(sample, 250) };
  sample();
  return marker;
})()"""


def judge(timeline: list, offline_at: float, online_at: float, marker_kept: bool = True) -> dict:
    """The verdict on one drill. `timeline`: [[epoch_ms, sample], ...];
    `offline_at`/`online_at`: epoch seconds the network was cut and restored."""
    problems: list[str] = []
    rows = [(t / 1000.0, s) for t, s in timeline]
    if not marker_kept:
        problems.append("the page reloaded during the drill")
    for t, s in rows:
        href = s.get("href", "")
        if href.startswith(("chrome-error:", "about:")):
            problems.append(f"browser error page at +{t - offline_at:.1f}s: {href}")
            break
    if any(s.get("white") for _, s in rows):
        problems.append("a blank white glass")
    down = next((t for t, s in rows if t >= offline_at and s.get("state") not in ("connected", "")), None)
    quiet = next((t for t, s in rows if down is not None and t >= down and s.get("pill")), None)
    outage = online_at - offline_at
    if down is None and outage >= QUIET_BUDGET_S:
        problems.append("the socket never noticed the network was gone")
    if (down is not None and online_at - down >= QUIET_BUDGET_S
            and (quiet is None or quiet - down > QUIET_BUDGET_S)):
        problems.append(f"no Reconnecting pill within {QUIET_BUDGET_S}s of the socket going down")
    wordings: list[str] = []
    for _, s in rows:
        pill = s.get("pill")
        if pill and (not wordings or wordings[-1] != pill):
            wordings.append(pill)
    if len(wordings) > MAX_WORDINGS:
        problems.append(f"the pill changed its wording {len(wordings)} times: {wordings[:6]}")
    back = next((t for t, s in rows if t >= online_at and s.get("state") == "connected" and not s.get("pill")), None)
    if back is None:
        problems.append("never came back")
    elif back - online_at > RECOVER_BUDGET_S:
        problems.append(f"back {back - online_at:.1f}s after the network (budget {RECOVER_BUDGET_S}s)")
    return {
        "verdict": "fail" if problems else "pass",
        "problems": problems,
        "socket_down_after_s": None if down is None else round(down - offline_at, 2),
        "pill_after_down_s": None if (quiet is None or down is None) else round(quiet - down, 2),
        "recovered_after_online_s": None if back is None else round(back - online_at, 2),
        "wordings": wordings,
    }


def main(argv: list[str] | None = None) -> int:
    from tools.uiqa import cdp

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--match", default="/dashboards/")
    ap.add_argument("--offline", type=float, default=30.0)
    ap.add_argument("--after", type=float, default=30.0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    page = cdp.pick(cdp.pages(args.host, args.port), args.match)
    conn = cdp.Conn(page["webSocketDebuggerUrl"], args.host, args.port)
    marker = conn.evaluate(RECORDER)
    conn.call("Network.enable")
    offline_at = time.time()
    try:
        conn.call("Network.emulateNetworkConditions", {
            "offline": True, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
        conn.evaluate(CUT)
        time.sleep(args.offline)
    finally:
        conn.evaluate(RESTORE)
        conn.call("Network.emulateNetworkConditions", {
            "offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
        online_at = time.time()
    time.sleep(args.after)
    kept = conn.evaluate("window.__drill ? window.__drill.marker : null") == marker
    timeline = conn.evaluate("window.__drill ? window.__drill.tl : []") if kept else []
    conn.evaluate("window.__drill && clearInterval(window.__drill.timer), delete window.__drill, 0")
    conn.call("Network.disable")
    conn.close()
    result = judge(timeline, offline_at, online_at, marker_kept=kept)
    result["offline_s"] = round(online_at - offline_at, 1)
    print(json.dumps(result, indent=1))
    if args.out:
        with open(args.out, "w") as f:
            json.dump({"result": result, "timeline": timeline, "offline_at": offline_at,
                       "online_at": online_at}, f)
    return 1 if result["verdict"] == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
