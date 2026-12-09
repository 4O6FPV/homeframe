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
(the endpoints), `frontend/admin/components/OidcSignIn.tsx` (the settings).
Tests: `backend/tests/integration/test_oidc_signin.py`, against the fake
provider in `backend/tests/doubles/fake_oidc.py`. The JWT work is PyJWT's.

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

What it does not defend against: a compromised provider, which can say anyone
is in any group. Admin through the provider is as strong as the provider's own
sign-in, so require a second factor there for the admin group.

## Not built yet

- Signing out of the provider when signing out of Homeframe (RP-initiated
  logout). Sign out of Homeframe ends only Homeframe's session.
- Ending a session when the provider's own session ends (back-channel logout).
  A removed person is refused at their next sign-in; an existing session lasts
  until *Days a sign-in lasts*, or until an admin removes the account.
- More than one provider.
