"""The readers: Home Assistant's AI Task, or an OpenAI-compatible endpoint.

Both take the same `Document` (prepared here, on this server) and give the
answer back as a dict (inbox/prompt.py `parse`). Nothing else is sent anywhere.

**Preparing a document.** A photo is re-encoded as a JPEG at most 2048 pixels
on its long side: smaller to send, and its EXIF (the phone's GPS position, the
camera's serial) stays here. A PDF is read for its text on this server; a PDF
that is only a scan has none, and the person is asked for a photo of it.

**Home Assistant.** AI Task reads attachments from Home Assistant's media
sources only, so the photo is uploaded to its local media (`homeframe_inbox/`)
for the one call and removed again straight after, whatever the answer. The
upload needs an admin token, which is what Homeframe's connection already is
(the add-on's Supervisor token is one too).
"""

from __future__ import annotations

import asyncio
import base64
import io
import secrets
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from homeframe.core.logging import get_logger
from homeframe.ha.urls import rest_url
from homeframe.inbox import prompt

log = get_logger(__name__)

IMAGE_EDGE = 2048
PDF_PAGES = 12
TIMEOUT_SECONDS = 120.0
UPLOAD_TIMEOUT_SECONDS = 30.0
MEDIA_FOLDER = "homeframe_inbox"
MEDIA_ROOT = "media-source://media_source/local"


class ReadFailed(Exception):
    """Reading did not work; the message says what to do, in plain words."""


@dataclass(frozen=True)
class Document:
    """What a reader is given: words, or one image (JPEG), and the question."""

    instructions: str
    image: bytes | None = None
    image_type: str = "image/jpeg"


def prepare_image(data: bytes) -> tuple[bytes, str]:
    """(JPEG bytes, type) at most IMAGE_EDGE on its long side, with no EXIF.
    ReadFailed for one Pillow cannot open (HEIC: Android shares JPEG)."""
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as raw:
            raw.load()
            image = ImageOps.exif_transpose(raw).convert("RGB")
        image.thumbnail((IMAGE_EDGE, IMAGE_EDGE))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=85)
        return out.getvalue(), "image/jpeg"
    except Exception as exc:  # noqa: BLE001 - unreadable here is the reader's to try
        raise ReadFailed("That photo could not be opened. Share it as a JPEG or PNG.") from exc


def pdf_text(data: bytes, limit: int) -> str:
    """The words in a PDF's first pages; "" for a scan."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ReadFailed("That PDF has a password. Share one without it, or a photo.")
        words: list[str] = []
        size = 0
        for page in reader.pages[:PDF_PAGES]:
            text = page.extract_text() or ""
            words.append(text)
            size += len(text)
            if size >= limit:
                break
    except ReadFailed:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken PDF is said, not raised
        raise ReadFailed("That PDF could not be read. Share a photo of it instead.") from exc
    return "\n".join(words).strip()[:limit]


class Reader(Protocol):
    name: str

    async def read(self, document: Document) -> dict[str, Any]: ...


class HomeAssistantReader:
    """`ai_task.generate_data`, with the answer's shape as its `structure`."""

    name = "ha"

    def __init__(self, ctx: Any, entity_id: str = "", *,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._ctx = ctx
        self._entity = entity_id
        self._transport = transport

    async def read(self, document: Document) -> dict[str, Any]:
        ha = getattr(self._ctx, "ha", None)
        if ha is None or not ha.is_connected:
            raise ReadFailed("Home Assistant is not connected. Reading waits until it is.")
        data: dict[str, Any] = {
            "task_name": prompt.TASK_NAME,
            "instructions": document.instructions,
            "structure": prompt.structure(),
        }
        if self._entity:
            data["entity_id"] = self._entity
        uploaded = None
        try:
            if document.image is not None:
                uploaded = await self._upload(document.image, document.image_type)
                data["attachments"] = [
                    {"media_content_id": uploaded, "media_content_type": document.image_type}
                ]
            try:
                answer = await self._generate(data)
            except ReadFailed as first:
                # A provider whose structured output cannot take this shape: ask
                # again for JSON in words, which prompt.parse reads.
                if "structure" not in str(first).casefold() and "schema" not in str(first):
                    raise
                data.pop("structure")
                answer = await self._generate(data)
        finally:
            if uploaded:
                await self._remove(uploaded)
        return prompt.parse(answer)

    async def _generate(self, data: dict[str, Any]) -> Any:
        from homeframe.ha.errors import HAError

        try:
            result = await asyncio.wait_for(
                self._ctx.ha.send_command(
                    "call_service", domain="ai_task", service="generate_data",
                    service_data=data, return_response=True,
                ),
                TIMEOUT_SECONDS,
            )
        except TimeoutError:
            raise ReadFailed("Home Assistant's AI took too long. Try Read again.") from None
        except HAError as exc:
            message = str(exc)
            log.info("inbox_ai_task_failed", error=message[:300])
            raise ReadFailed(_ha_words(message)) from None
        response = result.get("response") if isinstance(result, dict) else None
        if not isinstance(response, dict) or "data" not in response:
            raise ReadFailed("Home Assistant's AI gave no answer.")
        return response["data"]

    async def _upload(self, image: bytes, content_type: str) -> str:
        connection = self._ctx.ha_config.get()
        token = self._ctx.ha_config.get_token()
        if connection is None or not token:
            raise ReadFailed("Home Assistant is not set up.")
        folder = f"{MEDIA_ROOT}/{MEDIA_FOLDER}"
        name = f"inbox-{secrets.token_hex(8)}.jpg"
        try:
            async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT_SECONDS,
                                         transport=self._transport) as client:
                response = await client.post(
                    rest_url(connection.base_url, "/api/media_source/local_source/upload"),
                    data={"media_content_id": folder},
                    files={"file": (name, image, content_type)},
                    headers={"Authorization": f"Bearer {token}"},
                )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            log.info("inbox_upload_failed", error=type(exc).__name__)
            raise ReadFailed("The photo could not be given to Home Assistant.") from None
        if response.status_code in (401, 403):
            raise ReadFailed("Home Assistant needs an admin's token to take the photo.")
        if response.status_code != 200:
            log.info("inbox_upload_refused", status=response.status_code)
            raise ReadFailed(
                "Home Assistant did not take the photo. Is its media folder set up "
                "(Media → My media)?"
            )
        try:
            return str(response.json()["media_content_id"])
        except (ValueError, KeyError, TypeError):
            return f"{folder}/{name}"

    async def _remove(self, media_content_id: str) -> None:
        try:
            await self._ctx.ha.send_command(
                "media_source/local_source/remove", media_content_id=media_content_id
            )
        except Exception as exc:  # noqa: BLE001 - logged; the next read tries its own
            log.warning("inbox_media_remove_failed", error=str(exc)[:200])


def _ha_words(message: str) -> str:
    folded = message.casefold()
    if "no_entity" in folded or "no ai task entity" in folded or "entity_id" in folded:
        return ("Home Assistant has no AI Task entity to use. Set one up under "
                "Settings → Devices & services, or choose one here.")
    if "attachments_not_supported" in folded or "attachment" in folded:
        return "That AI Task entity cannot look at photos. Choose one that can."
    if "unknown service" in folded or "not found" in folded:
        return "Home Assistant has no AI Task. It needs Home Assistant 2025.8 or later."
    return f"Home Assistant's AI said: {message[:200]}"


class OpenAICompatibleReader:
    """`POST {url}/chat/completions`, the request most local and cloud servers take."""

    name = "openai"

    def __init__(self, url: str, model: str, key: str, *,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._url = url.rstrip("/")
        self._model = model
        self._key = key
        self._transport = transport

    async def read(self, document: Document) -> dict[str, Any]:
        if not self._url or not self._model:
            raise ReadFailed("Give the AI server's address and model under Inbox settings.")
        content: list[dict[str, Any]] = [{"type": "text", "text": document.instructions}]
        if document.image is not None:
            encoded = base64.b64encode(document.image).decode()
            content.append({"type": "image_url", "image_url": {
                "url": f"data:{document.image_type};base64,{encoded}"}})
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "household_inbox", "schema": prompt.json_schema()}},
        }
        response = await self._post(body)
        if response.status_code == 400:
            # A server without structured output: the words carry the shape.
            body.pop("response_format")
            response = await self._post(body)
        if response.status_code in (401, 403):
            raise ReadFailed("The AI server refused the key.")
        if response.status_code != 200:
            raise ReadFailed(f"The AI server answered {response.status_code}.")
        try:
            text = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise ReadFailed("The AI server's answer was not one this understands.") from None
        return prompt.parse(text)

    async def _post(self, body: dict[str, Any]) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS,
                                         transport=self._transport) as client:
                return await client.post(f"{self._url}/chat/completions", json=body,
                                         headers=headers)
        except httpx.TimeoutException:
            raise ReadFailed("The AI server took too long. Try Read again.") from None
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            log.info("inbox_openai_failed", error=type(exc).__name__)
            raise ReadFailed("The AI server did not answer. Is the address right?") from None
