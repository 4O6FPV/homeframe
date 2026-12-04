"""The household inbox's readers (#52, inbox/readers.py), against fakes only.

Pinned down here:

- Home Assistant's AI Task gets `ai_task.generate_data` with the answer's shape
  as `structure` and the photo as an attachment from HA's local media, which
  is uploaded for the one call and removed straight after, answer or not;
- a provider that cannot take the structure is asked again for JSON in words;
- an OpenAI-compatible endpoint gets a JSON schema, and the plain request when
  it does not do structured output;
- a photo leaves this server smaller and without its EXIF (GPS); a PDF's
  words are read here, and a scan has none.
"""

from __future__ import annotations

import asyncio
import copy
import io
import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from PIL import Image

from homeframe.ha.errors import HACommandError
from homeframe.inbox import readers
from homeframe.inbox.readers import (
    Document,
    HomeAssistantReader,
    OpenAICompatibleReader,
    ReadFailed,
)

ANSWER = {"title": "the flyer", "events": [], "tasks": [{"title": "Sign the slip"}], "meals": []}


class FakeHA:
    is_connected = True

    def __init__(self, *answers: Any) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self._answers = list(answers)

    async def send_command(self, command: str, **payload: Any) -> Any:
        self.sent.append((command, copy.deepcopy(payload)))
        if command == "media_source/local_source/remove":
            return None
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return {"context": {"id": "1"}, "response": {"conversation_id": "c", "data": answer}}


def _ctx(ha: FakeHA) -> Any:
    config = SimpleNamespace(get=lambda: SimpleNamespace(base_url="http://ha.test:8123"),
                             get_token=lambda: "admin-token")
    return SimpleNamespace(ha=ha, ha_config=config)


def _uploads(seen: list[httpx.Request], status: int = 200) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json={
            "media_content_id": "media-source://media_source/local/homeframe_inbox/x.jpg"})

    return httpx.MockTransport(handle)


def test_a_photo_goes_to_ai_task_as_an_attachment_and_is_removed_after() -> None:
    ha = FakeHA(ANSWER)
    seen: list[httpx.Request] = []
    reader = HomeAssistantReader(_ctx(ha), "ai_task.local_llm", transport=_uploads(seen))
    said = asyncio.run(reader.read(Document("read it", image=b"\xff\xd8jpeg")))
    assert said == ANSWER
    (upload,) = seen
    assert str(upload.url) == "http://ha.test:8123/api/media_source/local_source/upload"
    assert upload.headers["authorization"] == "Bearer admin-token"
    body = upload.read()
    assert b"media-source://media_source/local/homeframe_inbox" in body
    assert b"\xff\xd8jpeg" in body
    (command, call), (removed, gone) = ha.sent
    assert command == "call_service"
    assert (call["domain"], call["service"]) == ("ai_task", "generate_data")
    assert call["return_response"] is True
    data = call["service_data"]
    assert data["task_name"] == "Homeframe household inbox"
    assert data["entity_id"] == "ai_task.local_llm"
    assert data["instructions"] == "read it"
    assert set(data["structure"]) == {"title", "events", "tasks", "meals"}
    assert data["attachments"] == [{
        "media_content_id": "media-source://media_source/local/homeframe_inbox/x.jpg",
        "media_content_type": "image/jpeg"}]
    assert removed == "media_source/local_source/remove"
    assert gone["media_content_id"].endswith("homeframe_inbox/x.jpg")


def test_text_needs_no_upload_and_no_entity_means_has_default() -> None:
    ha = FakeHA(json.dumps(ANSWER))
    seen: list[httpx.Request] = []
    said = asyncio.run(HomeAssistantReader(_ctx(ha), transport=_uploads(seen)).read(
        Document("read this text")))
    assert said == ANSWER, "an answer in words is read for its JSON"
    assert seen == [] and len(ha.sent) == 1
    assert "entity_id" not in ha.sent[0][1]["service_data"]
    assert "attachments" not in ha.sent[0][1]["service_data"]


def test_the_upload_is_removed_even_when_the_ai_fails() -> None:
    ha = FakeHA(HACommandError("service_validation_error", "No AI Task entity (no_entity)"))
    reader = HomeAssistantReader(_ctx(ha), transport=_uploads([]))
    with pytest.raises(ReadFailed, match="no AI Task entity"):
        asyncio.run(reader.read(Document("x", image=b"img")))
    assert ha.sent[-1][0] == "media_source/local_source/remove"


def test_a_provider_that_cannot_take_the_structure_is_asked_for_words() -> None:
    ha = FakeHA(HACommandError("invalid_format", "Invalid structure: extra keys not allowed"),
                ANSWER)
    said = asyncio.run(HomeAssistantReader(_ctx(ha)).read(Document("x")))
    assert said == ANSWER
    first, second = (call["service_data"] for _, call in ha.sent)
    assert "structure" in first and "structure" not in second


def test_home_assistant_refusing_the_upload_is_said_in_words() -> None:
    reader = HomeAssistantReader(_ctx(FakeHA()), transport=_uploads([], status=403))
    with pytest.raises(ReadFailed, match="admin"):
        asyncio.run(reader.read(Document("x", image=b"img")))


def test_not_connected_waits() -> None:
    ha = FakeHA()
    ha.is_connected = False
    with pytest.raises(ReadFailed, match="not connected"):
        asyncio.run(HomeAssistantReader(_ctx(ha)).read(Document("x")))


def test_an_openai_compatible_endpoint_gets_a_schema_then_plain_words() -> None:
    seen: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.read())
        seen.append({"body": body, "auth": request.headers.get("authorization"),
                     "url": str(request.url)})
        if "response_format" in body:
            return httpx.Response(400, json={"error": "response_format not supported"})
        return httpx.Response(200, json={"choices": [{"message": {
            "content": "```json\n" + json.dumps(ANSWER) + "\n```"}}]})

    reader = OpenAICompatibleReader("http://llm.test:11434/v1/", "llava", "sk-test",
                                    transport=httpx.MockTransport(handle))
    said = asyncio.run(reader.read(Document("read it", image=b"img", image_type="image/jpeg")))
    assert said == ANSWER
    first, second = seen
    assert first["url"] == "http://llm.test:11434/v1/chat/completions"
    assert first["auth"] == "Bearer sk-test"
    schema = first["body"]["response_format"]["json_schema"]["schema"]
    assert set(schema["properties"]) == {"title", "events", "tasks", "meals"}
    content = second["body"]["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "read it"}
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


def test_an_endpoint_that_refuses_the_key_says_so() -> None:
    reader = OpenAICompatibleReader("http://llm.test/v1", "m", "bad",
                                    transport=httpx.MockTransport(
                                        lambda _r: httpx.Response(401, json={})))
    with pytest.raises(ReadFailed, match="refused the key"):
        asyncio.run(reader.read(Document("x")))


def test_a_photo_is_made_smaller_and_loses_its_exif() -> None:
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    exif[0x0131] = "Camera 1.0"  # Software
    raw = io.BytesIO()
    Image.new("RGB", (4000, 1000), "white").save(raw, "JPEG", exif=exif)
    out, content_type = readers.prepare_image(raw.getvalue())
    assert content_type == "image/jpeg"
    with Image.open(io.BytesIO(out)) as image:
        assert image.size == (2048, 512)
        assert not image.getexif(), "no EXIF, no GPS position leaves the house"


def test_something_that_is_not_a_photo_is_said_in_words() -> None:
    with pytest.raises(ReadFailed, match="JPEG or PNG"):
        readers.prepare_image(b"\x00\x00\x00\x18ftypheic....")


def make_pdf(text: str) -> bytes:
    """A one-page PDF with `text` in Helvetica, its xref table exact."""
    stream = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n"
            "%%EOF\n").encode()
    return bytes(out)


def test_a_pdfs_words_are_read_here_and_a_scan_has_none() -> None:
    assert readers.pdf_text(make_pdf("Spring concert March 12"), 1000) == (
        "Spring concert March 12")
    assert readers.pdf_text(make_pdf(""), 1000) == ""
    with pytest.raises(ReadFailed, match="PDF"):
        readers.pdf_text(b"%PDF-1.4 garbage", 1000)
