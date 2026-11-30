"""A service's refusal, said without HTTP.

The routes translate HTTP and the services hold the logic (panels/, tv/), so a
service cannot raise an `HTTPException` — but its callers still need to know
*what kind* of no it was: the panel is not there, the request conflicts with
what is, the input is wrong, the device did not answer. Each kind carries the
status a route says it as; `app.py` maps every one the same way, with its
detail as `{"detail": ...}`, exactly as an `HTTPException` would have been.
"""

from __future__ import annotations

from http import HTTPStatus


class ServiceError(Exception):
    """Refused, with a sentence for the person who asked."""

    status: HTTPStatus = HTTPStatus.BAD_REQUEST

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class BadRequest(ServiceError):
    status = HTTPStatus.BAD_REQUEST


class NotFound(ServiceError):
    status = HTTPStatus.NOT_FOUND


class Conflict(ServiceError):
    status = HTTPStatus.CONFLICT


class TooLarge(ServiceError):
    status = HTTPStatus.REQUEST_ENTITY_TOO_LARGE


class Invalid(ServiceError):
    status = HTTPStatus.UNPROCESSABLE_ENTITY


class Unreachable(ServiceError):
    """A device we asked did not answer: its problem, not ours (a bad gateway)."""

    status = HTTPStatus.BAD_GATEWAY


class Unavailable(ServiceError):
    status = HTTPStatus.SERVICE_UNAVAILABLE
