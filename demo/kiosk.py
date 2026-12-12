"""A stand-in Fully Kiosk tablet for the demo house (docs/DEMO.md).

The demo's "Den tablet" is a screen that already runs a kiosk app, adopted as
it is (docs/ADOPT-KIOSKS.md). Nothing real answers at its address, so this
plays Fully's remote admin on the container's loopback: one GET endpoint,
`/?cmd=<command>&password=…&type=json`, answering JSON, holding the start URL
it is given and reporting a screen that is on. Standard library only.
"""

from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs, urlsplit

HOST = "127.0.0.1"
PORT = 2323
#: Not a secret: the stand-in listens on loopback and accepts anything.
PASSWORD = "demo-kiosk"  # noqa: S105 - a fixture, loopback only


class FakeFully:
    def __init__(self) -> None:
        self.settings: dict[str, str] = {"startURL": ""}

    def answer(self, query: dict[str, list[str]]) -> dict:
        cmd = (query.get("cmd") or [""])[0]
        if cmd == "getDeviceInfo":
            url = self.settings.get("startURL", "")
            return {"deviceName": "Den tablet", "appVersionName": "1.57.1", "screenOn": True,
                    "batteryLevel": 100, "plugged": True, "appInForeground": True,
                    "startUrl": url, "currentPageUrl": url, "screenBrightness": 255,
                    "isInScreensaver": False, "isInDaydream": False}
        if cmd in ("setStringSetting", "setBooleanSetting"):
            self.settings[(query.get("key") or [""])[0]] = (query.get("value") or [""])[0]
        return {"status": "OK", "statustext": "Saved"}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = (await reader.readline()).decode("latin-1").split()
            while (await reader.readline()) not in (b"\r\n", b"\n", b""):
                pass
            target = line[1] if len(line) > 1 else "/"
            body = json.dumps(self.answer(parse_qs(urlsplit(target).query))).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                         + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
            await writer.drain()
        finally:
            writer.close()


async def serve() -> asyncio.Server:
    return await asyncio.start_server(FakeFully().handle, HOST, PORT)
