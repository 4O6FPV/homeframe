"""The test suite builds each route's request state once per worker and gives
every app its own copy (tests/conftest.py). This holds that copy to what
FastAPI builds itself, and to each app keeping its own overrides."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi import routing as fastapi_routing
from fastapi.testclient import TestClient

from homeframe.app import create_app
from homeframe.core.settings import Settings

STATE = fastapi_routing._tests_shared_route_state  # type: ignore[attr-defined]

# What a request is routed and answered by. The objects behind `dependant` and
# the fields are compared by what they describe: FastAPI gives them no equality.
PLAIN = (
    "path", "path_format", "name", "methods", "unique_id", "status_code", "tags",
    "summary", "description", "response_description", "deprecated", "operation_id",
    "include_in_schema", "response_class", "response_model", "responses",
    "response_model_include", "response_model_exclude", "response_model_by_alias",
    "response_model_exclude_unset", "response_model_exclude_defaults",
    "response_model_exclude_none", "strict_content_type", "is_sse_stream", "is_json_stream",
    "_embed_body_fields", "dependencies", "openapi_extra", "stream_item_type", "endpoint",
)


def _field(field) -> object:
    if field is None:
        return None
    return (field.name, field.alias, repr(field.field_info), field.mode)


def _dependant(dep) -> object:
    return (
        dep.call, dep.name, dep.path, dep.use_cache, dep.scope,
        [_field(f) for f in dep.path_params], [_field(f) for f in dep.query_params],
        [_field(f) for f in dep.header_params], [_field(f) for f in dep.cookie_params],
        [_field(f) for f in dep.body_params],
        dep.request_param_name, dep.websocket_param_name, dep.http_connection_param_name,
        dep.response_param_name, dep.background_tasks_param_name,
        dep.security_scopes_param_name,
        [_dependant(d) for d in dep.dependencies],
    )


def _described(context) -> dict[str, object]:
    out = {name: getattr(context, name) for name in PLAIN}
    out["path_regex"] = context.path_regex.pattern
    out["param_convertors"] = {k: type(v) for k, v in context.param_convertors.items()}
    out["dependant"] = _dependant(context.dependant)
    out["body_field"] = _field(context.body_field)
    out["response_field"] = _field(context.response_field)
    out["stream_item_field"] = _field(context.stream_item_field)
    out["response_fields"] = {k: _field(v) for k, v in context.response_fields.items()}
    return out


def _api_routes(included):
    """Every API route under an included router, with the include it was built for."""
    for candidate in included.effective_candidates():
        if isinstance(candidate, fastapi_routing._IncludedRouter):
            yield from _api_routes(candidate)
        elif isinstance(candidate.original_route, fastapi_routing.APIRoute):
            yield candidate, included.include_context


def _all_api_routes(app: FastAPI):
    for route in app.router.routes:
        if isinstance(route, fastapi_routing._IncludedRouter):
            yield from _api_routes(route)


def test_the_suite_shares_route_state() -> None:
    """A FastAPI release that moves the hook leaves every test green and slow
    (seconds of setup each). Say so here instead."""
    assert STATE["installed"], "tests/conftest.py could not share route state: FastAPI moved"


def test_a_later_app_gets_what_fastapi_would_build(tmp_path: Path) -> None:
    first = create_app(Settings(data_dir=tmp_path / "first"))
    list(_all_api_routes(first))
    hits = STATE["hits"]
    app = create_app(Settings(data_dir=tmp_path / "second"))
    routes = list(_all_api_routes(app))
    assert len(routes) > 500
    # Every one of them was a copy of what the first app (or an earlier test) built.
    assert STATE["hits"] - hits == len(routes)
    fastapi_builds = STATE["fastapi"]
    earlier = {id(context) for context, _ in _all_api_routes(first)}
    for context, include_context in routes:
        assert id(context) not in earlier
        assert context.dependency_overrides_provider is app
        own = fastapi_builds(original_route=context.original_route,
                             include_context=include_context)
        assert own.dependency_overrides_provider is app
        assert _described(context) == _described(own), context.path


def test_each_app_keeps_its_own_overrides() -> None:
    def who() -> str:
        return "the route's own"

    router = APIRouter()

    @router.get("/who")
    def read(name: str = Depends(who)) -> dict[str, str]:
        return {"who": name}

    plain, overridden, after = FastAPI(), FastAPI(), FastAPI()
    for app in (plain, overridden, after):
        app.include_router(router, prefix="/api")
    overridden.dependency_overrides[who] = lambda: "the second app's"
    assert TestClient(plain).get("/api/who").json() == {"who": "the route's own"}
    assert TestClient(overridden).get("/api/who").json() == {"who": "the second app's"}
    assert TestClient(after).get("/api/who").json() == {"who": "the route's own"}


def test_the_same_router_included_another_way_is_built_again() -> None:
    router = APIRouter()

    @router.get("/thing")
    def thing() -> dict[str, bool]:
        return {"ok": True}

    one, other = FastAPI(), FastAPI()
    one.include_router(router, prefix="/a")
    other.include_router(router, prefix="/b")
    assert TestClient(one).get("/a/thing").status_code == 200
    assert TestClient(other).get("/b/thing").status_code == 200
    assert TestClient(other).get("/a/thing").status_code == 404
    assert TestClient(one).get("/b/thing").status_code == 404
