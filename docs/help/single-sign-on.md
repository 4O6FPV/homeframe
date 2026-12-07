# Single sign-on (Authelia, Authentik)

A sign-in service in your reverse proxy signs people in once for all your home apps. Homeframe can trust it, so people signed in there open Homeframe without a second password.

## What it adds

One sign-in, two-factor sign-in from outside, and Homeframe accounts linked to your existing users.

## Do you need it?

No. Homeframe's own sign-in works on its own. If your sign-in service speaks OpenID Connect, you can also put its button on Homeframe's own sign-in page instead: see [Sign in with your own provider](sign-in-with-your-provider.md).

## What to set up, and where

1. Set up [Authelia](https://www.authelia.com/integration/proxies/introduction/), Authentik or oauth2-proxy in front of Homeframe, configured to send the signed-in user's name in a header (usually `Remote-User`).
2. In Homeframe: Settings → Network → **Sign in through your proxy**: the proxy's address, the header name, and which proxy user is which Homeframe account (and whether they may open the admin).

Homeframe only trusts the header from the proxy's address, and removes it from everyone else.

## How Homeframe finds it

The settings page shows what the last request looked like: which address it came from, whether that is your proxy, and the user name it carried.

## Common problems

- **The normal sign-in page appears**: the proxy user is not linked to a Homeframe account, or the request did not come from the proxy address you set.
