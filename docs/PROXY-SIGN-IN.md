# Sign-in through your proxy (one sign-in for phones)

A phone away from home usually reaches Homeframe through a reverse proxy that
already makes it sign in: Authelia (or Authentik, oauth2-proxy…) in front of
Nginx Proxy Manager or Traefik, often with a second factor. Without proxy
sign-in, that phone then signs in a second time at Homeframe's own form.

With it, the proxy tells Homeframe who signed in, in a header such as
`Remote-User`, and Homeframe gives that phone an ordinary session for the
account the name is mapped to. One sign-in, and the proxy's second factor still
guards it.

Wall panels, tablets and TVs are not affected: they use their own device
tokens, and nothing here touches them. A phone at home that reaches Homeframe
without the proxy signing it in keeps the normal sign-in form.

Code: `backend/homeframe/auth/proxy_signin.py` (the rules) and
`backend/homeframe/core/forwarded.py` (where the socket's own address is kept).
Setting it up: Settings → Network & sign-in → **Sign-in through your proxy**.

## How a request is decided

Every request, before any handler runs:

1. **Who opened the connection.** The socket's own peer address is recorded
   before forwarded headers are applied. `X-Forwarded-For` never counts here.
2. **Is that a trusted proxy?** Only when proxy sign-in is on and the peer is in
   *Proxy addresses* (an IP, a network of /24 or narrower, or a name the server
   resolves, such as the proxy's container name on a shared Docker network).
3. **Identity headers are removed** from every request — `Remote-User`,
   `Remote-Groups`, `Remote-Name`, `Remote-Email` and the configured header —
   so no handler can ever read one. From a trusted proxy the configured header
   is read first; two copies of it are believed neither.
4. **The session.**
   - A valid password session is left alone. The proxy never replaces a
     sign-in someone made on purpose.
   - A proxy session is kept only if this request came from a trusted proxy
     with the *same* name, still mapped to the *same* account, and it is
     younger than *Minutes a proxy sign-in lasts*. Otherwise it is dropped
     from the request and the browser is told to delete it.
   - With no usable session and a mapped name, a new proxy session is signed
     (with the CSRF cookie if the browser has none). It is re-signed when half
     its life has passed, for as long as the proxy keeps vouching.
5. **Admin accounts** are reached only through a mapping that says *Allow the
   admin this way*. Without it the name maps to nobody, and the account's owner
   signs in with the Homeframe password as before. No proxy *group* ever grants
   a Homeframe role.

**Sign out** from a proxy session sends the browser on to *Proxy sign-out
address* (for Authelia, `https://auth.example.com/logout`). Otherwise the proxy
would sign the phone straight back in on the next request.

## With sign-in through your own provider

Homeframe can also sign people in with an OpenID Connect provider directly
([OIDC-SIGN-IN.md](OIDC-SIGN-IN.md)). The two do not interfere: a session made
that way is an ordinary session, which the proxy never replaces, and that flow
never reads an identity header. Where the proxy's forward-auth covers the
whole hostname, proxy sign-in is the one sign-in for that path.

## What an attacker could try

| Attempt | Why it fails |
|---|---|
| Send `Remote-User: someone` straight to the LAN port | The peer is not a trusted proxy: the header is deleted and logged (`proxy_signin_header_ignored`). |
| Send it through the proxy | The proxy sets the header from its own auth answer, which replaces the client's copy (see the snippet below). With no sign-in at the proxy the header is empty and not sent. |
| Add `X-Forwarded-For: <proxy address>` from the LAN | Trust is decided from the socket, never from a forwarded header. |
| `Remote_User`, `remote-user`, two `Remote-User` lines | nginx drops underscore headers and replaces every case of the name; Homeframe refuses repeated copies. |
| Copy a phone's proxy session cookie and use it on the LAN, or after the proxy sign-in ends | A proxy session is good only while the trusted proxy vouches for the same name on that same request. |
| Use a viewer's proxy sign-in to reach the admin | It is a viewer session: admin routes still require the admin role. |
| Get an admin account by being in the proxy's `admins` group | Groups are never read. Admin needs an explicit mapping with *Allow the admin*. |
| Another container or machine on the proxy's network | Trust a single address or the proxy's name rather than the network. A /16 Docker bridge or a whole LAN is refused. |
| Cross-site request riding the proxy's cookie | It can only sign the victim in as themselves; changes still need the CSRF token, which a cross-site page cannot read. |

What it does not defend against: a compromised proxy, or anybody with control
of the Docker host, who can say anything they like. Homeframe cannot tell
whether the proxy asked for a second factor, so the proxy's policy for this
hostname must require one.

## Session lifetime

A proxy session lasts *Minutes a proxy sign-in lasts* (default 60) and is
re-signed while the proxy keeps vouching, so in practice it ends when the
proxy's own session ends. Signing out of the proxy ends it on the next request,
and signing out of Homeframe ends the proxy's session through the sign-out
address. Password sessions keep their own lifetime (Settings → Network & sign-in → *Days a
sign-in lasts*).

## Setting it up with Nginx Proxy Manager and Authelia

1. **Point the proxy host at Homeframe over the Docker network**, if both run in
   Docker on one host, rather than at the host's published port. Through the
   published port every local process arrives from the bridge gateway, which
   cannot be told apart from the proxy. Put Homeframe on NPM's network, set
   the proxy host's *Forward Hostname* to the Homeframe container's name, and
   trust NPM's container name in step 4.
2. **Require a second factor for the hostname** in Authelia's
   `access_control`. Keep any `bypass` rule for the home network: at home the
   proxy then sends no name, and phones use the sign-in form as before.

   ```yaml
   - domain: "homeframe.example.com"
     networks: ["lan"]
     policy: "bypass"
   - domain: "homeframe.example.com"
     policy: "two_factor"
   ```

3. **Pass the name on, replacing the client's copy.** In the proxy host's
   *Advanced* tab, below the usual Authelia `auth_request` block, add
   `auth_request_set` and a `location /` of your own. NPM leaves its default
   `location /` out when the advanced config has one, and nginx does not
   inherit `proxy_set_header` into a location that sets its own, so
   everything the default location did is repeated here.

   ```nginx
   auth_request_set $authelia_user $upstream_http_remote_user;

   location / {
     proxy_set_header Upgrade $http_upgrade;
     proxy_set_header Connection $http_connection;
     proxy_http_version 1.1;
     # Set from Authelia's answer; whatever the client sent is replaced.
     # Empty (home bypass, or nobody signed in) sends no header at all.
     proxy_set_header Remote-User $authelia_user;
     proxy_set_header Remote-Groups "";
     proxy_set_header Remote-Name "";
     proxy_set_header Remote-Email "";
     include conf.d/include/proxy.conf;
   }
   ```

   The `X-Forwarded-For $remote_addr` line in the `/authelia-auth` location
   matters as much as ever: appending the client's value lets a visitor claim
   a home address and match the bypass rule.

4. **In Homeframe**, Settings → Network & sign-in:
   - *Reverse proxy address*: add NPM's container address, so the phone's
     address and `https` are believed from it (restart to apply).
   - *Sign-in through your proxy*: turn it on, set *Proxy addresses* to NPM's
     container name (for example `npm`), *Proxy sign-out address* to
     `https://auth.example.com/logout`, and map each Authelia username to a
     Homeframe account.
   - The note at the top of the section says what the server saw on that very
     request. Opened through the proxy it should say "came through the
     trusted proxy … signed in there as …".

### Admin through the proxy: the trade-off

*Allow the admin this way* is off by default. Off, an admin account behind the
proxy still asks for its Homeframe password: two sign-ins for admin work, but a
stolen proxy session alone never reaches the admin. On, the proxy's sign-in
(with its second factor) is the only lock in front of the admin, which is
stronger than a password alone but makes the proxy's user list and session
store part of Homeframe's admin security. A middle way: give the phone its own
viewer account with the same boards, mapped through the proxy, and keep the
admin account for the password form.

## The phone app away from home

The Homeframe app as someone's personal app ([phone-app.md](help/phone-app.md))
uses the house's public address when the home one does not answer: the first
domain name under *Names this server answers to*, over https. It sends its
device token (`X-Panel-Token`) on every call. Homeframe accepts a device token
whatever the proxy says about who is signed in; the proxy's `Remote-User` is
for browser sessions only.

The proxy is the question. Authelia decides by host, path and network, never
by a request header, so it cannot tell the app's calls from anyone else's. Two
ways through:

1. **Sign in once in the app** (nothing to change). The app's board is a web
   page: away from home it shows the proxy's sign-in page, and the app sends
   that page's cookies with its own background calls, so the session covers
   them until it ends. Then the app asks the person to sign in again.
2. **Let the two background calls through.** They answer only to a device
   token. Put this rule above the rule for the Homeframe hostname:

   ```yaml
   - domain: "homeframe.example.com"
     resources:
       - "^/api/agent/personal$"
       - "^/api/messages/[a-f0-9]{12}/seen$"
       - "^/api/messages/[a-f0-9]{12}/opened"
       - "^/api/agent/app-update(/apk)?$"
       - "^/api/agent/personal/(quick|do|share)$"
     policy: "bypass"
   ```

   The third, `/api/messages/<id>/opened`, is the **Got it** button on an ntfy
   or Home Assistant app notification (docs/MESSAGES.md, "Notifications on
   their phone"). It answers only to a key made for that one message, and a
   tap on the notification itself (a GET) only goes on to the board, which
   stays behind the sign-in.

   The fourth is the app's own update (#111, docs/TABLET-APP.md "Updates
   without ADB"): the check for a newer version and its download, both only
   to a device token. Leave it out and the app updates at home only.

   The fifth is Quick add, Share to Homeframe and the chores widget's ticks
   (#127, docs/TABLET-APP.md "Quick add"). They take the device token from
   the `X-Panel-Token` header only. Leave it out and what the phone adds away
   from home waits on the phone until it is home or signed in.

   `/api/agent/personal` is the check for messages (what the app shows as a
   notification, and the next event for its widget); `/api/messages/<id>/seen`
   is a notification's tap. Without a valid device token both answer 401 or
   403 and say nothing. Everything else, the board included, stays behind the
   second factor.

   Trade-off: those two paths are reachable from the internet without the
   proxy's second factor, so a stolen phone's device token works there
   until it is revoked (Rooms & people → Accounts, or the screen's
   *Forget*). The same token already opens the board from the home network.

Keep the `X-Forwarded-For $remote_addr` line described above in place, so a
caller cannot claim a home address to match the LAN bypass instead.

## Turning it off (rollback)

- **Quickest:** untick *Let the proxy sign phones in* and save. Every proxy
  session stops working on its next request; password sessions are untouched
  and the sign-in form is back.
- **Proxy side:** restore the proxy host's previous advanced config (remove the
  `auth_request_set` line and the `location /` block); NPM puts its default
  location back. Homeframe then never sees the header, which has the same
  effect.
- **Older Homeframe:** a release without this feature ignores the header.
  Proxy sessions are signed under their own salt, so to that release they fail
  their signature: proxy-signed-in phones see the sign-in form, and a copied
  proxy cookie is not a fourteen-day session there. Password sessions carry
  over unchanged in both directions.
