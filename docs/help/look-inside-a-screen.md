# Look inside a screen: device report and remote access

A screen set up from a Homeframe image has no sign-in: nobody can log in to it with a keyboard, and that is on purpose. When you need to see what the screen's computer detected (a USB microphone, a camera, a touchscreen that does nothing), there are two ways in, both from the admin.

## What you need

- A screen running Homeframe's own agent on a mini PC or a Raspberry Pi. Tablets and screens run by another kiosk app do not have this.
- Screen software 0.7.1 or newer. Screens update themselves; a screen that was already installed needs nothing else.
- The screen switched on and connected.
- An admin account. Other accounts cannot see or use either.

## Where

**Screens**, the screen, **Device**, the section **Look inside this screen**.

## The device report

Press **Get the device report**. Within half a minute the report appears in a box you can scroll, with **Copy** and **Download**.

| Heading | What it tells you |
|---|---|
| **This device** | The computer's model, system, kernel, processor, memory, disks, graphics driver, and the drivers loaded for sound, video and input. |
| **USB devices** | Every USB device, as `lsusb` prints it, and under each one the driver every part of it got. |
| **Sound** | The sound cards the system has a driver for, and what the sound server lists as speakers and microphones. |
| **Cameras** | Each camera the system can use. |
| **Touch and keyboards** | Touchscreens, keyboards, mice and buttons. |
| **Displays** | Each display connector, whether something is plugged in, and the picture sizes it offers. |
| **Network** | Each network interface, whether it is up, and whether a radio is switched off. No addresses and no Wi-Fi names. |
| **Recent system messages** | The last 200 kernel messages and the last lines the Homeframe agent and the kiosk browser logged. |

How to read it for a device you just plugged in:

- **It is not under USB devices:** the computer did not see it. Try another port or cable, or a powered hub.
- **It is there, and a line under it says "no driver loaded":** the computer sees it, and the system has no driver for that part of it. Note the two four-character codes after `ID` (for example `046d:0825`): they name the exact device when you search or ask for help.
- **It is there with a driver, but missing under Sound or Cameras:** look at **Recent system messages** for lines that mention it.

What is left out before the report leaves the screen: the screen's key, pairing and Wi-Fi passwords, Wi-Fi names, your server's address, network and hardware addresses, the screen's network name and account names. Your Homeframe server then replaces the names of your people, rooms and screens. A device's own name (what its maker called it) stays. The report is kept only until the server restarts or you ask for another one, and each request is written to Activity.

## Remote access (SSH)

For looking around yourself. It is off unless you turn it on, and it turns itself off again.

1. Choose how to sign in:
   - **With my public key** (better). Paste the line from your `.pub` file, for example `~/.ssh/id_ed25519.pub`. Never the private key.
   - **With a one-time password.** Homeframe makes a password and shows it once. Copy it then; it is not kept anywhere.
2. Choose how long it stays on: 1 hour unless you pick more, 24 hours at most. **Until I turn it off** is offered only with a key.
3. Press **Turn on remote access**.

The section then shows the command to use, `ssh homeframe-support@` and the screen's address, and the time left. `homeframe-support` is a user made for this. It can read the screen's logs (`journalctl -b -u hadash-agent -u hadash-kiosk`) and run the usual tools (`iw dev`, `vcgencmd get_throttled` on a Raspberry Pi) as it is, and it can use `sudo` for everything else, for example `sudo hadash-doctor` or `sudo ls /boot/firmware`. **Turn off** ends it at once, closes any session still open and removes the key or password.

Good to know:

- If the screen has no SSH server yet, it installs one first. That takes a few minutes and needs the internet; the section says so, and says when it failed for lack of a connection. Screens from a Homeframe image made after this version carry the SSH server already, switched off.
- The time limit is kept on the screen. A restart or a power cut does not extend it.
- A screen where you set up SSH yourself (a Raspberry Pi with the install line) keeps its own SSH server and your own sign-in exactly as they are. Homeframe only adds its user and takes it away again.
- While it is on, the screen's Device page and **Device health** say so, and Activity records who turned it on and off.
- You must be on the same network as the screen, or reach it some other way (a VPN). Homeframe does not open anything to the internet.

## Common problems

- **"This screen needs one restart to finish its last update"**: restart the screen (Device, **Restart**) and try again.
- **"The screen's clock and the server's are more than 15 minutes apart"**: the screen has no network time yet. Check its connection, wait a minute, try again.
- **"The screen has no internet connection to download the SSH server"**: give the screen a way out to the internet for a few minutes, or use the device report instead.
- **"This screen has no key from this server"**: the screen was installed without over-the-air updates. Reinstall it from **Add a screen**.
- **`ssh` says "Permission denied"**: with a key, your computer must hold the private half of the key you pasted (`ssh -i` names it). With a password, type the one-time password exactly; capital letters matter.
- **`ssh` warns that the host key changed**: the screen was reinstalled since you last connected. Remove the old line it names from `~/.ssh/known_hosts`.

See also: [Device health](device-health.md) · [Microphone, speaker and camera](wall-screen-sound.md) · [Mini PC](mini-pc.md) · [Raspberry Pi](raspberry-pi.md)
