# Sign-in providers: what differs between them

Homeframe reads everything it can from a provider's discovery document
(`/.well-known/openid-configuration` under the issuer address), so most
OpenID Connect providers need no special handling. This page lists what
differs between three common self-hosted ones and what Homeframe does about
it. Setting each one up: [help/sign-in-with-your-provider.md](help/sign-in-with-your-provider.md).
The design: [OIDC-SIGN-IN.md](OIDC-SIGN-IN.md).

Each row is pinned by a test against a saved discovery document
(`backend/tests/fixtures/oidc/`, `backend/tests/unit/test_oidc_providers.py`).
The documents follow each provider's published format; they were not captured
from a live server, and a provider's next release can change them. **Test** on
the settings page reads your own provider and is the answer for your version.

| | Authelia | Authentik | Keycloak |
| --- | --- | --- | --- |
| Issuer address | The server's own address | One per app, ending in a slash: `…/application/o/<app>/` | One per realm: `…/realms/<realm>` |
| Issuer typed with or without the last slash | Works | Works | Works |
| Token endpoint | Under the issuer | Shared by every app, outside the issuer's path | Under the issuer |
| `groups` scope offered | Yes | No: groups come with `profile` | No: add a Group Membership mapper |
| Where groups arrive | Userinfo, unless a claims policy puts them in the ID token | ID token, `groups` | ID token, the mapper's claim; realm roles under `realm_access.roles` |
| Signing keys | One signing key | One per provider, and only if a signing key was chosen | Signing keys and an encryption key in the same list |
| Sign-out address (`end_session_endpoint`) | None | Yes | Yes |
| Says it sends back-channel logout | No | Yes, with a session ID (2026.11; older releases may not) | Yes, with a session ID |
| Says it does front-channel logout | No | Yes, with a session ID (2026.11; older releases may not) | Yes, with a session ID |
| Checked against the real server ([below](#checked-against-real-providers)) | No | 2026.11.0 | 26.8.2 |

## Authelia

- **No sign-out address.** Its discovery lists no `end_session_endpoint`, so
  *Sign out of your provider when signing out of Homeframe* does nothing, on
  or off. Test says "It has no sign-out address".
- **No back-channel logout.** Someone removed at Authelia is refused at their
  next sign-in; an open Homeframe session lasts until *Days a sign-in lasts*
  or until an admin removes the account.
- **Groups come from userinfo.** When the ID token has no groups claim,
  Homeframe asks userinfo and believes it only for the same subject.
- Keep the default scopes (`openid profile email groups`).

## Authentik

- **The issuer ends in a slash**, and is different for every app. Homeframe
  finds it typed either way and keeps the form the provider publishes, since
  that is what its tokens carry. Another app's issuer is another provider.
- **Choose a signing key.** Without one, tokens are signed with the client
  secret, and Homeframe refuses them: only asymmetric signatures are accepted.
- **Set the scopes to `openid profile email`.** There is no `groups` scope.
  With the default scopes Test reports `groups` as not listed; sign-ins still
  carry groups through `profile`.
- **Sign-out address:** `…/application/o/<app>/end-session/`. Add
  Homeframe's return address to the provider's Redirect URIs as a *logout*
  address. Set the provider's *Invalidation flow* to
  `default-invalidation-flow` to sign the person out of Authentik itself:
  with `default-provider-invalidation-flow` they leave only the app, stay
  signed in to Authentik, and are not sent back to Homeframe.
- **Logout:** on the provider's page, set *Logout URI* to Homeframe's
  back-channel logout address with *Logout method* back-channel, or to the
  front-channel logout address with front-channel (one address and method
  per provider; 2026.11, older releases may not have them). Authentik sends
  either when somebody signs out at Authentik, or when Homeframe's sign-out
  goes on to it, with a session ID. Ending a session from Authentik's admin
  interface sent nothing in 2026.11.

## Keycloak

- **Groups need a mapper** (Group Membership, *Full group path* off, *Add to
  ID token* on), or use realm roles: set *Claim that lists groups* to
  `realm_access.roles` and add the realm-roles mapper to the ID token.
- **An encryption key sits beside the signing keys** in its key list.
  Homeframe uses only keys published for signing, and a token that names any
  other key is refused.
- **Sign-out address:** `…/realms/<realm>/protocol/openid-connect/logout`.
  Keycloak checks the return address against *Valid post logout redirect
  URIs* and shows an error page for one it does not know, so register it
  before turning the setting on. Homeframe sends the ID token as a hint and
  the client ID beside it.
- **Back-channel logout:** set *Backchannel logout URL* to Homeframe's
  back-channel logout address and leave *Backchannel logout session required*
  on, so only the session that ended is signed out. Without it Keycloak names
  only the person, and every provider-made session of theirs ends. Keycloak
  sends it when somebody signs out at Keycloak (from any app), when an admin
  signs a session out, and when Homeframe's own sign-out goes on to Keycloak.
- **Front-channel logout** instead: turn on *Front channel logout*, set
  *Front-channel logout URL* to Homeframe's front-channel logout address and
  leave *Front-channel logout session required* on. Keycloak then puts the
  address in a hidden frame on its sign-out page, which ends that session
  when somebody signs out at Keycloak in their browser. Prefer the back
  channel when Keycloak's server can reach Homeframe: it also covers an admin
  ending a session in Keycloak's console, and a browser that is already gone.
  The real-provider check runs each one alone, not both at once.

## Checked against real providers

`scripts/oidc-providers.sh` (CI step `oidc-providers`, run when the sign-in
code changes: [CI.md](CI.md)) starts this tree's Homeframe beside the real
Keycloak and Authentik servers, from the pinned images in the script, on a
Docker network with no way out. The providers' accounts and secrets are made
up for each run. `tools/ci/oidc_e2e.py` then, for each provider:

1. reads the provider as **Test** does;
2. signs in through it, signs out of Homeframe with *Sign out of your provider
   when signing out of Homeframe* on, and checks that the provider sent the
   browser back to `/login` and asks for the password again (RP-initiated);
3. signs in twice, connects an AI assistant from each session, has the
   provider's admin end the first session, and checks that the provider's
   logout token ended that session and its assistant and nothing else
   (back channel);
4. the same with the provider set to front channel: the browser of the first
   session signs out at the provider, the frame the provider's sign-out page
   names is loaded as the browser loads it, and the check is the same, plus
   the frame's headers (framable by the provider's origin only) and a replay
   that changes nothing.

The browser is played by plain HTTP clients with their own cookies: the
provider's pages are read and their forms (or, for Authentik, the flow API its
pages call) are answered, and the front-channel frame is loaded directly. For
Keycloak a real Chromium (Playwright, `tools/ci/oidc_browser.py`) then does it
the browser's way: it signs in on Keycloak's login form, signs out on
Keycloak's own sign-out page, which frames Homeframe's front-channel address
(loaded, not refused), and the session it had is checked over from outside the
browser. A page on another origin that frames the same address is refused by
Chromium (`frame-ancestors`), while that page's frame of its own origin loads.
Authentik's sign-out page is not run in a browser.

Authelia is not in it: it has no sign-out address and no logout of either kind
to check, and it insists on https for its own address.

Before relying on sign-out in either direction with your own provider and
version, try it once: sign in, sign out of Homeframe and confirm the provider
asks for a password again; then sign in, end the session at the provider and
confirm Homeframe asks you to sign in.
