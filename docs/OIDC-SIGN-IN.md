# Sign in with your own identity provider (OpenID Connect)

A household that runs Authentik, Authelia, Keycloak or another OpenID Connect
provider can sign in to Homeframe with it: the admin, a phone's browser, and
the phone app (which shows the same sign-in page). Setting it up, with provider
examples: [help/sign-in-with-your-provider.md](help/sign-in-with-your-provider.md).

Local accounts stay the default. The password form is never removed or turned
off, no setting hides it, and no cloud account is involved: the only servers
contacted are the issuer you name and the endpoints its discovery document
lists.

Code: `backend/homeframe/auth/oidc.py` (the rules), `backend/homeframe/api/oidc.py`
(the endpoints), `backend/homeframe/auth/oidc_logout.py` (what the provider
has ended), `frontend/admin/components/OidcSignIn.tsx` (the settings).
Tests: `backend/tests/integration/test_oidc_signin.py`,
`test_oidc_logout.py` and `test_oidc_frontchannel.py`, against the fake
provider in `backend/tests/doubles/fake_oidc.py`; and against real Keycloak
and Authentik servers, `scripts/oidc-providers.sh`
([OIDC-PROVIDERS.md](OIDC-PROVIDERS.md#checked-against-real-providers)). The
JWT work is PyJWT's. What differs
between Authelia, Authentik and Keycloak: [OIDC-PROVIDERS.md](OIDC-PROVIDERS.md).

## The flow

1. **Start** (`GET /api/auth/oidc/login?next=/panel`). Homeframe reads the
   provider's discovery document, makes a random `state`, `nonce` and PKCE
   verifier, and puts them, with the redirect address and the checked `next`,
   in a signed cookie (`hf_oidc`: HttpOnly, SameSite=Lax, ten minutes, sent
   only to `/api/auth/oidc`, Secure over https). The browser is sent to the
   provider with `response_type=code` and the S256 challenge.
2. **Finish** (`GET /api/auth/oidc/callback`). In this order: the flow cookie
   must be there and unexpired, `state` must match it, and the address the
   answer arrived on must be the one the sign-in started on. Only then is the
   code exchanged at the token endpoint, with the client secret (HTTP Basic,
   or in the form if the provider only offers that) and the PKCE verifier.
3. **The ID token** is checked: an asymmetric signature (RS, PS, ES, EdDSA)
   by a key in the provider's JWKS, `iss` exactly the discovered issuer, `aud`
   containing the client ID (`azp` too when present, and required when there
   are several audiences), `exp` and `iat` with a minute of leeway, a
   non-empty `sub`, and the `nonce` from the cookie. An unknown key ID
   refetches the keys, at most once a minute.
4. **Groups.** The configured claim is read from the ID token (a dotted name
   reads a nested claim, such as `realm_access.roles`). If the token has no
   such claim, userinfo is asked, and believed only for the same `sub`.
5. **The account** is found by `iss` + `sub`, brought up to date, and given an
   ordinary Homeframe session (the same cookies the password form sets). The
   browser goes to `next`, or the account's usual landing.

Any failure lands on `/login?sso_error=<code>` with nobody signed in. The
reason is in the server log (`oidc_signin_refused`), never on the page.

## Signing out

Two settings, each its own direction. Neither is needed to sign in.

### Out: signing out of the provider too (RP-initiated logout)

*Sign out of your provider when signing out of Homeframe* is **off** until an
admin turns it on. With it off, sign-out ends Homeframe's session only, as
before.

With it on, a sign-in through the provider also keeps the ID token, in its own
cookie (`hf_oidc_hint`: HttpOnly, SameSite=Lax, sent only under `/api/auth`,
signed by the server so a planted value is never passed on). Sign out (or
sign out everywhere) then ends Homeframe's session and answers with the
provider's `end_session_endpoint` from discovery, carrying `id_token_hint`,
`client_id` and `post_logout_redirect_uri` (this server's `/login`, as the
request reached it). The page goes there; the provider ends its own session
and sends the browser back.

- Only for a session the provider made. A password session, or a session from
  a provider that is no longer the one configured, is never sent anywhere.
- Only when discovery lists `end_session_endpoint` (Test says). Authelia has
  none; the setting then does nothing.
- A provider that cannot be reached does not stop the sign-out here.
- An ID token too large for a cookie (about 3.6 KB) is not kept; the sign-out
  goes without the hint, and the provider may ask the person to confirm.
- It is off by default because the return address must be registered at the
  provider first. Keycloak, for one, answers an unregistered address with an
  error page, which would leave people stranded on a setting nobody chose.

### In: the provider ends sessions here (back-channel logout)

`POST /api/auth/oidc/backchannel-logout`, form-encoded, one `logout_token`
(OpenID Connect Back-Channel Logout 1.0). Register the address at the provider
as its back-channel logout URL. Until that is done nothing is ever sent, so an
install that changes nothing behaves as before. The setting *Let your provider
sign people out of Homeframe* (on by default) turns the endpoint off: it then
answers 404, as it does whenever sign-in with a provider is off.

The token is checked like an ID token and then some, in this order:

1. The signature: the same rules as the ID token (asymmetric only, a key from
   the provider's JWKS, only the algorithm that key is published for).
2. `iss` exactly the discovered issuer; `aud` contains the client ID (and
   `azp`, when present, is the client ID).
3. `iat` is present and no older than five minutes (plus a minute of leeway),
   nor from the future. `exp` is checked when the token has one.
4. `events` is an object with the member
   `http://schemas.openid.net/event/backchannel-logout`, itself an object.
5. There is a `sid`, a `sub`, or both, and a `jti`.
6. There is **no** `nonce`. Every ID token Homeframe asks for has one, so an ID
   token can never be replayed as a logout token.
7. The `jti` has not been used before. Only a hash of it is kept, until the
   token would be refused for its age anyway, and it survives a restart. A
   token that fails any earlier check does not use up its `jti`.

Then:

- **With a `sid`:** the Homeframe sessions made by that provider session end.
  Other sessions of the same person stay.
- **With only a `sub`:** every provider-made session of that person, signed
  before the logout arrived, ends. If the account has no Homeframe password,
  all of its sessions end (this is what reaches sessions made before the
  update, which carry no provider identity).
- **A password session is never ended by the provider.** It can end what it
  started, not what the house started.

The answer is `200` with an empty body, `400 {"error": "invalid_request"}`
for any token that fails (the reason is only in the server log, as
`oidc_logout_refused`), `503` when the provider's keys could not be read (so
the provider tries again), `429` past the sign-in rate limit. The token itself
is never logged or written to the audit log; the audit entry
(`oidc.backchannel_logout`) says whether a session or a person was signed out.

How it is kept: sessions are signed cookies with no server-side table, so a
provider sign-in's cookie now also carries `iss` + `sub` and the provider's
`sid`, and one small record (`oidc_logout/state.json`) lists what was ended.
Every place that reads a session asks it. Entries are dropped once no cookie
they could match can still be valid. Nothing is migrated: older cookies stay
valid and are treated as carrying no provider identity, and an older build
reading a newer cookie ignores the extra fields.

Open screens: a wall or phone page that is already open notices at its next
request to the server, as with *sign out everywhere*.

### In, through the browser: front-channel logout

`GET /api/auth/oidc/frontchannel-logout?iss=…&sid=…` (OpenID Connect
Front-Channel Logout 1.0, with the session required). The provider's own
sign-out page loads it in a hidden iframe. Register it at the provider as the
front-channel logout address; the setting *Let your provider's sign-out page
sign people out of Homeframe* (on by default) turns it off, and it answers 404
then, or while sign-in with a provider is off.

It does not depend on the session cookie arriving in the frame. Browsers keep
cookies out of third-party frames (unless `SameSite=None`, which would weaken
the cookie everywhere else, and Safari and Firefox block them regardless), so
the request ends the session by name, server side, exactly as a back-channel
`sid` does. That makes it an unsigned request that ends a session, so it is
held to what it can prove:

1. `iss` and `sid` each exactly once. `sid` 1 to 255 printable characters.
2. `iss` exactly the issuer the provider signed the sign-in's ID token with:
   not another host, scheme, case or path, and not even the same issuer with a
   trailing slash it did not write.
3. `sid` one that a sign-in here was given and that has not been ended yet.
   Every provider sign-in remembers its `sid` (`oidc_logout/state.json`, as a
   SHA-256 of the issuer and the `sid`, with the account, for the session
   lifetime). A request for any other `sid` ends nothing and adds nothing, so
   made-up requests can never push out what the provider really ended.
4. Each session ends once: a replay, or a session the back channel already
   ended, does nothing more, and a new sign-in (a new `sid`) is out of its
   reach.

An unknown or already ended `sid` is answered exactly like one that worked
(`200`, the same blank page), so the address tells nobody which sessions
exist. A malformed request is `400`, past the sign-in rate limit `429`. The
`sid` is never logged; the audit entry (`oidc.frontchannel_logout`) names the
account. When the provider is on the same site as Homeframe and the browser's
own cookie does come along, it is cleared only if it is that very session.

Headers: the page is `text/html` with `Content-Security-Policy: default-src
'none'; base-uri 'none'; form-action 'none'; frame-ancestors <the provider's
origin>`, no `X-Frame-Options`, and `Cache-Control: no-cache, no-store` with
`Pragma: no-cache`. Only this address can be framed, and only by the
configured issuer's origin; every other page keeps `frame-ancestors 'none'`
(`'self'` for boards and inside Home Assistant), as before.

A session signed in before this update has no remembered `sid`, so the front
channel cannot end it; the back channel still can.

### AI assistants go with the session

An AI assistant approved (Settings → API and assistants, [AUTOMATION-API.md](AUTOMATION-API.md))
in a session the provider made remembers who approved it at the provider and a
digest of that provider session. When the provider ends:

- **that session** (a back-channel token with a `sid`, or the front channel),
  the assistants approved in it are disconnected, and nobody else's;
- **the person** (a back-channel token with only a `sub`), every assistant they
  approved through the provider is disconnected, and for an account with no
  Homeframe password every assistant it approved.

An assistant approved in a password session stays, as the password session
does. Each one disconnected is written to the audit log
(`assistant.provider_logout`) and Activity says so; the logout's own entry
counts them. Assistants approved before this update carry no provider session,
so only the last rule (no password) reaches them.

## Roles

| Provider group in | Homeframe |
| --- | --- |
| *Groups that are admins* | an admin account |
| *Groups that are adults* | a viewer account, Adult profile |
| *Groups that are kids* | a viewer account held to the Kid profile ([PERMISSIONS.md](PERMISSIONS.md)) |
| none of them | refused |

Several groups: admin, then adult, then kid. The mapping is read at every
sign-in. When it changes an account's role or profile, every session that
account had ends. An account the provider made that is later in no group at
all is refused, signed out everywhere and made a viewer.

A kid's account is held to the Kid profile unless the house already gave its
person a more specific restricted profile (Kid, Guest or Simple with their own
rooms), which stands.

## Accounts

- **By subject, never by name.** A provider user called `owner` does not
  become the account `owner`: they get a new account (`owner-2`).
- **Link my account** attaches the provider identity to the signed-in account.
  It starts with a POST carrying the CSRF token, and can only be finished in a
  browser where that same account is still signed in.
- **Link by email** is opt-in per account: the admin pairs an address with an
  account. It applies once, on a first sign-in whose `email_verified` is
  literally `true`, never to an admin account, and never to an account that is
  already linked.
- **An account the provider made has no password.** The password form refuses
  it. An invite (People → the account → invite) gives it one, after which it
  is a Homeframe account like any other.

### The house's own admin

The provider manages the role of accounts it created. An account with a
Homeframe password keeps the role Homeframe gave it:

- A local admin the provider does not list as an admin is not signed in by the
  provider ("use your Homeframe password") and is not demoted.
- A local viewer the provider lists as an admin is signed in as a viewer.

So nothing the provider says, and no mistake in the group mapping, can demote
or remove a local admin, and the last local admin cannot be locked out. Local
admins still cannot be deleted from the API; an admin the provider made can be
removed by another admin.

## The client secret

Stored only in the encrypted secret store (`oidc.client_secret`), never in the
settings record. `PUT /api/setup/oidc` accepts a new one; no endpoint returns
it (`has_client_secret` says whether one exists), the audit entry records only
that it changed, and it is sent only to the provider's token endpoint. An
https issuer whose discovery points any endpoint at plain http is refused, and
redirects from the provider's endpoints are not followed.

## Behind a reverse proxy

The redirect address is built from the request as the server sees it. Behind a
proxy named in Settings → Network & sign-in → *Reverse proxy address*, that is
the phone's `https` name; forwarded headers from anybody else are ignored, as
everywhere else. With *Names this server answers to* set, a request for any
other name never reaches the sign-in at all. The settings page lists the
address it was opened on and the house's public address, to register both.

With [proxy sign-in](PROXY-SIGN-IN.md) also on: a session made here is an
ordinary session, which proxy sign-in leaves alone ("only fills an empty
seat"). If the proxy's forward-auth covers Homeframe's whole hostname, people
have already signed in at the proxy before they see Homeframe's page, and
proxy sign-in is the single sign-in to use for that path; this is for
addresses the proxy lets through (the home network, or a hostname with no
forward-auth). An identity header is never read by this flow.

## What an attacker could try

| Attempt | Why it fails |
| --- | --- |
| Send a victim a finished callback link (login CSRF) | The victim's browser has no flow cookie for that `state`. |
| Replay a callback | The flow cookie is cleared at the first use; the provider's code works once. |
| Forge or edit the flow cookie | It is signed with the server's key under its own salt; a session cookie is not a flow cookie and the reverse. |
| An ID token with `alg: none`, or signed HS256 with the client secret or the public key | Only asymmetric algorithms are accepted, with a key from the provider's JWKS. |
| A token whose header names another algorithm than its key is published for (PS384 on an RS256 key) | The key decides: a JWK with `alg` takes only that one, and one without takes only what its key type and curve can do. |
| A token for another app, from another issuer, expired, or from an earlier sign-in | `aud`/`azp`, `iss`, `exp` and `nonce` are each checked. |
| Change `redirect_uri` on the start link | It is not a parameter: the server builds it. |
| Start on one hostname, finish on another | The callback must arrive on the address the flow started on. |
| `next=//evil.example`, `/\evil.example`, a full URL | Only a plain path on this server is kept; anything else falls back to the default landing. |
| Steal a code | Useless without the PKCE verifier, which stays in the HttpOnly cookie, and the client secret. |
| Register at the provider as `owner`, or with the owner's email | Accounts are matched by `iss` + `sub`. Email linking is per account, verified only, never for admins. |
| Make an admin's browser start "Link my account" | That start is a POST with the CSRF token. |
| A discovery document that names another issuer, or sends the secret to http | Refused before anything is sent. |
| Hammer the callback | It shares the sign-in rate limit, per address. |
| Post a made-up logout token to sign somebody out | It needs the provider's signature, this issuer, this client ID, a recent `iat` and the back-channel `events` member. |
| Replay a real logout token caught on the wire | Its `jti` works once, and the token is refused after five minutes anyway. |
| Post a real ID token as a logout token | It carries a `nonce`, which a logout token must not. |
| Use the provider to sign the house's admin out of a password session | Only sessions the provider made are ended. |
| Plant an `id_token_hint` cookie to pass something to the provider | The cookie is signed by the server; anything else is dropped. |
| Hammer the logout endpoint with junk | The sign-in rate limit, per address; unknown key IDs refetch the keys at most once a minute; bodies over 20 KB are refused unread. |
| Load the front-channel address with a guessed or stolen-looking `sid` | Only a `sid` a sign-in here was given ends anything, once; guesses end and store nothing, are answered like a hit, and are rate limited. |
| Name the right `sid` with an issuer that is merely like the provider's | `iss` must be exactly the issuer the sign-in was given. |
| Frame Homeframe from another site using the front-channel page | Only that page can be framed, only by the provider's origin, and it runs no script. |

What it does not defend against: a compromised provider, which can say anyone
is in any group. Admin through the provider is as strong as the provider's own
sign-in, so require a second factor there for the admin group.

## Not built yet

- More than one provider.
