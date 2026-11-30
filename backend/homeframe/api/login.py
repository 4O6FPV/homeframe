"""The sign-in page.

There was not one. `/admin` returned `{"detail": "Authentication required"}` to
a browser, and the admin bundle's own "sign in, then reload" notice pointed at
a form that did not exist anywhere. The API had `POST /api/auth/login` from the
beginning; nothing ever called it. So the only way into a configured instance
was curl, or a fresh install.

**Why a separate page rather than serving the admin shell unauthenticated.**
FR-SEC-1's acceptance is that unauthenticated access to `/admin` is *denied*,
and it should stay denied — the shell is a couple of hundred kilobytes of
JavaScript describing every admin endpoint we have, and there is no reason to
hand that to somebody who has not signed in. This page is a form and nothing
else: no bundle, no framework, no admin surface. `/admin` redirects here and
continues to refuse.

**Why it is hand-written HTML.** It has to work when the admin bundle has not
been built, which is exactly the state a first-time installer is in when
something has gone wrong and they need to read an error. A login page that
depends on the thing you cannot reach is not a login page.
"""

from __future__ import annotations

from html import escape

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from homeframe.api.pages import page_html
from homeframe.auth.deps import _client_ip, current_user, get_context
from homeframe.auth.router import _landing_for
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.logging import get_logger

log = get_logger(__name__)


router = APIRouter(tags=["admin"])


# The pages themselves are files (homeframe/pages): login, enroll and the expired
# invite share one stylesheet and carry no external anything — a panel and a
# server on a home LAN may have no route to the internet, and a login page
# that waits on a font CDN is a login page that hangs. Their scripts are files
# served from this origin, so the CSP's script-src 'self' admits them and no
# inline script is needed at all.
#
# The subtitle is deliberately not "Sign in to the builder". This page fronts
# a viewer's phone as much as the admin's laptop now (#75), and where you land
# is decided by who you are — see `landing()` in login.js.


@router.get(
    "/enroll",
    response_class=HTMLResponse,
    include_in_schema=False,
    response_model=None,
)
def enroll_page(
    request: Request,
    ctx: AppContext = Depends(get_context),
) -> HTMLResponse:
    """The QR's landing page: greet by name, ask for a chosen password.

    The lookup is the same full code scan the redeem endpoint does
    (`InviteStore.authenticate`), and it shares the redeem's per-IP budget
    under the same limiter key, so a guesser cannot use the page as an
    unlimited oracle for the codes the POST throttles — and every dead
    reason gets the same page, with no name on it.
    """
    code = request.query_params.get("code") or ""
    if code:
        key = f"{_client_ip(request)}:__enroll__"
        if not ctx.login_limiter.check(key):
            log.warning("enroll_page_rate_limited", ip=_client_ip(request))
            response = HTMLResponse(
                page_html("enroll-expired.html"),
                status_code=429,
                headers={"Retry-After": str(ctx.login_limiter.retry_after(key))},
            )
            response.headers["Cache-Control"] = "no-store"
            return response
    invite = ctx.invites.authenticate(code) if code else None
    user = ctx.users.get(invite.user_id) if invite is not None else None

    if user is None:
        response = HTMLResponse(page_html("enroll-expired.html"))
    else:
        # The greeting names the account on purpose: the code in the URL is the
        # secret, and the person holding it deserves confirmation of *which*
        # account they are about to put a password on before they type one.
        response = HTMLResponse(page_html("enroll.html").replace("__NAME__", escape(user.name)))
    # No-store on both faces: the live one names an account, and a cached
    # "expired" page would keep saying so after a fresh mint.
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get(
    "/login",
    response_class=HTMLResponse,
    include_in_schema=False,
    response_model=None,
)
def login_page(
    request: Request,
    ctx: AppContext = Depends(get_context),
    user: User | None = Depends(current_user),
) -> HTMLResponse | RedirectResponse:
    """The form. Already-signed-in callers are sent on rather than shown it."""
    if user is not None:
        # Honour a safe `next`, mirroring the form's own check: a signed-in
        # viewer opening `/login?next=/panel` should land on their board, not
        # on an admin screen their role refuses (#75). Same-origin paths only —
        # this is attacker-supplied and must not become an open redirect.
        #
        # With no `next` at all: the entry board decides, then the role — the
        # same rule the form's script and the enroll flow apply. Defaulting
        # everybody to /admin sent a viewer's phone to a raw 403; deciding by
        # role sent the owner's enrolled phone into the desktop builder.
        # Desktop admin work arrives here as next=/admin (via /admin's own
        # redirect), so it is unaffected.
        next_path = request.query_params.get("next") or ""
        if next_path and (not next_path.startswith("/") or next_path.startswith("//")):
            next_path = ""
        if not next_path:
            next_path = _landing_for(user)
        return RedirectResponse(url=next_path, status_code=307)
    if ctx.is_first_run:
        # Nothing to sign in to yet; the wizard is the way in.
        return RedirectResponse(url="/admin", status_code=307)

    response = HTMLResponse(page_html("login.html"))
    # Never cached: it carries no secret, but a stale copy of a login page is
    # a confusing thing to be handed after signing out.
    response.headers["Cache-Control"] = "no-store"
    return response
