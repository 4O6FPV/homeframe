"""The feature routers (api/routers.py) are listed in alphabetical order, one a
line, so two branches adding one rarely conflict. That is only safe while the
order never matters: no two of them may answer the same request."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
from itertools import combinations

from fastapi import FastAPI
from starlette.routing import BaseRoute

from homeframe.api import routers
from homeframe.auth import router as auth_router


def _segments(path: str) -> list[str]:
    return path.split("/")


def _may_match_the_same_path(a: str, b: str) -> bool:
    """Could one request path match both templates? A parameter counts as
    matching anything, so this errs toward saying yes."""
    sa, sb = _segments(a), _segments(b)
    for x, y in zip(sa, sb, strict=False):
        if ":path}" in x or ":path}" in y:
            return True
        if "{" in x or "{" in y:
            continue
        if x != y:
            return False
    return len(sa) == len(sb)


def _kind(route: BaseRoute) -> set[str]:
    return set(getattr(route, "methods", None) or {"WEBSOCKET"})


def _flat(routes: Iterable[BaseRoute], prefix: str = "") -> Iterator[tuple[str, BaseRoute]]:
    """Each route with its full path. FastAPI keeps a router included in another
    as one entry (the router and the prefix it was included under), not its routes."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is None:
            yield prefix + route.path, route
        else:
            yield from _flat(inner.routes, prefix + route.include_context.prefix)


def _clash(a: tuple[str, BaseRoute], b: tuple[str, BaseRoute]) -> bool:
    return bool(_kind(a[1]) & _kind(b[1])) and _may_match_the_same_path(a[0], b[0])


def test_same_path_check() -> None:
    assert _may_match_the_same_path("/api/lists/{list_id}", "/api/lists/settings")
    assert _may_match_the_same_path("/api/files/{rest:path}", "/api/files/a/b/c")
    assert not _may_match_the_same_path("/api/lists/{list_id}", "/api/lists/{list_id}/items")
    assert not _may_match_the_same_path("/api/lists", "/api/meals")


def test_names_are_in_alphabetical_order_and_listed_once() -> None:
    assert list(routers.NAMES) == sorted(set(routers.NAMES))


def test_no_two_listed_routers_answer_the_same_request() -> None:
    listed = [("auth (app.py, before the list)", auth_router.router)]
    listed += list(zip(routers.NAMES, routers.ROUTERS, strict=True))
    flat = [(name, list(_flat(router.routes))) for name, router in listed]
    assert all(routes for _, routes in flat)
    clashes = [
        f"{na}: {sorted(_kind(ra[1]))} {ra[0]}  <>  {nb}: {sorted(_kind(rb[1]))} {rb[0]}"
        for (na, a), (nb, b) in combinations(flat, 2)
        for ra in a for rb in b if _clash(ra, rb)
    ]
    assert not clashes, (
        "these routers would depend on their order; include the later one in app.py instead:\n"
        + "\n".join(clashes))


def test_no_router_is_included_twice(app: FastAPI) -> None:
    seen = Counter(
        (path, tuple(sorted(_kind(r))), getattr(r, "endpoint", None))
        for path, r in _flat(app.router.routes)
    )
    assert len(seen) > 100
    twice = [f"{sorted(kind)} {path}" for (path, kind, _), n in seen.items() if n > 1]
    assert not twice, "included more than once:\n" + "\n".join(twice)
