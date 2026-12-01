"""iCloud Shared Albums by their public link, without an Apple account.

An iCloud Shared Album with **Public Website** turned on (Photos → the shared
album → People → Public Website) has a link like
`https://www.icloud.com/sharedalbum/#B0aG6XBubG3Rt2Z`. The page behind it is
a script that reads two JSON endpoints on Apple's "sharedstreams" servers;
Homeframe reads the same two:

1. `POST https://p<NN>-sharedstreams.icloud.com/<token>/sharedstreams/webstream`
   with `{"streamCtag": null}` lists the album's photos (each a `photoGuid`
   and its `derivatives`, sized renditions keyed by size, each with a
   `checksum`). The first ask may land on the wrong partition; Apple then
   answers 330 with `{"X-Apple-MMe-Host": "p<NN>-sharedstreams.icloud.com"}`
   and the ask is repeated there.
2. `POST .../sharedstreams/webasseturls` with `{"photoGuids": [...]}` gives,
   for each checksum, a short-lived download URL (`url_location` host +
   `url_path`).

**Feasibility, honestly:** this is not a documented Apple API. It has been
stable for years (it is what the public web page itself uses, and many photo
frames rely on it), but Apple may change it without notice. So Homeframe
treats it as best-effort: the album's list is refreshed on a slow timer, each
photo is downloaded once and kept in the cache, and when Apple stops answering
the album keeps showing what was already downloaded and the admin says the
link stopped working. Videos are skipped. Only albums with Public Website on
work; a private shared album cannot be read without signing in, which
Homeframe never does.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from homeframe.core.logging import get_logger

log = get_logger(__name__)

TIMEOUT = 20.0
USER_AGENT = "Mozilla/5.0 (Homeframe photo frame)"
MAX_PHOTOS = 1000
_TOKEN_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")
_BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


class AlbumError(Exception):
    def __init__(self, message: str, *, code: str = "unreachable") -> None:
        super().__init__(message)
        self.code = code


def token_from_link(link: str) -> str:
    """The album's token from its public link (or the bare token)."""
    link = (link or "").strip()
    if "#" in link:
        link = link.rsplit("#", 1)[1]
    link = link.strip().split(";")[0].strip("/ ")
    if not _TOKEN_RE.match(link):
        raise AlbumError("That is not an iCloud shared album link.", code="bad_link")
    return link


def partition(token: str) -> int:
    """Apple's server partition for a token (where the first ask goes).

    A wrong guess costs one 330 redirect, so this only needs to be usually right.
    """
    try:
        if token[0] == "A":
            return _BASE62.index(token[1])
        return _BASE62.index(token[1]) * 62 + _BASE62.index(token[2])
    except (ValueError, IndexError):
        return 1


def host_for(token: str) -> str:
    n = partition(token)
    return f"p{n:02d}-sharedstreams.icloud.com" if 0 < n < 100 else "p23-sharedstreams.icloud.com"


async def _post(
    client: httpx.AsyncClient, host: str, token: str, path: str, body: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """POST to Apple, following its one partition redirect (330)."""
    for _ in range(2):
        url = f"https://{host}/{token}/sharedstreams/{path}"
        try:
            response = await client.post(url, json=body)
        except httpx.HTTPError as exc:
            raise AlbumError(f"Could not reach iCloud: {exc.__class__.__name__}") from exc
        if response.status_code == 330:
            try:
                moved = (response.json() or {}).get("X-Apple-MMe-Host")
            except ValueError:
                moved = None
            if not moved or not re.match(r"^p\d{2}-sharedstreams\.icloud\.com$", str(moved)):
                raise AlbumError("iCloud sent the album somewhere unexpected.", code="unreadable")
            host = str(moved)
            continue
        if response.status_code in (403, 404):
            raise AlbumError(
                "iCloud does not share this album publicly. "
                "Turn on Public Website for it in Photos.",
                code="not_public",
            )
        if response.status_code != 200:
            raise AlbumError(f"iCloud answered {response.status_code}.")
        try:
            return host, response.json()
        except ValueError as exc:
            raise AlbumError("iCloud's answer could not be read.", code="unreadable") from exc
    raise AlbumError("iCloud kept moving the album.", code="unreadable")


def _best_derivative(photo: dict[str, Any]) -> dict[str, Any] | None:
    """The largest rendition up to about 2.6k wide or tall: plenty for a
    screen, not the 48 MP original. Failing that, the smallest there is."""
    sized: list[tuple[int, dict[str, Any]]] = []
    for key, item in (photo.get("derivatives") or {}).items():
        if not isinstance(item, dict) or not item.get("checksum"):
            continue
        try:
            size = max(int(item.get("width") or 0), int(item.get("height") or 0)) or int(key)
        except (TypeError, ValueError):
            continue
        sized.append((size, item))
    if not sized:
        return None
    fitting = [entry for entry in sized if entry[0] <= 2600]
    return max(fitting, key=lambda e: e[0])[1] if fitting else min(sized, key=lambda e: e[0])[1]


def parse_stream(stream: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """(album name, [{guid, checksum, width, height, caption, taken}])."""
    name = str(stream.get("streamName") or "")
    photos: list[dict[str, Any]] = []
    for photo in (stream.get("photos") or [])[:MAX_PHOTOS]:
        if not isinstance(photo, dict) or photo.get("mediaAssetType") == "video":
            continue
        guid = str(photo.get("photoGuid") or "")
        best = _best_derivative(photo)
        if not guid or best is None:
            continue
        photos.append(
            {
                "guid": guid,
                "checksum": str(best["checksum"]),
                "width": _int(best.get("width")),
                "height": _int(best.get("height")),
                "caption": str(photo.get("caption") or "")[:200],
                "taken": str(photo.get("dateCreated") or ""),
            }
        )
    return name, photos


def parse_asset_urls(answer: dict[str, Any]) -> dict[str, str]:
    """checksum -> download URL from a webasseturls answer."""
    out: dict[str, str] = {}
    for checksum, item in (answer.get("items") or {}).items():
        if not isinstance(item, dict):
            continue
        host, path = item.get("url_location"), item.get("url_path")
        if (
            host
            and isinstance(path, str)
            and path.startswith("/")
            and re.match(
                r"^[A-Za-z0-9.-]+\.icloud-content\.com$|^[A-Za-z0-9.-]+\.icloud\.com$", str(host)
            )
        ):
            out[str(checksum)] = f"https://{host}{path}"
    return out


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


async def read_album(
    link: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> dict[str, Any]:
    """The album's name and photos, each with a download URL valid for a while."""
    token = token_from_link(link)
    async with httpx.AsyncClient(
        timeout=TIMEOUT,
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "text/plain",
            "Origin": "https://www.icloud.com",
        },
        transport=transport,
    ) as client:
        host, stream = await _post(
            client, host_for(token), token, "webstream", {"streamCtag": None}
        )
        name, photos = parse_stream(stream)
        urls: dict[str, str] = {}
        guids = [p["guid"] for p in photos]
        for start in range(0, len(guids), 25):
            _, answer = await _post(
                client, host, token, "webasseturls", {"photoGuids": guids[start : start + 25]}
            )
            urls.update(parse_asset_urls(answer))
    items = [{**p, "url": urls[p["checksum"]]} for p in photos if p["checksum"] in urls]
    return {"name": name, "token": token, "photos": items}
