"""The panel's service worker (homeframe/pages/sw.js) — the board survives the server being away.

Without one, a panel that boots (power cut, kiosk restart, agent recovery)
while the server is down or unreachable gets the browser's own error page, and
stays on it until something reloads it. The runtime already caches the board
and its last states in localStorage; what was missing is the page itself.

The worker:
  - serves `/dashboards/<id>` network-first, falling back to the last shell it
    saw for that path, or to a small "waiting for the server" page that retries
    (homeframe/pages/offline.*, kept in the shell cache from install);
  - serves the hashed bundle (`/assets/*`) and fonts cache-first (immutable);
  - keeps the last picture of each camera (`/api/frigate/snapshot/<cam>`) so a
    cold board shows cameras, not black boxes, until Frigate answers.

It never touches the API, the websocket or anything that is not a GET.

Service workers need a secure context: https, or localhost — or Chromium's
`--unsafely-treat-insecure-origin-as-secure` for the kiosk until panels are on
TLS. On plain-http LAN origins the runtime simply does not register it.

Stamped with the build id, so every deploy is a new worker and the old caches
are dropped on activation.
"""

from __future__ import annotations

from homeframe.api.pages import page_html


def service_worker_source(build: str) -> str:
    safe = "".join(ch for ch in build if ch.isalnum() or ch in "-_.")[:64] or "dev"
    return page_html("sw.js").replace("__BUILD__", safe)
