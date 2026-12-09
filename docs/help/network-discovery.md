# Found on the network

Homeframe announces itself on your home network (mDNS, the same way printers do), so Home Assistant finds it, and screens and TVs find it again after its address changes.

## Do you need it?

Recommended. Without it, type Homeframe's address where you are asked for it, and keep the server's address fixed.

## What to set up, and where

- **The add-on** and the included `docker-compose.yml` already use host networking.
- **Your own Docker setup**: run Homeframe with [host networking](https://docs.docker.com/engine/network/drivers/host/) (`network_mode: host`), or run the compose file's small `announce` service beside it.

Announcements do not cross between networks (VLANs) unless your router repeats mDNS. Homeframe does not rely on that:

- **Screens that are set up tell new ones.** Every Raspberry Pi and mini PC screen that is already set up announces Homeframe's address on its own network. A new screen on that network finds Homeframe through it. This is on by default. To turn it off: Settings → System → **Raspberry Pi screens** → **Help new screens find Homeframe**.
- **Home Assistant tells them too**, on its own network, when the [Homeframe integration](homeframe-integration.md) is installed. The same switch turns it off.
- **By name.** A new screen also asks your network for `homeframe`, `homeframe.<your network's domain>` and `homeframe.local`, on port 8080. If your router lets you name devices, naming the server `homeframe` is enough.

None of this decides what a screen trusts. An announcement, relayed or not, only says where to ask. The screen is set up only when you type its code and its setup key in Homeframe, and it trusts only the server that was told that setup key. Somebody on your network who announces a false address gets a screen that shows a code, and nothing more.

## If the screen can't find your Homeframe

A new screen says **Looking for Homeframe on your network**. You can press **Type the address instead** at any time; after about ten seconds it says so itself if it has found nothing.

1. In Homeframe, open **Screens**, then **Add a screen**. It shows the address to type: numbers with dots between them, then `:8080`.
2. On the screen, press **Type the address instead**, type that address with the keys on the screen (or a keyboard), and press **Connect**.
3. The screen shows its code and setup key. Adopt it as usual.

Why a screen does not find Homeframe by itself:

- **It is on another part of your network.** Wired and Wi-Fi devices, or a separate network (VLAN) for smart home devices, can be on different networks behind one router. Announcements stay on the network they are made on. Once one screen on that network is set up, the next ones there find Homeframe through it.
- **It is on a guest Wi-Fi network.** Guest networks keep devices away from the rest of your home, and usually from Homeframe itself. Use your main Wi-Fi network.
- **The router keeps Wi-Fi devices apart** ("client isolation" or "AP isolation"). Turn that off for your home network.
- **Homeframe is switched off**, or still starting.

If the screen says **Homeframe did not answer** at the address you typed, the screen cannot reach the server at all: check the address, and that the screen's network is allowed to reach the server's.

## How Homeframe finds it

Homeframe checks that it is announcing on a real network interface.

## Common problems

- **Home Assistant does not show Homeframe as discovered**: Homeframe is in a bridged container, or on another VLAN. Add the integration by address.
- **A new screen keeps looking**: see [If the screen can't find your Homeframe](#if-the-screen-cant-find-your-homeframe).
