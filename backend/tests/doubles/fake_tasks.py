"""Todoist and Microsoft Graph (To Do) in memory, for the tests of
standalone/tasks.py.

    todoist = FakeTodoist()
    todoist.project("Groceries", ["Milk"])
    LocalSources(store, transport=todoist.transport)

Both answer on their real host names (the tests resolve every name to a public
address; standalone/ics.py then pins the request to it and names the host in
the `Host` header, which is what these read). A wrong token is 401. Every
request is in `seen`. `down` answers 503 to everything; `lose_answers` makes
each write and then answers 503, as when the answer is lost on the way back.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

TODOIST_TOKEN = "0123456789abcdef0123456789abcdef01234567"  # gitleaks:allow (made up)  # noqa: S105
GRAPH_TOKEN = "graph-access-token"  # noqa: S105 - made up


def _host(request: httpx.Request) -> str:
    return request.headers.get("host", "").split(":")[0]


def _body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content) if request.content else {}


class FakeTodoist:
    """api.todoist.com/api/v1: projects and tasks, paged with a cursor."""

    def __init__(self, token: str = TODOIST_TOKEN, page: int = 200) -> None:
        self.token = token
        self.page = page
        self.projects: dict[str, str] = {}
        #: task id -> {"content", "project_id", "checked"}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.seen: list[httpx.Request] = []
        self.down = False
        self.lose_answers = False
        self._next = 1000
        self.transport = httpx.MockTransport(self._answer)

    @staticmethod
    def _fields(body: dict[str, Any]) -> dict[str, Any]:
        """A request's fields as Todoist keeps them (`due_date` -> `due`)."""
        out = {k: v for k, v in body.items()
               if k not in ("due_date", "due_datetime", "due_string")}
        if body.get("due_date"):
            out["due"] = {"date": body["due_date"], "datetime": None}
        if body.get("due_datetime"):
            out["due"] = {"date": body["due_datetime"][:10], "datetime": body["due_datetime"]}
        if body.get("due_string") == "no date":
            out["due"] = None
        return out

    def project(self, name: str, tasks: list[str] | None = None) -> str:
        self._next += 1
        project_id = f"p{self._next}"
        self.projects[project_id] = name
        for content in tasks or []:
            self.task(project_id, content)
        return project_id

    def task(self, project_id: str, content: str, **extra: Any) -> str:
        """`extra`: what else Todoist keeps on a task (`due`, `priority`, `parent_id`)."""
        self._next += 1
        task_id = f"t{self._next}"
        self.tasks[task_id] = {"content": content, "project_id": project_id, "checked": False,
                               **extra}
        return task_id

    def open(self, project_id: str) -> list[str]:
        return [t["content"] for t in self.tasks.values()
                if t["project_id"] == project_id and not t["checked"]]

    def _paged(self, items: list[dict[str, Any]], request: httpx.Request) -> httpx.Response:
        start = int(request.url.params.get("cursor") or 0)
        end = start + self.page
        return httpx.Response(200, json={
            "results": items[start:end], "next_cursor": str(end) if end < len(items) else None})

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if _host(request) != "api.todoist.com":
            return httpx.Response(404)
        self.seen.append(request)
        if self.down:
            return httpx.Response(503)
        answer = self._serve(request)
        if self.lose_answers and request.method != "GET":
            return httpx.Response(503)
        return answer

    def _serve(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401)
        path = request.url.path.removeprefix("/api/v1")
        method = request.method
        if (method, path) == ("GET", "/projects"):
            return self._paged([{"id": i, "name": n} for i, n in self.projects.items()], request)
        if (method, path) == ("GET", "/tasks"):
            wanted = request.url.params.get("project_id")
            return self._paged(
                [{"id": i, **t} for i, t in self.tasks.items()
                 if t["project_id"] == wanted and not t["checked"]], request)
        if (method, path) == ("POST", "/tasks"):
            body = self._fields(_body(request))
            task_id = self.task(body.pop("project_id"), body.pop("content"), **body)
            return httpx.Response(200, json={"id": task_id, **self.tasks[task_id]})
        parts = path.strip("/").split("/")
        if parts[0] != "tasks" or len(parts) < 2 or parts[1] not in self.tasks:
            return httpx.Response(404)
        task = self.tasks[parts[1]]
        if method == "DELETE":
            del self.tasks[parts[1]]
            return httpx.Response(204)
        if method == "POST" and len(parts) == 3 and parts[2] in ("close", "reopen"):
            task["checked"] = parts[2] == "close"
            return httpx.Response(204)
        if method == "POST" and len(parts) == 3 and parts[2] == "move":
            body = _body(request)
            task["parent_id"] = body.get("parent_id")
            return httpx.Response(204)
        if method == "POST" and len(parts) == 2:
            task.update(self._fields(_body(request)))
            return httpx.Response(200, json={"id": parts[1], **task})
        return httpx.Response(405)


class FakeGraphToDo:
    """graph.microsoft.com/v1.0/me/todo: lists and their tasks."""

    def __init__(self, token: str = GRAPH_TOKEN) -> None:
        self.token = token
        self.lists: dict[str, str] = {}
        #: task id -> {"title", "list", "status"}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.seen: list[httpx.Request] = []
        self._next = 0
        self.transport = httpx.MockTransport(self._answer)

    def list_(self, name: str, tasks: list[str] | None = None) -> str:
        self._next += 1
        list_id = f"L{self._next}=="
        self.lists[list_id] = name
        for title in tasks or []:
            self.task(list_id, title)
        return list_id

    def task(self, list_id: str, title: str, **extra: Any) -> str:
        """`extra`: what else To Do keeps on a task (`dueDateTime`, `importance`)."""
        self._next += 1
        task_id = f"T{self._next}=="
        self.tasks[task_id] = {"title": title, "list": list_id, "status": "notStarted", **extra}
        return task_id

    def open(self, list_id: str) -> list[str]:
        return [t["title"] for t in self.tasks.values()
                if t["list"] == list_id and t["status"] != "completed"]

    def _answer(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if _host(request) != "graph.microsoft.com":
            return httpx.Response(404)
        if request.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"error": {"code": "InvalidAuthenticationToken"}})
        parts = request.url.path.removeprefix("/v1.0/me/todo/").strip("/").split("/")
        method = request.method
        if parts == ["lists"] and method == "GET":
            return httpx.Response(200, json={"value": [
                {"id": i, "displayName": n} for i, n in self.lists.items()]})
        if len(parts) < 3 or parts[0] != "lists" or parts[2] != "tasks":
            return httpx.Response(404)
        list_id = parts[1]
        if list_id not in self.lists:
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})
        if len(parts) == 3 and method == "GET":
            return httpx.Response(200, json={"value": [
                {"id": i, **{k: v for k, v in t.items() if k != "list"}}
                for i, t in self.tasks.items()
                if t["list"] == list_id and t["status"] != "completed"]})
        if len(parts) == 3 and method == "POST":
            body = _body(request)
            task_id = self.task(list_id, body.pop("title"), **body)
            return httpx.Response(201, json={"id": task_id, **self.tasks[task_id]})
        task = self.tasks.get(parts[3]) if len(parts) == 4 else None
        if task is None:
            return httpx.Response(404, json={"error": {"code": "ErrorItemNotFound"}})
        if method == "PATCH":
            task.update(_body(request))
            return httpx.Response(200, json={"id": parts[3], **task})
        if method == "DELETE":
            del self.tasks[parts[3]]
            return httpx.Response(204)
        return httpx.Response(405)


def together(*fakes: Any) -> httpx.MockTransport:
    """One transport for several fakes: each answers for its own host, and the
    first answer that is not a 404 is the answer."""

    def answer(request: httpx.Request) -> httpx.Response:
        for fake in fakes:
            response = fake._answer(request)
            if response.status_code != 404:
                return response
        return httpx.Response(404)

    return httpx.MockTransport(answer)
