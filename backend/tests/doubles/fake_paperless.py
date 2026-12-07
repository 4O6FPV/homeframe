"""Paperless-ngx's REST API in memory, for the tests of standalone/paperless.py.

    server = FakePaperless()
    server.document("School letter", PDF, tags=["Homeframe inbox"])

Token auth (`Authorization: Token ...`), tags (found by name, made on POST),
`post_document` (a multipart upload with a title and tag ids), documents by
tag and a document's download. A wrong token is 401. Requests arrive on the
checked address, so the host is read from the `Host` header.
"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

HOST = "paperless.example.test"
TOKEN = "f0e1d2c3b4a5968778695a4b3c2d1e0f12345678"  # gitleaks:allow (made up)  # noqa: S105
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


class FakePaperless:
    def __init__(self, *, host: str = HOST, token: str = TOKEN) -> None:
        self.host = host
        self.token = token
        self.url = f"http://{host}:8000"
        self.tags: dict[int, str] = {}
        #: id -> {"title", "tags": [ids], "data", "filename", "content_type"}
        self.documents: dict[int, dict[str, Any]] = {}
        self.seen: list[httpx.Request] = []
        self._next = 0
        self.transport = httpx.MockTransport(self._answer)

    def tag(self, name: str) -> int:
        for tag_id, known in self.tags.items():
            if known.lower() == name.lower():
                return tag_id
        self._next += 1
        self.tags[self._next] = name
        return self._next

    def document(self, title: str, data: bytes = PDF, *, tags: list[str] | None = None) -> int:
        self._next += 1
        self.documents[self._next] = {
            "title": title, "tags": [self.tag(t) for t in tags or []], "data": data,
            "filename": f"{title}.pdf", "content_type": "application/pdf",
        }
        return self._next

    def tag_names(self, document_id: int) -> list[str]:
        return sorted(self.tags[t] for t in self.documents[document_id]["tags"])

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if request.headers.get("host", "").split(":")[0] != self.host:
            return httpx.Response(404)
        if request.headers.get("authorization") != f"Token {self.token}":
            return httpx.Response(401, json={"detail": "Invalid token."})
        path, method, params = request.url.path, request.method, request.url.params
        if path == "/api/tags/" and method == "GET":
            wanted = (params.get("name__iexact") or "").lower()
            found = [{"id": i, "name": n} for i, n in self.tags.items()
                     if not wanted or n.lower() == wanted]
            return httpx.Response(200, json={"count": len(found), "results": found})
        if path == "/api/tags/" and method == "POST":
            name = json.loads(request.content)["name"]
            return httpx.Response(201, json={"id": self.tag(name), "name": name})
        if path == "/api/documents/post_document/" and method == "POST":
            return self._upload(request)
        if path == "/api/documents/" and method == "GET":
            tag_id = int(params.get("tags__id__all") or 0)
            found = [{"id": i, "title": d["title"]} for i, d in self.documents.items()
                     if tag_id in d["tags"]]
            found.reverse()  # newest first
            return httpx.Response(200, json={"count": len(found), "results": found})
        match = re.fullmatch(r"/api/documents/(\d+)/download/", path)
        if match and method == "GET" and int(match.group(1)) in self.documents:
            return httpx.Response(200, content=self.documents[int(match.group(1))]["data"])
        return httpx.Response(404)

    def _upload(self, request: httpx.Request) -> httpx.Response:
        kind = request.headers.get("content-type", "")
        boundary = kind.partition("boundary=")[2].encode()
        if not kind.startswith("multipart/form-data") or not boundary:
            return httpx.Response(400)
        made: dict[str, Any] = {"title": "", "tags": [], "data": b"", "filename": "",
                                "content_type": ""}
        for part in request.content.split(b"--" + boundary)[1:-1]:
            # Exactly the framing CRLFs: a file may end in a newline of its own.
            head, _, body = part.removeprefix(b"\r\n").removesuffix(b"\r\n").partition(
                b"\r\n\r\n")
            headers = head.decode()
            name = re.search(r'name="([^"]+)"', headers).group(1)
            if name == "document":
                made["data"] = body
                made["filename"] = re.search(r'filename="([^"]*)"', headers).group(1)
                made["content_type"] = re.search(r"Content-Type: (\S+)", headers).group(1)
            elif name == "tags":
                made["tags"].append(int(body))
            elif name == "title":
                made["title"] = body.decode()
        if not made["data"]:
            return httpx.Response(400, json={"document": ["No file was submitted."]})
        self._next += 1
        self.documents[self._next] = made
        return httpx.Response(200, json="3f2b8a52-1c5e-4d3a-9b9e-000000000001")
