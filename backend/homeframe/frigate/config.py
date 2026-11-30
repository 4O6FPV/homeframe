"""Frigate connection config — FR-SEC-3.

Same split as the HA connection: the base URL is ordinary config in the JSON
store, the credentials live only in the encrypted secret store, and
`to_public()` is the one shape allowed to cross the API boundary.

Camera discovery is cached from `/api/config` because that response is large
(the real instance returns the full detector, zone, and object config for six
cameras) and a panel opening a dashboard should not trigger a fetch of it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeframe.core.logging import get_logger
from homeframe.storage.json_store import JsonCollection, RecordNotFound
from homeframe.storage.secrets import SecretStore

log = get_logger(__name__)

FRIGATE_RECORD_ID = "frigate"
FRIGATE_SCHEMA_VERSION = 1

FRIGATE_USERNAME = "frigate.username"
FRIGATE_PASSWORD = "frigate.password"  # noqa: S105 - key name, not a credential
# go2rtc's RTSP server (port 8554) has a login of its own, separate from
# Frigate's (go2rtc → rtsp → username/password in Frigate's config). Both
# halves live here, in the secret store, never in the connection record.
GO2RTC_RTSP_USERNAME = "frigate.go2rtc_rtsp.username"
GO2RTC_RTSP_PASSWORD = "frigate.go2rtc_rtsp.password"  # noqa: S105 - key name


class RtspAuthError(ValueError):
    """An RTSP login that cannot be saved; the message never repeats it."""


@dataclass(frozen=True)
class CameraStream:
    """One selectable stream for a camera.

    Frigate 0.16 declares these as `live.streams: {label: go2rtc_stream_name}`.
    The label is the operator's own ("Main"/"Sub"), so substream selection is a
    heuristic over labels rather than a documented flag — see `substream`.
    """

    label: str
    stream: str


@dataclass(frozen=True)
class Camera:
    name: str
    enabled: bool
    streams: list[CameraStream] = field(default_factory=list)
    live_height: int | None = None
    has_audio: bool = False
    # Frigate's own `ui.order`: where its dashboard puts the camera.
    order: int = 0

    @property
    def default_stream(self) -> str | None:
        """Highest-quality stream, for an expanded/tapped view."""
        main = next((s for s in self.streams if _is_main_label(s.label)), None)
        return (main or (self.streams[0] if self.streams else None)) and (
            main.stream if main else self.streams[0].stream
        )

    @property
    def substream(self) -> str | None:
        """Lower-resolution stream for tiled views (NFR-3).

        Falls back to the default stream when a camera declares only one: a
        tile showing the full-resolution feed is worse for CPU but far better
        than a tile showing nothing.
        """
        sub = next((s for s in self.streams if _is_sub_label(s.label)), None)
        return sub.stream if sub else self.default_stream

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "streams": [{"label": s.label, "stream": s.stream} for s in self.streams],
            "default_stream": self.default_stream,
            "substream": self.substream,
            "live_height": self.live_height,
            "has_audio": self.has_audio,
        }


def _is_sub_label(label: str) -> bool:
    return label.strip().lower() in {"sub", "substream", "low", "detect"}


def _is_main_label(label: str) -> bool:
    return label.strip().lower() in {"main", "high", "record", "full"}


#: go2rtc's own default RTSP port, which Frigate exposes beside its web port.
DEFAULT_RTSP_PORT = 8554


@dataclass(frozen=True)
class FrigateConnection:
    base_url: str
    verified: bool = False

    def to_record(self) -> dict[str, Any]:
        return {
            "id": FRIGATE_RECORD_ID,
            "base_url": self.base_url,
            "verified": self.verified,
            "schema_version": FRIGATE_SCHEMA_VERSION,
        }


class FrigateConfigStore:
    def __init__(self, collection: JsonCollection, secrets: SecretStore) -> None:
        self._col = collection
        self._secrets = secrets

    def get(self) -> FrigateConnection | None:
        try:
            record = self._col.get(FRIGATE_RECORD_ID)
        except RecordNotFound:
            return None
        base_url = record.get("base_url")
        if not base_url:
            return None
        return FrigateConnection(base_url=base_url, verified=bool(record.get("verified")))

    def credentials(self) -> tuple[str, str] | None:
        username = self._secrets.get(FRIGATE_USERNAME)
        password = self._secrets.get(FRIGATE_PASSWORD)
        if username and password:
            return username, password
        return None

    def rtsp_port(self) -> int:
        """go2rtc's RTSP restream port on Frigate's host: 8554 unless the house moved it."""
        try:
            port = int(self._col.get(FRIGATE_RECORD_ID).get("rtsp_port") or 0)
        except (RecordNotFound, TypeError, ValueError):
            port = 0
        return port if 0 < port < 65536 else DEFAULT_RTSP_PORT

    def rtsp_credentials(self) -> tuple[str, str] | None:
        """go2rtc's RTSP login, when the house has turned one on."""
        username = self._secrets.get(GO2RTC_RTSP_USERNAME)
        password = self._secrets.get(GO2RTC_RTSP_PASSWORD)
        if username and password:
            return username, password
        return None

    def set_rtsp_auth(self, username: str | None, password: str | None) -> None:
        """go2rtc's RTSP login. `None` for both keeps what is stored; both empty
        clears it; a username with no password keeps the stored password (the
        admin never shows it, so renaming must not need it typed again)."""
        if username is None and password is None:
            return
        username = (username or "").strip()
        password = password or ""
        if not username and not password:
            self._secrets.delete(GO2RTC_RTSP_USERNAME)
            self._secrets.delete(GO2RTC_RTSP_PASSWORD)
            return
        if not username:
            raise RtspAuthError("Give the RTSP username too, or leave both empty")
        if not password and not self._secrets.get(GO2RTC_RTSP_PASSWORD):
            raise RtspAuthError("Give the RTSP password too, or leave both empty")
        self._secrets.set(GO2RTC_RTSP_USERNAME, username)
        if password:
            self._secrets.set(GO2RTC_RTSP_PASSWORD, password)

    @property
    def is_configured(self) -> bool:
        return self.get() is not None

    def save(
        self,
        base_url: str,
        *,
        username: str | None = None,
        password: str | None = None,
        verified: bool = False,
        clear_credentials: bool = False,
        rtsp_username: str | None = None,
        rtsp_password: str | None = None,
        rtsp_port: int | None = None,
    ) -> FrigateConnection:
        """Save the address. A new pair replaces the stored one; no pair keeps
        it — the admin never shows a stored password, so saving a new address
        must not quietly sign Frigate out. Removing it is asked for by name.
        go2rtc's RTSP login follows `set_rtsp_auth`: nothing given keeps it."""
        self.set_rtsp_auth(rtsp_username, rtsp_password)
        if username and password:
            self._secrets.set(FRIGATE_USERNAME, username)
            self._secrets.set(FRIGATE_PASSWORD, password)
        elif clear_credentials:
            self._secrets.delete(FRIGATE_USERNAME)
            self._secrets.delete(FRIGATE_PASSWORD)

        connection = FrigateConnection(base_url=base_url, verified=verified)
        names = self.camera_names()
        record = {**connection.to_record(), "camera_names": names}
        port = rtsp_port if rtsp_port is not None else self._stored_rtsp_port()
        if port and port != DEFAULT_RTSP_PORT:
            record["rtsp_port"] = port
        self._col.put(FRIGATE_RECORD_ID, record)
        return connection

    def _stored_rtsp_port(self) -> int:
        try:
            return int(self._col.get(FRIGATE_RECORD_ID).get("rtsp_port") or 0)
        except (RecordNotFound, TypeError, ValueError):
            return 0

    def camera_names(self) -> dict[str, str]:
        """What the household calls each camera, by Frigate name: one list for the
        panels, the TVs and the voice. Frigate's names are not where the cameras
        point ('frontdoor' watches the patio, 'front_porch' the front door), and
        three lists of their own disagreed (2026-10-28)."""
        try:
            names = self._col.get(FRIGATE_RECORD_ID).get("camera_names") or {}
        except RecordNotFound:
            return {}
        return {str(k): str(v) for k, v in names.items() if str(v).strip()}

    def set_camera_names(self, names: dict[str, str]) -> dict[str, str]:
        try:
            record = self._col.get(FRIGATE_RECORD_ID)
        except RecordNotFound:
            record = {"id": FRIGATE_RECORD_ID, "schema_version": FRIGATE_SCHEMA_VERSION}
        clean = {str(k)[:128]: str(v).strip()[:64] for k, v in names.items() if str(v).strip()}
        self._col.put(FRIGATE_RECORD_ID, {**record, "camera_names": clean})
        return clean

    def clear(self) -> None:
        self._secrets.delete(FRIGATE_USERNAME)
        self._secrets.delete(FRIGATE_PASSWORD)
        self._secrets.delete(GO2RTC_RTSP_USERNAME)
        self._secrets.delete(GO2RTC_RTSP_PASSWORD)
        try:
            self._col.delete(FRIGATE_RECORD_ID)
        except RecordNotFound:
            pass

    def to_public(self) -> dict[str, Any]:
        """The only shape the API may return. Never contains credentials."""
        connection = self.get()
        rtsp = self.rtsp_credentials()
        return {
            "configured": connection is not None,
            "base_url": connection.base_url if connection else None,
            "credentials_set": self.credentials() is not None,
            "verified": connection.verified if connection else False,
            # go2rtc's RTSP login: whether one is stored, and its username.
            # The password goes in and never comes back out.
            "rtsp_auth": rtsp is not None,
            "rtsp_username": rtsp[0] if rtsp else None,
            # go2rtc's RTSP port (TVs and the server's restream read it).
            "rtsp_port": self.rtsp_port(),
        }


def camera_label(name: str, names: dict[str, str] | None = None) -> str:
    """The household's name for a camera, else Frigate's name made readable."""
    return (names or {}).get(name) or name.replace("_", " ").capitalize()


def parse_cameras(config: dict[str, Any]) -> list[Camera]:
    """Extract cameras from a Frigate `/api/config` response, in Frigate's order: its
    dashboard's (`ui.order`, then the order the config lists them), so every screen
    shows them the way the house arranged them in Frigate.

    Handles both the 0.14+ `live.streams` mapping and the older
    `live.stream_name` single value, because a spec that only understands the
    version in front of us today ages badly — and this is exactly the shape
    that was wrong in the first draft of the test double.
    """
    cameras = []
    for name, raw in (config.get("cameras") or {}).items():
        if not isinstance(raw, dict):
            continue

        live = raw.get("live") or {}
        streams: list[CameraStream] = []

        declared = live.get("streams")
        if isinstance(declared, dict):
            streams = [
                CameraStream(label=str(label), stream=str(stream))
                for label, stream in declared.items()
                if stream
            ]
        elif isinstance(declared, list):
            streams = [CameraStream(label=str(s), stream=str(s)) for s in declared if s]
        elif live.get("stream_name"):
            streams = [CameraStream(label="Main", stream=str(live["stream_name"]))]
        else:
            # No live block at all: go2rtc still restreams under the camera
            # name, which is Frigate's own default.
            streams = [CameraStream(label="Main", stream=name)]

        cameras.append(
            Camera(
                name=name,
                enabled=bool(raw.get("enabled", True)),
                streams=streams,
                live_height=live.get("height"),
                has_audio=bool((raw.get("audio") or {}).get("enabled", False)),
                order=_order(raw.get("ui")),
            )
        )

    # A stable sort: cameras of the same order keep the config's.
    return sorted(cameras, key=lambda camera: camera.order)


def _order(ui: Any) -> int:
    try:
        return int((ui or {}).get("order") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0
