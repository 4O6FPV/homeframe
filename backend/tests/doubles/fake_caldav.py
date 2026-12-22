"""A CalDAV server in memory, for the tests of standalone/caldav.py.

Enough of RFC 4791 to stand in for iCloud, Nextcloud or Radicale: basic auth,
principal and calendar-home discovery (the home optionally on another host, as
iCloud does), collections with their properties, `calendar-query` REPORTs (by
UID, by component; a time range answers every event, which is what a server
may do), and PUT / DELETE with ETags (`If-Match`, `If-None-Match: *`).

    server = FakeCalDAV()
    server.add_calendar("family", name="Family")
    LocalSources(store, transport=server.transport)

Requests arrive on the checked address (standalone/ics.py pins it), so the
fake reads the host from the `Host` header. Every request is in `seen`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

import httpx

HOST = "dav.example.test"


@dataclass
class FakeCollection:
    path: str
    name: str
    colour: str = "#5bb98c"
    components: tuple[str, ...] = ("VEVENT",)
    writable: bool = True
    #: file name -> (etag, data)
    resources: dict[str, tuple[str, bytes]] = field(default_factory=dict)


class FakeCalDAV:
    def __init__(
        self,
        *,
        host: str = HOST,
        username: str = "sam@example.test",
        password: str = "abcd-efgh-ijkl-mnop",  # noqa: S107 - a made-up app password
        home_host: str = "",
        well_known_only: bool = False,
        root: str = "/dav/",
    ) -> None:
        self.host = host
        self.username = username
        self.password = password
        #: Where the calendars are kept when it is not `host` (iCloud's p42-caldav).
        self.home_host = home_host or host
        #: PROPFIND on "/" is refused: only /.well-known/caldav says where DAV is.
        self.well_known_only = well_known_only
        #: Where DAV is served (Nextcloud: "/remote.php/dav/").
        self.root = root
        #: Nextcloud's files, under `<root>files/`: path -> bytes; and its folders.
        self.files: dict[str, bytes] = {}
        self.folders: set[str] = set()
        #: Extra hrefs a files PROPFIND answers with, as a hostile server might.
        self.stray_hrefs: list[str] = []
        #: Extra folder hrefs a files PROPFIND answers with (another host, a loop).
        self.stray_folders: list[str] = []
        self.collections: dict[str, FakeCollection] = {}
        self.seen: list[httpx.Request] = []
        self._version = 0
        self.transport = httpx.MockTransport(self._answer)

    # --- what a test sets up and reads -----------------------------------------

    @property
    def home(self) -> str:
        return f"{self.root}calendars/sam/"

    def url(self, slug: str) -> str:
        return f"https://{self.home_host}{self.home}{slug}/"

    def add_calendar(
        self, slug: str, *, name: str = "", colour: str = "#5bb98c",
        components: tuple[str, ...] = ("VEVENT",), writable: bool = True,
    ) -> FakeCollection:
        path = f"{self.home}{slug}/"
        made = FakeCollection(path, name or slug.title(), colour, components, writable)
        self.collections[path] = made
        return made

    def put(self, slug: str, name: str, data: bytes | str) -> None:
        self._version += 1
        raw = data.encode() if isinstance(data, str) else data
        self.collections[f"{self.home}{slug}/"].resources[name] = (f'"v{self._version}"', raw)

    def texts(self, slug: str) -> list[str]:
        return [data.decode() for _etag, data in
                self.collections[f"{self.home}{slug}/"].resources.values()]

    def methods(self) -> list[str]:
        return [request.method for request in self.seen]

    # --- the server ----------------------------------------------------------------

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        host = request.headers.get("host", "").split(":")[0]
        if host not in (self.host, self.home_host):
            return httpx.Response(404)
        expected = httpx.BasicAuth(self.username, self.password)._auth_header
        if request.headers.get("authorization") != expected:
            return httpx.Response(401)
        path = request.url.path
        method = request.method
        if path == "/.well-known/caldav":
            return httpx.Response(301, headers={"location": self.root})
        if path.startswith(f"{self.root}files/"):
            return self._file(method, path, request)
        if method == "PROPFIND":
            return self._propfind(path, request.headers.get("depth", "0"), host)
        collection = self._collection_of(path)
        if collection is None:
            return httpx.Response(404)
        if method == "REPORT":
            return self._report(collection, request.content.decode())
        name = path[len(collection.path):]
        if method == "PUT":
            return self._put(collection, name, request)
        if method == "DELETE":
            return self._delete(collection, name, request)
        if method == "GET" and name in collection.resources:
            etag, data = collection.resources[name]
            return httpx.Response(200, content=data, headers={"etag": etag})
        return httpx.Response(404)

    def _collection_of(self, path: str) -> FakeCollection | None:
        for known, collection in self.collections.items():
            if path == known.rstrip("/") or path.startswith(known):
                return collection
        return None

    def _multistatus(self, responses: list[str]) -> httpx.Response:
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav" '
            'xmlns:a="http://apple.com/ns/ical/">' + "".join(responses) + "</d:multistatus>"
        )
        return httpx.Response(207, content=body.encode())

    @staticmethod
    def _response(href: str, props: str) -> str:
        return (
            f"<d:response><d:href>{escape(href)}</d:href><d:propstat><d:prop>{props}</d:prop>"
            "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
        )

    def _collection_props(self, collection: FakeCollection) -> str:
        comps = "".join(f'<c:comp name="{name}"/>' for name in collection.components)
        privileges = "<d:privilege><d:read/></d:privilege>"
        if collection.writable:
            privileges += "<d:privilege><d:write/></d:privilege>"
        return (
            "<d:resourcetype><d:collection/><c:calendar/></d:resourcetype>"
            f"<d:displayname>{escape(collection.name)}</d:displayname>"
            f"<a:calendar-color>{collection.colour}FF</a:calendar-color>"
            f"<c:supported-calendar-component-set>{comps}</c:supported-calendar-component-set>"
            f"<d:current-user-privilege-set>{privileges}</d:current-user-privilege-set>"
        )

    def _propfind(self, path: str, depth: str, host: str) -> httpx.Response:
        principal = f"{self.root}principals/sam/"
        if path in ("", "/"):
            if self.well_known_only:
                return httpx.Response(405)
            path = self.root
        if path == self.root:
            return self._multistatus([self._response(
                self.root,
                f"<d:current-user-principal><d:href>{principal}</d:href>"
                "</d:current-user-principal><d:resourcetype><d:collection/></d:resourcetype>",
            )])
        if path == principal:
            home = self.home if self.home_host == self.host else (
                f"https://{self.home_host}:443{self.home}"
            )
            return self._multistatus([self._response(
                principal,
                f"<c:calendar-home-set><d:href>{home}</d:href></c:calendar-home-set>",
            )])
        if path == self.home:
            if host != self.home_host:
                return httpx.Response(404)
            listed = [self._response(
                self.home, "<d:resourcetype><d:collection/></d:resourcetype>")]
            if depth != "0":
                # An inbox beside the calendars, as real servers have: not a calendar.
                listed.append(self._response(
                    self.home + "inbox/", "<d:resourcetype><d:collection/></d:resourcetype>"))
                listed += [
                    self._response(c.path, self._collection_props(c))
                    for c in self.collections.values()
                ]
            return self._multistatus(listed)
        collection = self._collection_of(path)
        if collection is not None:
            return self._multistatus(
                [self._response(collection.path, self._collection_props(collection))])
        return httpx.Response(404)

    def _report(self, collection: FakeCollection, query: str) -> httpx.Response:
        uid = re.search(r"<c:text-match[^>]*>([^<]*)</c:text-match>", query)
        component = "VTODO" if 'comp-filter name="VTODO"' in query else "VEVENT"
        out = []
        for name, (etag, data) in collection.resources.items():
            text = data.decode()
            if f"BEGIN:{component}" not in text:
                continue
            if uid is not None and f"UID:{uid.group(1)}" not in text:
                continue
            out.append(self._response(
                collection.path + name,
                f"<d:getetag>{escape(etag)}</d:getetag>"
                f"<c:calendar-data>{escape(text)}</c:calendar-data>",
            ))
        return self._multistatus(out)

    def _put(self, collection: FakeCollection, name: str, request: httpx.Request
             ) -> httpx.Response:
        if not collection.writable:
            return httpx.Response(403)
        existing = collection.resources.get(name)
        if request.headers.get("if-none-match") == "*" and existing is not None:
            return httpx.Response(412)
        wanted = request.headers.get("if-match")
        if wanted is not None and (existing is None or existing[0] != wanted):
            return httpx.Response(412)
        self._version += 1
        etag = f'"v{self._version}"'
        collection.resources[name] = (etag, request.content)
        return httpx.Response(204 if existing else 201, headers={"etag": etag})

    def _delete(self, collection: FakeCollection, name: str, request: httpx.Request
                ) -> httpx.Response:
        if not collection.writable:
            return httpx.Response(403)
        existing = collection.resources.get(name)
        if existing is None:
            return httpx.Response(404)
        wanted = request.headers.get("if-match")
        if wanted is not None and existing[0] != wanted:
            return httpx.Response(412)
        del collection.resources[name]
        return httpx.Response(204)

    def _file(self, method: str, path: str, request: httpx.Request) -> httpx.Response:
        """Nextcloud's WebDAV files: folders are made one level at a time."""
        where = path.rstrip("/")
        parent = where.rsplit("/", 1)[0]
        user_root = f"{self.root}files/{self.username}"
        if not where.startswith(user_root):
            return httpx.Response(404)
        if parent != user_root and parent not in self.folders and where != user_root:
            return httpx.Response(409)
        if method == "MKCOL":
            if where in self.folders or where == user_root:
                return httpx.Response(405)
            self.folders.add(where)
            return httpx.Response(201)
        if method == "PUT":
            if request.headers.get("if-none-match") == "*" and where in self.files:
                return httpx.Response(412)
            self.files[where] = request.content
            return httpx.Response(201)
        if method == "GET":
            if where in self.files:
                return httpx.Response(200, content=self.files[where])
            return httpx.Response(404)
        if method == "PROPFIND":
            return self._list_files(where, request.headers.get("depth", "0"))
        return httpx.Response(405)

    def add_file(self, path: str, data: bytes) -> str:
        """A file in the user's Nextcloud (`Photos/Frame/one.jpg`), its folders made."""
        parts = path.strip("/").split("/")
        user_root = f"{self.root}files/{self.username}"
        for depth in range(1, len(parts)):
            self.folders.add(user_root + "/" + "/".join(parts[:depth]))
        where = user_root + "/" + "/".join(parts)
        self.files[where] = data
        return where

    def _list_files(self, where: str, depth: str) -> httpx.Response:
        """Nextcloud's PROPFIND on a folder: itself, and with Depth 1 what is in it."""
        import hashlib
        from urllib.parse import quote

        user_root = f"{self.root}files/{self.username}"
        if where != user_root and where not in self.folders:
            return httpx.Response(404)
        folder = "<d:resourcetype><d:collection/></d:resourcetype>"
        responses = [self._response(quote(where) + "/", folder)]
        if depth == "1":
            for sub in sorted(self.folders):
                if sub.rsplit("/", 1)[0] == where:
                    responses.append(self._response(quote(sub) + "/", folder))
            for path, data in sorted(self.files.items()):
                if path.rsplit("/", 1)[0] != where:
                    continue
                ext = path.rsplit(".", 1)[-1].lower()
                kind = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
                        "pdf": "application/pdf"}.get(ext, "application/octet-stream")
                etag = hashlib.sha256(data).hexdigest()[:16]
                responses.append(self._response(quote(path), (
                    f"<d:resourcetype/><d:getcontenttype>{kind}</d:getcontenttype>"
                    f'<d:getetag>"{etag}"</d:getetag>'
                    f"<d:getcontentlength>{len(data)}</d:getcontentlength>")))
            for href in self.stray_hrefs:
                responses.append(self._response(href, (
                    "<d:resourcetype/><d:getcontenttype>image/jpeg</d:getcontenttype>")))
            for href in self.stray_folders:
                responses.append(self._response(href, folder))
        return self._multistatus(responses)
