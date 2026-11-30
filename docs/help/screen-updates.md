# Screen updates

Homeframe keeps the software on your Raspberry Pi and mini PC screens up to date from **Settings**, then **System**, under **Raspberry Pi screens**. Each screen's **Device** tab shows its version too.

## How a screen stays up to date

A screen has two kinds of software, and each is updated its own way:

- **The system** (Raspberry Pi OS or Debian, its drivers and security fixes) comes from the official Raspberry Pi and Debian servers, the same as on any Pi or PC. Homeframe installs it on the schedule you choose. See **System updates** below.
- **The Homeframe parts** (the screen software) come from your Homeframe server, signed by it. The screen checks the signature and refuses anything else.

So you never need to write the card or USB stick again to update a screen. The Homeframe image is only rebuilt when the part that sets up a new screen on its first start changes, or for a major new release of Raspberry Pi OS or Debian. A screen you already have keeps working and keeps updating either way; a new image only matters for the next screen you set up. [How the images are made](images.md)

## The screen software

When you update Homeframe, it brings a new version of the screen software with it. A screen that is behind says so: **0.4.1 is available**.

- **Update** on a screen's row updates that screen now.
- **Update all screens** updates one screen first. The others follow once it has kept the new version. If the first one goes back to its old version, the others wait, so a bad update reaches one screen, not all of them.

What happens on the Pi:

1. It downloads the new version from your Homeframe server and checks that your server signed it. Anything else is refused, so nobody on your network can slip in other software.
2. It installs the new version beside the one it runs, and switches over. The screen goes blank for about a minute.
3. It waits up to 3 minutes for the new version to report in with its page showing. If that does not happen, it switches back to the old version by itself, and the row says what it kept: **Kept 0.4.0: the new version did not start.**

A screen never moves to an older version this way. To go back to an older version, set it up again from **Add a screen**.

## When your server's address changes

A screen remembers your Homeframe server by its signing key, not only by its address. If the server gets a new address (a new lease from your router, say), the screen looks for it on your network, the same way it found it when it was set up, and moves to the new address only when the server there proves it holds the same key. Another device can answer on your network, but it cannot prove the key, and it could not install anything anyway: every update is signed by your server. If an address proves the key but does not hand over the update, the screen keeps looking.

This needs the network to pass mDNS (most home networks do; see [Finding the server on your network](network-discovery.md)). Without it, give the server a fixed address on your router.

## Test builds

For people who work on Homeframe itself. Under **Raspberry Pi screens**, **Allow test builds** turns on for an hour. A screen's **Device** tab then offers **Send a test build**: the screen software this server carries, marked as a test, installed on that one screen the same way as an update (beside the running version, switching back by itself if it does not start). Activity says when it was sent and how it ended. The next normal **Update** puts the release back, even at the same version.

`tools/agent-test-build.py` can stage a different build to send: `--broken` (one that never starts, to watch the screen switch back) or `--tampered` (one whose signature does not match, to watch the screen refuse it). A screen installs a test build only from the test channel and only within its hour, and never takes one as a normal update.

## Reinstall to turn on updates

A screen set up before updates existed says **Reinstall from the admin to turn on updates**. Set it up again from **Add a screen**, or with **Reinstall the agent** on its **Device** tab. It keeps its name, room and board.

A screen also needs a reinstall if your Homeframe server's data was lost or restored onto a new server: the screen only accepts updates signed by the server it was installed from.

## System updates

Raspberry Pi OS and Debian have their own updates (security fixes, drivers), from their official servers. Each row shows how many are waiting.

Turn on **Install system updates every night** and choose the time (03:30 unless you change it). Each screen installs them within about 15 minutes of that time, or in the two hours after it if it was off or busy. If an update needs a restart, the screen restarts only when it is safe:

- it is resting (on its screensaver) or off;
- nobody touched it for 10 minutes;
- no alarm is ringing or due in the next hour.

Otherwise it waits, for up to 3 hours, and tries again the next night.

A screen set up from a Homeframe image installs its system updates at 03:30 from the start, even before you turn this on: an image screen is meant to look after itself. Once you change the setting, on or off, every screen follows your choice.

## If an update does not finish

- **"Kept 0.4.0: the download was not signed by your Homeframe server"**: the screen was installed from another server, or this server's data was replaced. Reinstall the screen.
- **"Kept 0.4.0: it did not come back on the new one"**: the screen stopped reporting during the update. Check that it has power and Wi-Fi; it switches back by itself if the new version did not start.
- **"Kept 0.4.0: could not download it"**: the screen found your Homeframe server but the download did not finish. Try again; check the screen's Wi-Fi.
- **"Kept 0.4.0: could not download it: your Homeframe server was not at its last address, and was not found on the network"**: the server's address changed and the screen could not find it by mDNS. Check that the screen and the server are on the same network, or give the server a fixed address.
- **"Kept 0.4.0: a test build came as a normal update"** or **"the test build has expired"**: a test build was sent after its hour, or by the wrong route. Send a new one from the **Device** tab.
