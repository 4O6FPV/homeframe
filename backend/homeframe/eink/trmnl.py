"""TRMNL's device API, so a TRMNL-firmware display can use this server.

Implemented against TRMNL firmware v1.8.18 (usetrmnl/trmnl-firmware, released
2026-10-30: lib/trmnl/src/api-client/request_headers.cpp and
parse_response_api_*.cpp) and TRMNL's "bring your own server" guide
(docs.trmnl.com/go/diy/byos), with the Terminus server's API notes
(usetrmnl/terminus doc/api.adoc) for the log endpoint's answer.

  GET  /api/setup    headers ID (the MAC), Model, FW-Version, Width, Height.
                     Answers {status: 200, api_key, friendly_id, image_url,
                     message}; any other status is a failed setup.
  GET  /api/display  headers ID, Access-Token, Battery-Voltage, RSSI,
                     Refresh-Rate, Width, Height, USB-Connected, Percent-Charged
                     (TRMNL X)... Answers {status: 0, image_url, filename,
                     refresh_rate, reset_firmware, update_firmware,
                     firmware_url, special_function, ...}. `refresh_rate` is
                     seconds, a number (a string reads as 0).
  POST /api/log      headers ID, Access-Token; body {logs: [{message, ...}]};
                     answered 204.

Kindle and Kobo e-readers run TRMNL-compatible clients that use /api/display
(and, a Kobo, /api/log) with their own header names and no /api/setup:
eink/readers.py has what each sends and reads. One thing here is for them:
the answer is written without spaces (`"image_url":"..."`), which is how the
Kindle client's sed finds the address; Starlette's JSONResponse does that.

The display points at this server by typing its address in the TRMNL Wi-Fi
setup's custom-server field. It then registers itself here and shows a code
(its `friendly_id`) until somebody types that code in the admin (Screens →
E-ink), which is what makes it a household display: a device on the network
cannot add itself.

The picture is not served from /api/display itself: the firmware downloads
`image_url`, sending its ID and Access-Token. The URL carries a one-off token
for that one picture, so an older firmware that sends no headers with the
download still works, and no device key ever appears in a URL or a log.
"""

from __future__ import annotations

import json
import re

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from homeframe.core.logging import get_logger
from homeframe.eink.models import MAC_PATTERN, MODELS, TRMNL_MODEL_HEADER, normalise_mac
from homeframe.eink.readers import REPORTS_SIZE
from homeframe.eink.refresh import battery_percent
from homeframe.eink.render import MAX_SIZE, MIN_SIZE
from homeframe.eink.service import EinkService

log = get_logger(__name__)

router = APIRouter(tags=["eink-trmnl"])

FIRMWARE_DOCUMENTED = "1.8.18"
# Models drawn at the size the display reports: an unknown TRMNL-firmware
# board, and KOReader (which says its screen as it is turned, and scales).
SIZE_AS_SAID = frozenset({"trmnl_other"}) | REPORTS_SIZE
# How often a display waiting to be added asks again.
PAIRING_REFRESH = 60
MAX_LOG_BODY = 64 * 1024


def service(request: Request) -> EinkService:
    return request.app.state.eink


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _int(value: str | None) -> int | None:
    try:
        return int(float(value)) if value not in (None, "") else None
    except ValueError:
        return None


def _float(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def _bool(value: str | None) -> bool | None:
    if value is None:
        return None
    return value.strip().lower() in ("1", "true", "yes")


def _size(request: Request) -> tuple[int, int]:
    """The size the display says: TRMNL's firmware as `Width` and `Height`,
    the e-reader clients as `png-width` and `png-height`."""
    headers = request.headers
    width = _int(headers.get("width")) or _int(headers.get("png-width"))
    height = _int(headers.get("height")) or _int(headers.get("png-height"))
    if width and height and MIN_SIZE <= width <= MAX_SIZE and MIN_SIZE <= height <= MAX_SIZE:
        return width, height
    return 0, 0


def _image_url(request: Request, display_id: str, token: str, ext: str) -> str:
    return str(request.url_for("trmnl_image", display_id=display_id, token=f"{token}.{ext}"))


def _refused(request: Request, reason: str, status: int = 401) -> JSONResponse:
    """A device the server does not know, or a wrong key: said, never logged with the key."""
    eink = service(request)
    if not eink.failures.check(_client(request)):
        # Past the limit: no more log lines from this address for a while.
        return JSONResponse({"status": 429, "error": "Too many attempts"}, status_code=429)
    log.warning("eink_trmnl_refused", reason=reason, client=_client(request))
    return JSONResponse({"status": status, "error": reason}, status_code=status)


@router.get("/api/setup")
async def setup(request: Request) -> JSONResponse:
    eink = service(request)
    mac = normalise_mac(request.headers.get("id"))
    if mac is None or not re.match(MAC_PATTERN, mac):
        return JSONResponse({"status": 400, "error": "An ID header (MAC address) is needed"},
                            status_code=400)
    if not eink.setups.check(_client(request)):
        return JSONResponse({"status": 429, "error": "Too many setups; try again later"},
                            status_code=429)
    model_header = (request.headers.get("model") or "").strip().lower()
    model = TRMNL_MODEL_HEADER.get(model_header, "trmnl_other")
    width, height = _size(request)
    registered = eink.store.register_trmnl(
        mac=mac,
        model=model,
        width=width or MODELS[model].width,
        height=height or MODELS[model].height,
        firmware=(request.headers.get("fw-version") or "")[:64] or None,
    )
    if registered is None:
        return JSONResponse(
            {"status": 503, "error": "Too many displays are waiting to be added"},
            status_code=503,
        )
    display, key = registered
    data, media_type = await eink.pairing_image(display, hint=str(request.base_url))
    token, _picture = eink.keep(display, data, media_type, f"pair-{display.code}")
    return JSONResponse(
        {
            "status": 200,
            "api_key": key,
            "friendly_id": display.code,
            "image_url": _image_url(request, display.id, token, "png" if "png" in media_type
                                    else "bmp"),
            "message": f"Add this display in Homeframe with the code {display.code}",
        }
    )


@router.get("/api/display")
async def display(request: Request) -> JSONResponse:
    eink = service(request)
    mac = normalise_mac(request.headers.get("id"))
    found = eink.store.by_mac(mac) if mac else None
    presented = request.headers.get("access-token")
    if found is None:
        # An e-reader's client (eink/readers.py) never registered: it says the
        # reader's own address with the key the admin pasted into it.
        found = eink.store.reader_by_key(presented, mac)
        if found is None:
            return _refused(request, "Unknown display or wrong key")
    elif not eink.store.check_key(found, presented):
        return _refused(request, "Unknown display or wrong key")
    width, height = _size(request)
    voltage = _float(request.headers.get("battery-voltage"))
    percent = _int(request.headers.get("percent-charged"))
    if percent is None:
        # An older Kindle client's name for the same thing.
        percent = _int(request.headers.get("battery-percent"))
    if percent is None or not 0 <= percent <= 100:
        percent = battery_percent(voltage)
    report = {
        "battery_voltage": voltage,
        "battery_percent": percent,
        "rssi": _int(request.headers.get("rssi")),
        "firmware": (request.headers.get("fw-version") or "")[:64] or None,
        "charging": _bool(request.headers.get("usb-connected"))
        or _bool(request.headers.get("battery-charging")),
    }
    if width and height and found.model in SIZE_AS_SAID:
        # A display of a size we have no model for is drawn at the size it says.
        report.update(width=width, height=height)
    current = eink.store.touch(found, **report)

    if current.status == "pending":
        data, media_type = await eink.pairing_image(current, hint=str(request.base_url))
        token, picture = eink.keep(current, data, media_type, f"pair-{current.code}")
        refresh_rate = PAIRING_REFRESH
    else:
        data, media_type, gathered = await eink.face_image(current)
        token, picture = eink.keep(current, data, media_type, current.id[:12])
        refresh = eink.refresh_for(current, gathered)
        refresh_rate = refresh.seconds
        current = eink.told(current, refresh)
    return JSONResponse(
        {
            "status": 0,
            "image_url": _image_url(request, current.id, token,
                                    "png" if "png" in media_type else "bmp"),
            "image_url_timeout": 0,
            "filename": picture.filename,
            "refresh_rate": int(refresh_rate),
            "reset_firmware": False,
            "update_firmware": False,
            "firmware_url": None,
            "special_function": "identify",
            "maximum_compatibility": False,
            "temperature_profile": "default",
        }
    )


@router.get("/api/eink/trmnl/image/{display_id}/{token}", name="trmnl_image")
async def image(display_id: str, token: str, request: Request) -> Response:
    eink = service(request)
    picture = eink.picture(display_id, token.rsplit(".", 1)[0])
    if picture is None:
        return Response(status_code=404)
    return Response(
        picture.data,
        media_type=picture.media_type,
        headers={"Cache-Control": "no-store", "Content-Length": str(len(picture.data))},
    )


@router.post("/api/log")
async def device_log(request: Request) -> Response:
    eink = service(request)
    mac = normalise_mac(request.headers.get("id"))
    found = eink.store.by_mac(mac) if mac else None
    if found is None:
        # The log endpoint needs the key; the ID is optional (Terminus' notes):
        # find the display by its key instead.
        presented = request.headers.get("access-token")
        found = next(
            (d for d in eink.store.list() if d.protocol == "trmnl"
             and eink.store.check_key(d, presented)),
            None,
        )
    elif not eink.store.check_key(found, request.headers.get("access-token")):
        found = None
    if found is None:
        return _refused(request, "Unknown display or wrong key")
    body = await request.body()
    if len(body) > MAX_LOG_BODY:
        return JSONResponse({"status": 413, "error": "Log too large"}, status_code=413)
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        return JSONResponse({"status": 400, "error": "Not JSON"}, status_code=400)
    entries = payload.get("logs") if isinstance(payload, dict) else None
    if isinstance(payload, dict) and entries is None and "log" in payload:
        # Older firmware: {"log": {"logs_array": [...]}}.
        inner = payload.get("log")
        entries = inner.get("logs_array") if isinstance(inner, dict) else None
    eink.add_logs(found, entries if isinstance(entries, list) else [])
    return Response(status_code=204)
