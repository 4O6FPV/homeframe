"""What the kiosk's browser actually accelerates, asked of the browser itself.

The top tier (the server's `max`, provision/hardware.py) is for a machine that
can play video on its own screen, and "is an x86 PC" does not say that: a PC
whose VA-API driver is missing decodes 1080p on the CPU and drops frames. So
the agent reports what chrome://gpu would show, read over the same local
DevTools port the paint probe uses:

- `gpu_compositing` and `video_decode`: the browser's own feature status
  ("enabled" is chrome://gpu's "Hardware accelerated").
- `video_decode_profiles`: the codecs the GPU's decoder really offered
  ("h264", "vp9", "hevc", "av1"). The status alone can say "enabled" while
  VA-API failed to start; an empty profile list is that case.
  Some browsers leave that list empty although their decoder works (seen on
  a Chromium 156 with an AMD GPU, where every codec then played on the GPU):
  the page is asked as well, with the web's own `mediaCapabilities`, which
  codecs it decodes power-efficiently, which is the GPU's decoder. A browser
  with no working decoder answers "not power efficient" there too.
- `cpu_cores`: the logical processors the kernel schedules on.

Everything is a measured fact or absent. Nothing here decides a tier: the
server does, from these (ENDPOINT-CONTRACT.md).
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
from collections.abc import Callable
from typing import Any

from hadash_agent.logging import get_logger

log = get_logger(__name__)

#: The codec families worth naming, in the order they are reported.
_CODECS = ("h264", "hevc", "vp9", "av1", "vp8")
_STATUS = re.compile(r"^[a-z0-9_]{1,48}$")


def cpu_cores() -> int | None:
    """Logical processors this process may run on (never zero)."""
    try:
        return len(os.sched_getaffinity(0)) or None
    except (AttributeError, OSError):
        return os.cpu_count() or None


def _status(value: Any) -> str | None:
    return value if isinstance(value, str) and _STATUS.match(value) else None


def _profiles(decoding: Any) -> list[str]:
    """Codec families from `gpu.videoDecoding` (profile names such as
    "h264 main", "vp9 profile0", "hevc main 10"), each once."""
    found: set[str] = set()
    for entry in decoding if isinstance(decoding, list) else []:
        name = str((entry or {}).get("profile", "") if isinstance(entry, dict) else "").lower()
        for codec in _CODECS:
            if name.startswith((codec, codec.replace("h264", "avc"))):
                found.add(codec)
    return [codec for codec in _CODECS if codec in found]


def parse(info: dict) -> dict[str, Any]:
    """The report's fields from one `SystemInfo.getInfo` result."""
    gpu = info.get("gpu") if isinstance(info, dict) else None
    gpu = gpu if isinstance(gpu, dict) else {}
    status = gpu.get("featureStatus")
    status = status if isinstance(status, dict) else {}
    return {
        "gpu_compositing": _status(status.get("gpu_compositing")),
        "video_decode": _status(status.get("video_decode")),
        "video_decode_profiles": _profiles(gpu.get("videoDecoding")),
    }


#: What a page is asked when the browser's own list is empty: 1080p at 30
#: frames, one usual profile per codec. `powerEfficient` is the browser's
#: word for "a hardware decoder takes this".
_ASK_PAGE = (
    "(async()=>{const c={h264:'video/mp4; codecs=\"avc1.640028\"',"
    "hevc:'video/mp4; codecs=\"hvc1.1.6.L120.90\"',"
    "vp9:'video/webm; codecs=\"vp09.00.40.08\"',"
    "av1:'video/mp4; codecs=\"av01.0.08M.08\"'};const out=[];"
    "for(const k in c){try{const r=await navigator.mediaCapabilities.decodingInfo("
    "{type:'file',video:{contentType:c[k],width:1920,height:1080,bitrate:8000000,framerate:30}});"
    "if(r.supported&&r.powerEfficient)out.push(k)}catch(e){}}return JSON.stringify(out)})()"
)


def page_profiles(result: Any) -> list[str]:
    """Codec families from the page's answer (`Runtime.evaluate` of
    `_ASK_PAGE`): only names this module knows, each once, in its order."""
    value = result.get("result", {}).get("value") if isinstance(result, dict) else None
    try:
        said = json.loads(value) if isinstance(value, str) else []
    except ValueError:
        said = []
    said = said if isinstance(said, list) else []
    return [codec for codec in _CODECS if codec in said]


def _page_socket(port: int, opener: Callable[..., bytes], timeout: float) -> str | None:
    """The kiosk's page (the first one), to ask as a page would."""
    try:
        targets = json.loads(opener(f"http://127.0.0.1:{port}/json", timeout))
    except (urllib.error.URLError, OSError, TimeoutError, ValueError):
        return None
    for target in targets if isinstance(targets, list) else []:
        url = target.get("webSocketDebuggerUrl") if isinstance(target, dict) else None
        if target.get("type") == "page" and isinstance(url, str) \
                and url.startswith("ws://127.0.0.1:"):
            return url
    return None


def _browser_socket(port: int, opener: Callable[..., bytes], timeout: float) -> str | None:
    try:
        body = opener(f"http://127.0.0.1:{port}/json/version", timeout)
        url = json.loads(body).get("webSocketDebuggerUrl")
    except (urllib.error.URLError, OSError, TimeoutError, ValueError, AttributeError):
        return None
    return url if isinstance(url, str) and url.startswith("ws://127.0.0.1:") else None


def probe(
    *,
    port: int = 9222,
    opener: Callable[..., bytes] | None = None,
    calls: Callable[..., list[dict] | None] | None = None,
    timeout: float = 4.0,
) -> dict[str, Any] | None:
    """Ask the running kiosk; None when it could not be asked (not started,
    no websocket-client), which is "not known yet", never "no acceleration"."""
    from hadash_agent import kiosk

    opener = opener or kiosk._default_opener
    if calls is None:
        try:
            import websocket  # type: ignore[import-untyped]  # noqa: F401
        except ImportError:
            return None
        calls = kiosk._cdp_calls
    ws_url = _browser_socket(port, opener, timeout)
    if ws_url is None:
        return None
    results = calls(
        ws_url, [("SystemInfo.getInfo", {})], origin=f"http://127.0.0.1:{port}", timeout=timeout
    )
    if not results:
        return None
    facts = parse(results[0])
    if facts["video_decode"] == "enabled" and not facts["video_decode_profiles"]:
        page = _page_socket(port, opener, timeout)
        asked = calls(
            page, [("Runtime.evaluate", {"expression": _ASK_PAGE, "awaitPromise": True,
                                         "returnByValue": True})],
            origin=f"http://127.0.0.1:{port}", timeout=timeout,
        ) if page else None
        if asked:
            facts["video_decode_profiles"] = page_profiles(asked[0])
    return facts


class Accel:
    """The probe, cached: asked again every `every` seconds, since a flag
    change or a driver install changes the answer without the agent
    restarting. A failed ask keeps the last answer."""

    def __init__(
        self,
        *,
        port: int = 9222,
        every: float = 600.0,
        clock: Callable[[], float] | None = None,
        probe_fn: Callable[..., dict[str, Any] | None] = probe,
    ) -> None:
        import time

        self._port = port
        self._every = every
        self._clock = clock or time.monotonic
        self._probe = probe_fn
        self._facts: dict[str, Any] = {}
        self._asked_at: float | None = None

    def fields(self) -> dict[str, Any]:
        """Hardware-report fields: the cores always, the browser's facts once known."""
        now = self._clock()
        due = self._asked_at is None or now - self._asked_at >= self._every or not self._facts
        if due:
            self._asked_at = now
            try:
                found = self._probe(port=self._port)
            except Exception as exc:  # noqa: BLE001 - never lose a report over it
                log.warning("gpu_accel_probe_failed", error=str(exc))
                found = None
            if found is not None:
                if found != self._facts:
                    log.info("gpu_accel", **found)
                self._facts = found
        out: dict[str, Any] = {"cpu_cores": cpu_cores()}
        out.update({key: value for key, value in self._facts.items() if value not in (None, [])})
        if self._facts and "video_decode_profiles" not in out:
            # Known and empty is a fact too: the decoder offered nothing.
            out["video_decode_profiles"] = []
        return out
