"""The document a screen loads into a custom tile's sandboxed frame (#42).

Two documents, one inside the other, both with an opaque origin, and under
the inner one two workers:

- the **outer** document is this response. It holds Homeframe's relay
  (assets/relay.js) and the inner frame, and its Content-Security-Policy is
  the boundary: `sandbox allow-scripts` (an opaque origin even when the URL is
  opened by hand: no cookies, no storage, no same-origin anything),
  `default-src 'none'` (no network at all), scripts and styles by hash only
  (no eval, no inline style), and `frame-src 'none'`: a frame can always
  navigate itself, and only its *parent's* policy can stop that.
- the **inner** document is Homeframe's too: the tree's rules (assets/tree.js),
  the renderer (assets/host.js), their styles, and two scripts as inert text.
  It inherits the policy above.
- the **keeper** (assets/keeper.js) is a worker the inner document starts:
  Homeframe's code on a thread of its own. It starts the tile's worker and
  stands between it and the page: it counts and checks every message, and
  terminates a tile that floods, spins or stops answering.
- the **tile's worker** is where the tile's code runs (assets/worker.js, the
  tile API, then the tile's own script): a thread of its own, with no page,
  under the same policy (`worker-src blob:` lets exactly these two start). A
  page is what resource hints, links, forms, images and styles need, and a
  tile has none: it describes its card as a tree of plain data, and host.js
  draws it.

Nothing the tile wrote is ever parsed as HTML or run in any page.
"""

from __future__ import annotations

import base64
import hashlib
import html
from functools import lru_cache
from importlib import resources
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # Only its `js` and `css` bytes are read: this module needs nothing beyond
    # the standard library, so the sandbox's browser test (frontend/e2e/
    # custom-tiles-sandbox.spec.mjs) can build the real document with plain Python.
    from homeframe.tiles.package import TilePackage


@lru_cache(maxsize=4)
def _asset(name: str) -> str:
    return resources.files("homeframe.tiles").joinpath("assets", name).read_text("utf-8")


def _hash(script: str) -> str:
    digest = hashlib.sha256(script.encode("utf-8")).digest()
    return f"'sha256-{base64.b64encode(digest).decode()}'"


def _inline(code: str) -> str:
    """Script or style text that cannot end its own element: `</script` and
    `<!--` inside a string or a comment mean the same with the backslash."""
    # The HTML parser turns every line ending into a line feed and drops NULs;
    # done here first, so the hashes in the policy are of what it will run.
    code = code.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    return code.replace("</", "<\\/").replace("<!--", "<\\!--")


#: Everything the device itself can do, switched off for the frame by name. An
#: opaque origin inside the board's page is refused these anyway; this holds
#: also when the frame's address is opened by hand, where it is the top page.
_NO_DEVICE = (
    "accelerometer", "ambient-light-sensor", "autoplay", "bluetooth", "camera",
    "clipboard-read", "clipboard-write", "display-capture", "encrypted-media", "fullscreen",
    "gamepad", "geolocation", "gyroscope", "hid", "idle-detection", "local-fonts",
    "magnetometer", "microphone", "midi", "payment", "picture-in-picture",
    "publickey-credentials-get", "screen-wake-lock", "serial", "usb", "web-share",
    "xr-spatial-tracking",
)


def headers(policy: str) -> dict[str, str]:
    """Every header the frame's response carries, for the policy `document`
    returned. Here, not in the route, so the browser test serves the frame
    exactly as the server does."""
    return {
        "Content-Security-Policy": policy,
        # Asked for again every time, never kept: the relay, the renderer and this
        # policy are part of the page, and a fix to any of them must reach a
        # screen at its next load, not when a year-long cache entry runs out.
        # With the feature off or the tile removed, nothing is left to show.
        "Cache-Control": "private, no-cache",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Permissions-Policy": ", ".join(f"{feature}=()" for feature in _NO_DEVICE),
        # Lookups for the names in a page's links. This does not stop a
        # `<link rel="dns-prefetch">` or `preconnect` (docs/CUSTOM-TILES.md,
        # "What is not covered"); it is what a page can say.
        "X-DNS-Prefetch-Control": "off",
    }


def document(package: TilePackage) -> tuple[str, str]:
    """`(html, content_security_policy)` for one installed package."""
    tree = _inline(_asset("tree.js"))
    host = _inline(_asset("host.js"))
    relay = _inline(_asset("relay.js"))
    host_css = _inline(_asset("host.css"))
    outer_css = (
        "html,body{margin:0;height:100%;background:transparent;overflow:hidden}"
        "iframe{display:block;width:100%;height:100%;border:0;background:transparent}"
    )
    # Two scripts for two workers, each base64 in an element no browser runs:
    # whatever the tile wrote, it is not markup here. The keeper (Homeframe's:
    # the tree's rules, then keeper.js) and the tile's worker (the API, then
    # the tile's own script).
    keeper = base64.b64encode(
        (_asset("tree.js") + "\n;\n" + _asset("keeper.js")).encode("utf-8")
    ).decode("ascii")
    code = base64.b64encode(
        _asset("worker.js").encode("utf-8") + b"\n;\n" + package.js
    ).decode("ascii")
    inner = (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta http-equiv="x-dns-prefetch-control" content="off">'
        f"<style>{host_css}</style></head>"
        f'<body><div id="tile"></div>'
        f'<script id="hf-keeper" type="application/octet-stream">{keeper}</script>'
        f'<script id="hf-code" type="application/octet-stream">{code}</script>'
        f"<script>{tree}</script><script>{host}</script>"
        "</body></html>"
    )
    outer = (
        '<!doctype html><html><head><meta charset="utf-8">'
        f"<style>{outer_css}</style>"
        "</head><body>"
        f'<iframe id="hf-tile" sandbox="allow-scripts" srcdoc="{html.escape(inner, quote=True)}">'
        f"</iframe><script>{relay}</script></body></html>"
    )
    csp = "; ".join(
        (
            "default-src 'none'",
            # Homeframe's three scripts, by hash. The tile's is not among them:
            # it only ever runs in the worker.
            f"script-src {_hash(relay)} {_hash(tree)} {_hash(host)}",
            # The one thing a worker may be started from: the blob host.js makes.
            "worker-src blob:",
            # Homeframe's two style sheets, by hash: no other sheet, no style attribute.
            f"style-src {_hash(outer_css)} {_hash(host_css)}",
            "frame-src 'none'",
            "form-action 'none'",
            "base-uri 'none'",
            "webrtc 'block'",
            "sandbox allow-scripts",
        )
    )
    return outer, csp
