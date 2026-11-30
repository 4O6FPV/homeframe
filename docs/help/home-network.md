# Your home network

Homeframe can tell someone at home from someone on the internet only if it knows your home network's address range.

## What it adds

- A guest board that anyone on your home Wi-Fi can open without an account.
- Rules and boards that change "when at home".

## Do you need it?

Only for those features. Until it is set, nobody gets in without an account, which is the safe default.

## What to set up, and where

Settings → Network → **Home network**: your network's range, in CIDR notation, as your router shows it (often the first three parts of your devices' addresses followed by `.0/24`). Add each VLAN that should count as home.

If Homeframe is behind a reverse proxy, also set the proxy's address ([Remote access](remote-access.md)), or every visitor looks like they are at home.
