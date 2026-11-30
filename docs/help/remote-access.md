# Remote access

Use your boards and the admin away from home. Homeframe does not open itself to the internet; you put something in front of it.

## Do you need it?

Only if you want Homeframe on your phone away from home. Everything else works on your home network.

## The options

1. **A private network (easiest, safest).** [Tailscale](https://tailscale.com/kb/1017/install) or WireGuard on the server and your phones. Nothing is exposed to the internet. Add the Tailscale name under Settings → Network → Names this server answers to.
2. **A tunnel.** [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) gives you an HTTPS address without opening ports.
3. **A reverse proxy with your own domain.** Homeframe includes Caddy: `docker compose --profile tls up -d` with `HOMEFRAME_HOSTNAME` set. Nginx Proxy Manager and Traefik work too. See [A domain name and HTTPS](https-and-domain.md).

## What to set in Homeframe

Settings → Network:
- **Names this server answers to**: add the outside name (for example `home.example.com`).
- **Reverse proxy address**: the proxy's IP address, so Homeframe sees each visitor's real address. Without it, every outside visitor looks like the proxy, which breaks rate limits and the guest board.
- **Home network**: so outside visitors are never treated as guests at home ([Your home network](home-network.md)).

For one sign-in across your home apps, with two-factor from outside, see [Single sign-on](single-sign-on.md).

## Common problems

- **"Invalid host"**: the outside name is not under Names this server answers to. This needs a restart.
- **Signed out on every visit**: the proxy strips cookies or serves plain http; use HTTPS end to end at the proxy.
- **Live camera video is slow away from home**: expected; phones use a relayed stream away from home.
