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
| Says it sends back-channel logout | No | Depends on the release | Yes, with a session ID |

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
- **Sign-out address:** `…/application/o/<app>/end-session/`.
- **Back-channel logout** depends on the release: look for a logout address
  and method on the provider's page in Authentik. Its discovery document may
  not say, so Test can report "does not say" on a release that can.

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
  only the person, and every provider-made session of theirs ends.

## Checked against a real provider?

Not by the test suite, which never opens a socket. Before relying on sign-out
in either direction, try it once against your own provider: sign in, sign out
of Homeframe and confirm the provider asks for a password again; then sign in,
end the session at the provider and confirm Homeframe asks you to sign in.
