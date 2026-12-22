"""OAuth sign-in for MCP clients, over HTTP (automation/oauth.py has the rules;
docs/AUTOMATION-API.md, "Signing in with OAuth"). MCP authorization, revision
2026-07-28: Homeframe is the MCP server's own authorization server.

    GET  /.well-known/oauth-protected-resource[/api/mcp]   where to sign in (RFC 9728)
    GET  /.well-known/oauth-authorization-server           how (RFC 8414)
    POST /api/oauth/register      dynamic registration (RFC 7591), for older clients
    GET  /api/oauth/authorize     the consent page, for a signed-in admin
    POST /api/oauth/authorize     the admin's answer: connect or cancel
    POST /api/oauth/token         a code (with its PKCE proof) or a refresh token for tokens
    DELETE /api/automation/assistants/{id}    the admin disconnects one

All of it answers 404 while AI assistants are switched off in Features, before
the first admin exists, and at an address Homeframe will not put its name to
(`oauth.base_url`).

Only an admin's signed-in browser can approve, and nothing is fetched for
anybody else. The consent page is plain markup with no script; its form
carries a one-time value made for that admin and that request, so another
site cannot post an approval, and the page may not be framed.
"""

from __future__ import annotations

import json
import re
import secrets
from html import escape
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from homeframe.api.automation_keys import MCP_PATH, mcp_enabled
from homeframe.api.pages import page_html
from homeframe.auth.deps import (
    _client_ip,
    current_user,
    get_context,
    require_admin,
    ws_origin_allowed,
)
from homeframe.auth.oidc_logout import session_digest
from homeframe.auth.users import User
from homeframe.automation import oauth
from homeframe.automation import scopes as scope_catalog
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger
from homeframe.storage.oauth_grants import (
    MAX_PARKED_PER_ADDRESS,
    PENDING_SECONDS,
    Approved,
    same_text,
)

log = get_logger(__name__)

router = APIRouter(tags=["oauth"])

#: A token or registration request's body: a few short fields.
MAX_BODY = 16 * 1024
#: The authorization request's fields, and how long each may be.
_FIELDS = {
    "response_type": 32, "client_id": oauth.MAX_CLIENT_ID, "redirect_uri": oauth.MAX_URI,
    "scope": 512, "state": 2048, "code_challenge": 128, "code_challenge_method": 16,
    "resource": oauth.MAX_URI,
}
_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    # same-origin, never no-referrer: under no-referrer a browser sends the
    # consent form with `Origin: null`, which is refused below as it must be.
    "Referrer-Policy": "same-origin",
    # Never in a frame, anybody's: an approval must be a click on this page.
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'self'; img-src 'self'; font-src 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    ),
}
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
_SLOT = re.compile(r"__([A-Z_]+)__")
#: Holds the request parked while somebody signs in. A cookie, not a value in
#: the address: it stays out of logs, history and the Referer header.
PARKED_COOKIE = "hf_oauth_request"
RESUME = "resume"


async def _body(request: Request, limit: int = MAX_BODY) -> bytes | None:
    """The request's body, or None when it is (or says it is) over `limit`:
    read in pieces and dropped at the limit, never held whole first."""
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > limit):
        return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


# --- which address, and whether at all -------------------------------------------------------


def base_or_none(request: Request, ctx: AppContext) -> str | None:
    """This server's OAuth address, when OAuth is offered here at all."""
    if ctx.is_first_run or not mcp_enabled(request, ctx):
        return None
    return oauth.base_url(request, ctx)


def resource_of(base: str) -> str:
    return base + MCP_PATH


def resource_metadata_url(base: str) -> str:
    return base + oauth.RESOURCE_METADATA_PATH


def _base(request: Request, ctx: AppContext = Depends(get_context)) -> str:
    base = base_or_none(request, ctx)
    if base is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    return base


# --- discovery -------------------------------------------------------------------------------


@router.get(oauth.RESOURCE_METADATA_PATH)
@router.get(oauth.RESOURCE_METADATA_PATH + MCP_PATH)
def resource_metadata(base: str = Depends(_base)) -> JSONResponse:
    return JSONResponse(
        {
            "resource": resource_of(base),
            "authorization_servers": [base],
            # What a new key gets: the least an assistant is useful with. The
            # rest is ticked by the admin on the consent page.
            "scopes_supported": list(scope_catalog.DEFAULT_SCOPES),
            "bearer_methods_supported": ["header"],
            "resource_name": "Homeframe",
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get(oauth.SERVER_METADATA_PATH)
def server_metadata(base: str = Depends(_base)) -> JSONResponse:
    return JSONResponse(
        {
            "issuer": base,
            "authorization_endpoint": base + oauth.AUTHORIZE_PATH,
            "token_endpoint": base + oauth.TOKEN_PATH,
            "registration_endpoint": base + oauth.REGISTER_PATH,
            "response_types_supported": ["code"],
            "response_modes_supported": ["query"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": [scope.id for scope in scope_catalog.SCOPES],
            "client_id_metadata_document_supported": True,
            "authorization_response_iss_parameter_supported": True,
        },
        headers={"Cache-Control": "no-store"},
    )


# --- dynamic registration (RFC 7591) ---------------------------------------------------------


def _problem(error: str, description: str, code: int = 400, **headers: str) -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description},
        status_code=code, headers={**_NO_STORE, **headers},
    )


@router.post(oauth.REGISTER_PATH)
async def register(
    request: Request, ctx: AppContext = Depends(get_context), _on: str = Depends(_base)
) -> JSONResponse:
    """Give a client an id for its name and redirect addresses. Nothing is
    stored: the id is the registration, signed, so registering costs this
    server no disk and there is nothing to clean up."""
    client = _client_ip(request)
    if not ctx.oauth.registrations.check(client):
        return _problem(
            "temporarily_unavailable", "Too many registrations; wait a few minutes.", 429,
            **{"Retry-After": str(max(1, ctx.oauth.registrations.retry_after(client)))},
        )
    raw = await _body(request)
    if raw is None:
        return _problem("invalid_client_metadata", "The registration is too big.", 413)
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):  # not JSON, or nested too deep to read
        body = None
    if not isinstance(body, dict):
        return _problem("invalid_client_metadata", "Send a JSON object.")
    uris = body.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > oauth.MAX_REDIRECT_URIS:
        return _problem(
            "invalid_redirect_uri",
            f"Give 1 to {oauth.MAX_REDIRECT_URIS} redirect_uris.",
        )
    if not all(oauth.valid_redirect_uri(uri) for uri in uris):
        return _problem(
            "invalid_redirect_uri",
            "Every redirect URI must be https, or http on localhost, 127.0.0.1 or [::1], "
            "with no fragment.",
        )
    grant_types = body.get("grant_types")
    if grant_types is not None and (
        not isinstance(grant_types, list) or "authorization_code" not in grant_types
    ):
        return _problem("invalid_client_metadata", "Only the authorization code flow is offered.")
    try:
        made = ctx.oauth.clients.register(oauth.clean_name(body.get("client_name")), uris)
    except oauth.ClientError as exc:
        # The reason stays in the log: an answer never carries an exception's words.
        log.info("oauth_register_refused", why=str(exc))
        return _problem("invalid_redirect_uri", "The redirect addresses were not accepted.")
    return JSONResponse(
        {
            "client_id": made.client_id,
            "client_name": made.name,
            "redirect_uris": list(made.redirect_uris),
            # A public client, whatever was asked: PKCE is its proof.
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
        status_code=status.HTTP_201_CREATED, headers=_NO_STORE,
    )


# --- the consent page ------------------------------------------------------------------------


def _page(name: str, code: int = 200, **slots: str) -> HTMLResponse:
    """A page from homeframe/pages with its `__SLOT__`s filled, in one pass, so
    a value is never read as a slot. Values are markup: escape what is not."""
    html = _SLOT.sub(lambda match: slots.get(match.group(1), ""), page_html(name))
    return HTMLResponse(html, status_code=code, headers=_PAGE_HEADERS)


def _message(title: str, text: str, code: int = 400) -> HTMLResponse:
    return _page("oauth-message.html", code, TITLE=escape(title), TEXT=escape(text))


def _back(redirect_uri: str, base: str, **params: str | None) -> RedirectResponse:
    """Send the browser back to the client, with `iss` (RFC 9207)."""
    sent = {key: value for key, value in params.items() if value}
    sent["iss"] = base
    return RedirectResponse(
        oauth.with_params(redirect_uri, sent), status_code=303, headers=_NO_STORE
    )


def _fields(source: Any) -> dict[str, str] | None:
    """The authorization request's known fields, or None when one is repeated
    or too long (OAuth: a repeated parameter is an invalid request)."""
    out: dict[str, str] = {}
    for key, limit in _FIELDS.items():
        values = source.getlist(key) if hasattr(source, "getlist") else [source.get(key)]
        values = [value for value in values if value is not None]
        if len(values) > 1 or (values and len(values[0]) > limit):
            return None
        if values and values[0] != "":
            out[key] = values[0]
    return out


def _scope_rows(asked: list[str], *, ticked_all: bool = False) -> str:
    """One row per scope the client asked for, and no other: the approver may
    untick, never add (`decide` holds the answer to the same list)."""
    rows = []
    for scope in scope_catalog.SCOPES:
        if scope.id not in asked:
            continue
        ticked = scope.default or ticked_all
        note = (
            ' <span class="asked">The assistant asked for this.</span>'
            if not scope.default else ""
        )
        rows.append(
            f'<label class="scope"><input type="checkbox" name="scope" value="{escape(scope.id)}"'
            f'{" checked" if ticked else ""}> <span><strong>{escape(scope.label)}</strong>'
            f'<small>{escape(scope.hint)}{note}</small></span></label>'
        )
    return "".join(rows)


@router.get(oauth.AUTHORIZE_PATH, response_class=HTMLResponse, response_model=None)
async def authorize(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> Response:
    base = base_or_none(request, ctx)
    if base is None:
        return _message(
            "Not available here",
            "AI assistants are switched off in this Homeframe, or this is not an address it "
            "answers to. An admin can turn them on under Features → AI assistants, and add "
            "this name under Settings → Network.",
            404,
        )
    # Only somebody not signed in is counted: an admin's own consent page is
    # never refused because of what other visitors from the same address did.
    if user is None and not ctx.oauth.authorizations.check(_client_ip(request)):
        return _message("Too many requests", "Wait a minute, then connect again.", 429)

    if RESUME in request.query_params:
        # Back from the sign-in page: the request that was parked before it,
        # named by this browser's cookie. It works once.
        parked = ctx.oauth.grants.parked.take(request.cookies.get(PARKED_COOKIE) or "")
        if parked is None:
            response = _message(
                "This request ran out",
                "Go back to your assistant and connect to Homeframe again.",
            )
        else:
            response = await _authorize(request, ctx, user, base, parked.value)
        if response.status_code != 303 or user is not None:
            response.delete_cookie(PARKED_COOKIE, path=oauth.AUTHORIZE_PATH)
        return response
    fields = _fields(request.query_params)
    if fields is None:
        return _message("Not a valid request", "The assistant's request is malformed.")
    return await _authorize(request, ctx, user, base, fields)


async def _authorize(
    request: Request, ctx: AppContext, user: User | None, base: str, fields: dict[str, str]
) -> Response:
    client_id = fields.get("client_id", "")
    if not (client_id.startswith(oauth.REGISTERED_PREFIX) or oauth.is_metadata_id(client_id)):
        return _message("Unknown client", "Homeframe does not know this client.")

    if user is None:
        # Park the request and sign in first: nothing about the client is
        # fetched or shown for somebody who is not signed in. One address
        # holds a few parked requests at most, and only ever pushes out its own.
        parked_id = secrets.token_urlsafe(32)
        ctx.oauth.grants.parked.put(
            parked_id, dict(fields), owner=_client_ip(request),
            per_owner=MAX_PARKED_PER_ADDRESS,
        )
        onward = f"{oauth.AUTHORIZE_PATH}?{RESUME}=1"
        response = RedirectResponse(
            "/login?next=" + quote(onward, safe=""), status_code=303, headers=_NO_STORE
        )
        response.set_cookie(
            PARKED_COOKIE, parked_id, max_age=PENDING_SECONDS, path=oauth.AUTHORIZE_PATH,
            httponly=True, samesite="lax", secure=base.startswith("https://"),
        )
        return response
    if user.role != "admin":
        return _message(
            "Ask an admin",
            f"Only an admin can connect an assistant, and {user.name} is not one. "
            "Sign in as an admin and connect again.",
            403,
        )

    if oauth.is_metadata_id(client_id) and not ctx.oauth.fetches.check(user.id):
        return _message("Too many requests", "Wait a minute, then connect again.", 429)
    try:
        client = await ctx.oauth.clients.resolve(client_id)
    except oauth.ClientError as exc:
        return _message("This client cannot connect", str(exc))

    # The redirect address is checked before anything is ever sent to it:
    # until it matches a registered one, problems are shown here.
    redirect_uri = fields.get("redirect_uri")
    if redirect_uri is None and len(client.redirect_uris) == 1:
        redirect_uri = client.redirect_uris[0]
    if redirect_uri is None or not oauth.redirect_matches(client.redirect_uris, redirect_uri):
        return _message(
            "This client cannot connect",
            "The address it wants you sent back to is not one it registered.",
        )
    # A malformed request is said here too, not sent back to the client:
    # anybody can register a client with any https address, and a link that
    # bounced a signed-in admin straight to it, with no click, would make
    # this server a redirector. The browser leaves only by Connect or Cancel.
    state = fields.get("state")
    if fields.get("response_type") != "code":
        return _message(
            "This client cannot connect",
            "It asked for a kind of sign-in Homeframe does not offer (only the "
            "authorization code flow is).",
        )
    if fields.get("code_challenge_method") != "S256" or not oauth.valid_challenge(
        fields.get("code_challenge")
    ):
        return _message(
            "This client cannot connect",
            "It did not send the proof Homeframe requires (PKCE with the S256 method).",
        )
    resource = resource_of(base)
    if "resource" in fields and not oauth.same_resource(fields["resource"], resource):
        return _message(
            "This client cannot connect",
            f"It asked for access to another server. This one is {resource}.",
        )
    if ctx.oauth.grants.full():
        return _message(
            "No room for another assistant",
            "Disconnect one you no longer use under Settings → API and assistants, "
            "then connect again.",
            409,
        )

    asked = oauth.requested_scopes(fields.get("scope"))
    # Incremental consent: a client that is already connected here, asking for
    # scopes it does not hold, is asking for more on top of that grant (MCP
    # authorization: a step-up after insufficient_scope). The admin is shown
    # only what is new; what it holds stays as it is.
    before = ctx.oauth.grants.find(client.client_id, user.id, resource)
    extend = None
    kept: list[str] = []
    if before is not None:
        held = set(before.scopes)
        new = [scope for scope in asked if scope not in held]
        if new:
            extend, kept, asked = before.id, [s for s in before.scopes], new
    ticket = secrets.token_urlsafe(32)
    ctx.oauth.grants.tickets.put(ticket, {
        "user": user.id, "client_id": client.client_id, "client_kind": client.kind,
        "client_name": client.name, "redirect_uri": redirect_uri, "state": state,
        "code_challenge": fields["code_challenge"], "resource": resource, "base": base,
        "asked": list(asked), "extend": extend,
        "grant_name": before.name if extend and before is not None else None,
    })
    warnings = []
    if oauth.is_loopback(redirect_uri):
        warnings.append(
            "It sends you back to an app on this device (localhost). Homeframe cannot check "
            "which app that is: connect only if you started this from your assistant just now."
        )
    if client.kind == "registered":
        warnings.append(
            "This client registered itself with Homeframe; its name is its own claim."
        )
    published = (
        f"Published at <strong>{escape(client.host or '')}</strong>"
        if client.kind == "metadata" else "Registered itself"
    )
    labels = {s.id: s.label for s in scope_catalog.SCOPES}
    if extend is not None:
        intro = (
            f"<strong>{escape(client.name)}</strong> is connected and asks for more access."
        )
        already = (
            '<p class="hint">Already allowed, not changed: '
            + escape(", ".join(labels[s] for s in kept if s in labels) or "nothing")
            + ".</p>"
        )
        legend, button = "What is new", "Allow"
        name_field = (
            f'<input type="hidden" name="name" value="{escape(before.name, quote=True)}">'
            if before is not None else ""
        )
    else:
        intro = (
            f"<strong>{escape(client.name)}</strong> wants to connect to your home as an "
            "AI assistant."
        )
        already, legend, button = "", "What it may do", "Connect"
        name_field = (
            '<label>Its name in Homeframe\n    <input name="name" '
            f'value="{escape(client.name, quote=True)}" maxlength="64" required '
            'autocomplete="off">\n  </label>'
        )
    return _page(
        "oauth-consent.html",
        INTRO=intro, ALREADY=already, LEGEND=legend, BUTTON=button, NAMEFIELD=name_field,
        CLIENT=escape(client.name),
        PUBLISHED=published,
        REDIRECT_HOST=escape(urlsplit(redirect_uri).hostname or ""),
        USER=escape(user.name),
        SCOPES=_scope_rows(asked, ticked_all=extend is not None),
        WARNINGS="".join(f'<p class="warn">{escape(text)}</p>' for text in warnings),
        REQUEST=escape(ticket, quote=True),
        ACTION=oauth.AUTHORIZE_PATH,
    )


async def _form(request: Request) -> dict[str, list[str]] | None:
    kind = (request.headers.get("content-type") or "").partition(";")[0].strip().lower()
    if kind != "application/x-www-form-urlencoded":
        return None
    raw = await _body(request)
    if raw is None:
        return None
    try:
        return parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=64)
    except (UnicodeDecodeError, ValueError):
        return None


def _one(form: dict[str, list[str]], key: str) -> str | None:
    """A field given exactly once, or None."""
    values = form.get(key) or []
    return values[0] if len(values) == 1 else None


@router.post(oauth.AUTHORIZE_PATH, response_class=HTMLResponse, response_model=None)
async def decide(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> Response:
    """The consent page's answer. Not the admin API's header check (a plain
    form cannot send a header): the form's one-time `request` value was made
    for this admin when the page was shown, lives ten minutes, works once and
    is known to nobody else, and a browser's Origin must be this server's."""
    if base_or_none(request, ctx) is None:
        return _message("Not available here", "AI assistants are switched off.", 404)
    if user is None or user.role != "admin":
        return _message("Sign in first", "Sign in as an admin and connect again.", 403)
    # `Origin: null` (a sandboxed frame, a page that hides its origin) is not
    # this server's origin and is refused like any other.
    if not ws_origin_allowed(request):  # type: ignore[arg-type] - reads headers, url, app
        return _message("Not from this page", "Open the request from your assistant again.", 403)
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        return _message("Not from this page", "Open the request from your assistant again.", 403)
    form = await _form(request)
    ticket = _one(form, "request") if form is not None else None
    parked = ctx.oauth.grants.tickets.take(ticket) if ticket else None
    pending = parked.value if parked is not None else None
    if form is None or pending is None or not same_text(str(pending["user"]), user.id):
        return _message(
            "This request ran out",
            "Go back to your assistant and connect to Homeframe again.",
        )
    redirect_uri, base, state = pending["redirect_uri"], pending["base"], pending["state"]
    # Only what Homeframe has, in its own order; nothing a form could invent,
    # and never more than the client asked for when the page was shown: the
    # approver may untick, not add.
    ticked = set(form.get("scope") or []) & set(pending.get("asked") or [])
    granted = tuple(scope.id for scope in scope_catalog.SCOPES if scope.id in ticked)
    if _one(form, "decision") != "approve" or not granted:
        return _back(redirect_uri, base, error="access_denied", state=state)
    if ctx.oauth.grants.full():
        return _message(
            "No room for another assistant",
            "Disconnect one you no longer use under Settings → API and assistants.", 409,
        )
    extend = pending.get("extend")
    name = oauth.clean_name(_one(form, "name"), pending.get("grant_name") or pending["client_name"])
    held: tuple[str, ...] = ()
    if extend:
        # The grant may have changed or gone while the page was open: what is
        # added goes on what it holds now, and nothing is added to a grant that
        # is gone or is not this client's.
        current = ctx.oauth.grants.get(str(extend))
        if (
            current is None
            or not same_text(current.user_id, user.id)
            or not same_text(current.client_id, pending["client_id"])
        ):
            return _message(
                "This request ran out",
                "Go back to your assistant and connect to Homeframe again.",
            )
        held = tuple(current.scopes)
        name = current.name
    union = {*held, *granted}
    oidc_identity, oidc_session = _provider_session(request, ctx)
    code = ctx.oauth.grants.new_code(Approved(
        client_id=pending["client_id"], client_kind=pending["client_kind"],
        client_name=pending["client_name"], name=name, redirect_uri=redirect_uri,
        user_id=user.id,
        scopes=tuple(s.id for s in scope_catalog.SCOPES if s.id in union) if extend else granted,
        resource=pending["resource"], code_challenge=pending["code_challenge"],
        oidc=oidc_identity, oidc_session=oidc_session, extend=str(extend) if extend else None,
    ))
    ctx.audit.record(
        actor=user.id, action="assistant.more_access" if extend else "assistant.connect",
        target=name,
        detail={
            "name": name, "client": pending["client_name"], "kind": pending["client_kind"],
            "published_at": urlsplit(pending["client_id"]).hostname
            if pending["client_kind"] == "metadata" else None,
            "redirect_host": urlsplit(redirect_uri).hostname, "scopes": list(granted),
        },
        request=request,
    )
    return _back(redirect_uri, base, code=code, state=state)


def _provider_session(request: Request, ctx: AppContext) -> tuple[str | None, str | None]:
    """Who approved this at the identity provider, and which provider session,
    when the identity provider made the approving session: a logout there
    disconnects the assistant too (api/oidc.end_sessions). (None, None) for a
    password session."""
    cookie = request.cookies.get(ctx.settings.session_cookie_name)
    session = ctx.sessions.verify(cookie) if cookie else None
    if session is None or session.oidc is None:
        return None, None
    digest = (
        session_digest(session.oidc.split(" ", 1)[0], session.oidc_sid)
        if session.oidc_sid else None
    )
    return session.oidc, digest


# --- tokens ----------------------------------------------------------------------------------


def _approver_is_admin(ctx: AppContext, user_id: str) -> bool:
    user = ctx.users.get(user_id)
    return user is not None and user.role == "admin"


def _tokens(tokens: Any) -> JSONResponse:
    return JSONResponse(
        {
            "access_token": tokens.access,
            "token_type": "Bearer",
            "expires_in": tokens.expires_in,
            "refresh_token": tokens.refresh,
            "scope": " ".join(tokens.scopes),
        },
        headers=_NO_STORE,
    )


@router.post(oauth.TOKEN_PATH)
async def token(
    request: Request, ctx: AppContext = Depends(get_context), base: str = Depends(_base)
) -> JSONResponse:
    """A code (and its PKCE proof) for tokens, or a refresh token for new
    ones. Public clients only: no secret is asked for or looked at, and no
    cookie either."""
    client = _client_ip(request)

    def refuse(error: str, description: str) -> JSONResponse:
        # Only a refusal is counted and only a refusal is slowed: a valid code
        # or refresh token is answered whatever else came from this address
        # (behind a proxy, that may be everybody).
        if not ctx.oauth.token_failures.check(client):
            return _problem(
                "temporarily_unavailable", "Too many refused requests; wait a minute.", 429,
                **{"Retry-After": str(max(1, ctx.oauth.token_failures.retry_after(client)))},
            )
        return _problem(error, description)

    form = await _form(request)
    if form is None:
        return refuse("invalid_request", "Send the fields as application/x-www-form-urlencoded.")
    if any(len(values) > 1 for values in form.values()):
        return refuse("invalid_request", "A field is given twice.")
    grant_type = _one(form, "grant_type")
    client_id = _one(form, "client_id") or ""
    resource = _one(form, "resource")
    here = resource_of(base)
    if resource is not None and not oauth.same_resource(resource, here):
        return refuse("invalid_target", f"This server's resource is {here}.")

    if grant_type == "authorization_code":
        code = _one(form, "code") or ""
        approved = ctx.oauth.grants.peek_code(code)
        if approved is None:
            # Unknown, expired or already used. A second use ends the grant the
            # first one made (storage/oauth_grants.py).
            ctx.oauth.grants.redeem(code)
            return refuse("invalid_grant", "The code is not valid.")
        redirect_uri = _one(form, "redirect_uri")
        if (
            not same_text(approved.client_id, client_id)
            or (redirect_uri is not None and not same_text(approved.redirect_uri, redirect_uri))
            or not same_text(approved.resource, here)
            or not oauth.pkce_matches(approved.code_challenge, _one(form, "code_verifier"))
            or not _approver_is_admin(ctx, approved.user_id)
        ):
            return refuse("invalid_grant", "The code is not valid.")
        made = ctx.oauth.grants.redeem(code)
        if made is None:
            return refuse("invalid_grant", "The code is not valid.")
        return _tokens(made[1])

    if grant_type == "refresh_token":
        wanted = _one(form, "scope")
        if "scope" in form and not (wanted or "").split():
            # `scope=` with nothing in it is not "the same again" (that is no
            # `scope` at all) and not "nothing": it is refused, and the
            # refresh token is not spent.
            return refuse("invalid_scope", "The scope asked for is empty.")
        outcome, grant, tokens = ctx.oauth.grants.refresh(
            _one(form, "refresh_token"), client_id, here,
            wanted.split() if wanted is not None else None,
        )
        if outcome == "reused" and grant is not None:
            ctx.audit.record(
                actor="system", action="assistant.reuse", target=grant.id,
                detail={"name": grant.name}, request=request, outcome="revoked",
            )
        if outcome == "scope":
            return refuse("invalid_scope", "More was asked for than the admin approved.")
        if outcome != "ok" or grant is None or tokens is None:
            return refuse("invalid_grant", "The refresh token is not valid.")
        if not _approver_is_admin(ctx, grant.user_id):
            ctx.oauth.grants.revoke(grant.id)
            return refuse("invalid_grant", "The refresh token is not valid.")
        return _tokens(tokens)

    return refuse("unsupported_grant_type", "Use authorization_code or refresh_token.")


# --- the admin's list ------------------------------------------------------------------------


def assistants(ctx: AppContext) -> list[dict[str, Any]]:
    """The connected assistants, as Settings → API and assistants lists them."""
    out = []
    for grant in ctx.oauth.grants.list():
        user = ctx.users.get(grant.user_id)
        out.append(grant.public(approved_by=user.name if user is not None else None))
    return out


@router.delete("/api/automation/assistants/{grant_id}")
def disconnect(
    grant_id: str,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict[str, Any]:
    grant = ctx.oauth.grants.revoke(grant_id) if re.fullmatch(r"[a-f0-9]{12}", grant_id) else None
    if grant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such assistant.")
    from homeframe.automation.access import requests_of

    requests_of(ctx).forget_owner(grant.id)
    ctx.audit.record(
        actor=admin.id, action="assistant.revoke", target=grant.id,
        detail={"name": grant.name}, request=request,
    )
    return {"ok": True}
