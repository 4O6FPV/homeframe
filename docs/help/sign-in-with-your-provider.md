# Sign in with your own provider (OpenID Connect)

If your house already runs a sign-in service such as Authentik, Authelia or Keycloak, people can use it to sign in to Homeframe: the admin on a computer, and a phone's browser or the phone app away from home.

## What it adds

A **Sign in with…** button on Homeframe's sign-in page. People sign in at your provider, with whatever second factor it asks for, and their groups there decide whether they are an admin, an adult or a kid here. Change someone's group at the provider and it takes effect the next time they sign in.

## Do you need it?

No. Homeframe's own usernames and passwords work on their own, and they keep working after you turn this on. They are the way in when your provider is down, so keep your admin password. Homeframe never needs a cloud account.

This is different from [single sign-on through your proxy](single-sign-on.md), where the proxy signs people in before they reach Homeframe. You can use either, or both.

## What to set up, and where

1. In Homeframe, open Settings → Network & sign-in → **Sign in with your own provider**. Copy the **redirect address**. If people open Homeframe on more than one address (at home and away), register each one. The page shows both.
2. At your provider, add Homeframe as an OpenID Connect app (a "client") with that redirect address. The examples below show how. Note the issuer address, the client ID and the client secret.
3. Back in Homeframe, fill in **Issuer address**, **Client ID** and **Client secret**, and press **Test**. Homeframe reads your provider's settings and says what it found.
4. Under **Groups and roles**, name the groups that are admins, adults and kids. Someone in none of them cannot sign in. In more than one, the highest role counts.
5. Turn on **Offer this on the sign-in page** and save.

The first time someone signs in, Homeframe makes them an account. To connect an account that already exists instead:

- **Yours:** press **Link my account** while signed in. You sign in at your provider once, and that sign-in is connected to the account you are using.
- **Someone else's:** under **Link by email**, pair their email at your provider with their Homeframe account. It links the first time they sign in, and only if your provider says the address is verified. Admin accounts are not linked this way.

### Authentik

1. Applications → Providers → **Create** → OAuth2/OpenID Provider.
2. Client type **Confidential**. Under Redirect URIs, add Homeframe's redirect address (Strict).
3. Choose a **Signing Key**. Without one, Authentik signs with the client secret, and Homeframe refuses those sign-ins.
4. Create an Application that uses the provider.

In Homeframe:

| Setting | Value |
| --- | --- |
| Issuer address | `https://authentik.example.com/application/o/homeframe/` (the provider's *OpenID Configuration Issuer*) |
| Scopes to ask for (Advanced) | `openid profile email` |
| Claim that lists groups | `groups` |

### Authelia

In Authelia's `configuration.yml`:

```yaml
identity_providers:
  oidc:
    clients:
      - client_id: 'homeframe'
        client_name: 'Homeframe'
        client_secret: '$pbkdf2-sha512$…'   # authelia crypto hash generate pbkdf2
        authorization_policy: 'two_factor'
        require_pkce: true
        pkce_challenge_method: 'S256'
        redirect_uris:
          - 'https://homeframe.example.com/api/auth/oidc/callback'
        scopes: ['openid', 'profile', 'email', 'groups']
        token_endpoint_auth_method: 'client_secret_basic'
```

In Homeframe, type the secret itself (not its hash):

| Setting | Value |
| --- | --- |
| Issuer address | `https://auth.example.com` |
| Scopes to ask for (Advanced) | `openid profile email groups` |
| Claim that lists groups | `groups` |

### Keycloak

1. Clients → **Create client** → OpenID Connect, Client ID `homeframe`.
2. **Client authentication** on, and only **Standard flow** ticked.
3. Valid redirect URIs: Homeframe's redirect address. The secret is on the **Credentials** tab.
4. To send groups: the client's **Client scopes** → `homeframe-dedicated` → **Add mapper** → By configuration → **Group Membership**. Token Claim Name `groups`, **Full group path** off, **Add to ID token** on.

In Homeframe:

| Setting | Value |
| --- | --- |
| Issuer address | `https://keycloak.example.com/realms/home` (your realm's name) |
| Scopes to ask for (Advanced) | `openid profile email` |
| Claim that lists groups | `groups` |

## Signing out

All of these are optional, under **Signing out** on the same page.

**Sign out of your provider when signing out of Homeframe.** This is off until you turn it on. While it is off, signing out of Homeframe leaves the person signed in at your provider, so the **Sign in with…** button lets them back in without asking. That is fine on a personal phone and less so on a shared tablet. To turn it on:

1. Copy the **return address after signing out** from the page and register it at your provider (Keycloak: *Valid post logout redirect URIs*; Authentik: add it to the provider's Redirect URIs).
2. Turn the setting on and save. It applies to sign-ins made after that.

It needs a provider with a sign-out address. **Test** says whether yours has one. Authelia does not, so the setting does nothing there.

**Let your provider sign people out of Homeframe.** When someone signs out at your provider, or you end their session there, your provider can tell Homeframe, and that person is signed out of Homeframe within moments instead of at their next sign-in. Copy the **back-channel logout address** from the page into your provider's settings for the Homeframe app (Keycloak: *Backchannel logout URL*, with *Backchannel logout session required* on). Your provider's server must be able to reach that address. Nothing happens until you register it, and you can turn the setting off to refuse these messages altogether.

**Let your provider's sign-out page sign people out of Homeframe.** Some providers sign people out through the browser instead: their sign-out page opens each app's front-channel logout address in a hidden frame. Copy the **front-channel logout address** from the page into your provider's settings for the Homeframe app (Keycloak: turn on *Front channel logout*, fill in *Front-channel logout URL*, and keep *Front-channel logout session required* on). Only sign-ins made after this update can be ended this way. If your provider can do both, use the back channel: it also works when the person's browser is closed.

**AI assistants go too.** An AI assistant someone connected to Homeframe while signed in through your provider is disconnected when your provider ends that session, or signs that person out. Activity says which.

Your provider can only end sign-ins it made. Someone signed in with their Homeframe password stays signed in.

What each provider supports: [docs/OIDC-PROVIDERS.md](../OIDC-PROVIDERS.md).

## How Homeframe finds it

From the issuer address alone: Homeframe reads `/.well-known/openid-configuration` under it. **Test** shows whether that worked, whether your provider publishes signing keys, and whether it offers the scopes you ask for. The client ID and secret are only checked by your provider when somebody signs in.

## Common problems

- **"Could not reach your sign-in provider"**: the Homeframe server itself must be able to open the issuer address. From inside Docker, a name that works in your browser may not resolve.
- **Your provider says the redirect address is wrong**: register the exact address shown in Homeframe, including `https` and any port, for every address people use.
- **"That account may not use Homeframe"**: the person is in none of the groups you named, or the groups are not being sent. Check the claim name, and at Keycloak that Full group path is off (otherwise groups arrive as `/family`).
- **"Your sign-in provider's answer could not be verified"**: often the clock on one of the two servers is wrong, or (Authentik) no signing key was chosen.
- **"Sign in to this account with its Homeframe password"**: an admin account with a Homeframe password is only signed in by your provider while it lists that person in an admin group. The provider can never demote that account.
- **Signing out of Homeframe shows an error page at your provider**: the return address after signing out is not registered there. Register the exact address shown in Homeframe, or turn off **Sign out of your provider when signing out of Homeframe**.
- **Someone you signed out at your provider is still signed in to Homeframe**: check that the back-channel logout address is registered at your provider, and that your provider's server can reach it (from inside Docker, the name people use in a browser may not resolve). A sign-in made with a Homeframe password is never ended by your provider. With the front channel, the person must sign out at the provider in a browser, and the provider must name the session (*session required*).
- **A new person has no board**: choose **Board for new adults and kids**, or give them one under People.
- **Away from home, behind a proxy with its own sign-in**: either let the proxy sign people in ([Single sign-on](single-sign-on.md)), or let it pass Homeframe through and use this. Both at once ask people to sign in twice only if the proxy is not set up to sign them in to Homeframe.

How it is built and what it defends against: [docs/OIDC-SIGN-IN.md](../OIDC-SIGN-IN.md).
