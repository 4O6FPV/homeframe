# Found on the network

Homeframe announces itself on your home network (mDNS, the same way printers do), so Home Assistant finds it, and screens and TVs find it again after its address changes.

## Do you need it?

Recommended. Without it, type Homeframe's address where you are asked for it, and keep the server's address fixed.

## What to set up, and where

- **The add-on** and the included `docker-compose.yml` already use host networking.
- **Your own Docker setup**: run Homeframe with [host networking](https://docs.docker.com/engine/network/drivers/host/) (`network_mode: host`), or run the compose file's small `announce` service beside it.

Announcements do not cross between networks (VLANs) unless your router repeats mDNS.

## How Homeframe finds it

Homeframe checks that it is announcing on a real network interface.

## Common problems

- **Home Assistant does not show Homeframe as discovered**: Homeframe is in a bridged container, or on another VLAN. Add the integration by address.
