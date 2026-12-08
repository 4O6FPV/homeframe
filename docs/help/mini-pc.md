# Use a mini PC as a screen

A small PC behind a monitor makes a strong wall screen. A Ryzen or Intel N100 mini PC runs everything Homeframe has, with every effect and several live cameras, and it is often cheaper than a Pi 5 with its case, power supply and card.

## Which mini PC

| Mini PC | What you get |
|---|---|
| AMD Radeon or Intel graphics, about 2020 or newer, 4 GB of memory or more | Everything, with every effect and several live cameras |
| Older or slower mini PCs | Everything, with lighter effects |
| A mini PC whose graphics are not working | No live camera video, simpler motion. Install the graphics firmware to get more. |

It must be a 64-bit PC (almost every PC from the last 15 years is). NVIDIA graphics are not tested.

## What you need

- The mini PC, its power supply, and a screen.
- A USB stick of 4 GB or more. Everything on it is erased.
- A computer to write the stick on, with [Raspberry Pi Imager](https://www.raspberrypi.com/software/), [balenaEtcher](https://etcher.balena.io/) or [Rufus](https://rufus.ie/) (all free).
- A network cable, or your Wi-Fi name and password.

**Installing Homeframe erases the mini PC's disk, Windows included.** Copy off anything you want to keep first.

## Download the Homeframe image

1. In Homeframe, open **Screens**, then **Add a screen**, then **Mini PC**.
2. Choose **Download the Homeframe image**. The file is called `homeframe-pc-amd64.iso`. It is the version that matches your Homeframe server.
3. To check the download, compare it with **Its checksum (SHA-256)**, next to the link. On Windows run `certutil -hashfile homeframe-pc-amd64.iso SHA256`; on a Mac or Linux run `shasum -a 256 homeframe-pc-amd64.iso`. The answer must match the checksum file. This step is optional.

## Write the USB stick

Use any one of these:

- **Raspberry Pi Imager**: for **Device**, pick **No filtering**. For **Operating System**, choose **Use custom** and pick the file. For **Storage**, pick the USB stick. Skip the customization; the PC asks for what it needs.
- **balenaEtcher**: **Flash from file**, pick the file, pick the USB stick, **Flash**.
- **Rufus** (Windows): pick the USB stick and the file, and choose **Start**. When Rufus asks how to write it, choose **DD mode**.

## Start the PC from the stick

1. Put the stick in the mini PC, connect the screen (and the network cable, if you use one), and switch it on.
2. Straight away, press its boot menu key a few times. It is usually **F7**, **F11**, **F12** or **Esc**, depending on the maker; the first screen often says which. Pick the USB stick.
3. One screen asks to erase the disk it names. Check that it is the mini PC's own disk, and confirm.
4. Only if no network cable is plugged in: it asks for your Wi-Fi name and password.
5. It installs by itself for about 15 to 20 minutes, then restarts. Take the stick out.
6. The screen shows **Set up this screen**, the name of the Homeframe server it found, a code like `K7P-4QX`, and under it a **Setup key** like `ABCD-EFGH`.

If the PC has no network when it starts (no cable, and no Wi-Fi set during the install), the screen shows its own Wi-Fi setup: pick your network there and type its password.

## The new setup stick (no network needed)

A newer image, `homeframe-pc-amd64-setup.iso`, starts the PC straight into Homeframe's own setup screens and installs from the stick itself. It needs no network, and takes a few minutes, not 15 to 20. It is not the download in **Add a screen** yet: until it is, the steps above are the way that is supported, and this one is for trying out. Write it to a USB stick the same way.

1. Put the stick in the mini PC and start the PC from it, as above. The Homeframe mark shows, then **Welcome to Homeframe**. A mouse, a keyboard or a touchscreen all work.
2. **Network**: with a network cable plugged in there is nothing to do. Without one, pick your Wi-Fi network and type its password, or choose **My network is not listed** for one that hides its name. You can also choose **Skip for now**: the install does not need a network.
3. **Disk**: the PC's internal disks are listed by size and model, with what is on each. Pick one, tick **Erase everything on** that disk, and choose **Erase and install**. Everything on that disk is deleted, Windows included. USB disks and the stick itself are never offered.
4. It shows each step and a percentage, for two to five minutes.
5. When it says **Homeframe is installed**, take the stick out and choose **Restart now**.
6. The screen shows **Set up this screen**, with its code and setup key, as above. If you joined Wi-Fi during setup, the screen joins it by itself. The password is kept only in the PC's own network settings, readable by the system alone.

If setup stops with **Homeframe was not installed**, it shows the last lines of its log and you can try again; the stick is not changed. If it says **No disk to install on**, the PC has no internal disk of 8 GB or more that Homeframe may erase: a disk that is part of a RAID or LVM set is never offered. If the screen stays dark after the Homeframe mark, start from the stick again and pick **Set up Homeframe (if the screen stays dark)** in the first menu.

## Adopt it

1. In Homeframe, open **Screens**, then **Add a screen**. The PC is listed under **Waiting to be set up**.
2. Choose **Adopt** and type the code shown on the screen.
3. Type the **Setup key** shown under the code. The dash and capital letters do not matter.
4. Give it a name and a room, and choose its board.

The setup key proves the screen is talking to your Homeframe, not another one on the network: the screen only trusts the server that knew its setup key. If Homeframe says the setup key does not match, check it on the screen and type it again. If the screen found a Homeframe that is not yours, choose **Not this Homeframe** on the screen.

You never need to install it again for updates. See [Screen updates](screen-updates.md).

## Settings in the PC's firmware (BIOS)

These make the screen come back by itself after a power cut. Open the firmware settings by pressing **Del** or **F2** as the PC starts. The names differ between makers; look under **Power**, **Chipset** or **Advanced**.

- **Restore on AC power loss**: set it to **Power On** or **Last State**, so the PC starts again when the power comes back.
- **Sleep and ErP**: turn **ErP** (or "deep sleep") off if the PC will not start by itself after a power cut. Leave sleep off; Homeframe turns the screen off, not the PC.
- **Wake-on-LAN** (optional): turn it on if you want to start the PC from the network.

## Other way: install Debian yourself

If you would rather install the system yourself, Homeframe can install itself on Debian. In **Add a screen**, then **Mini PC**, open **Other ways: install Debian yourself**.

1. Download the **Debian 13 netinst** image from [debian.org](https://www.debian.org/distrib/netinst) (the "amd64" one).
2. Write it to a USB stick with Rufus, balenaEtcher or Raspberry Pi Imager as above. On Linux you can also use `dd`: `sudo dd if=debian-13-amd64-netinst.iso of=/dev/sdX bs=4M status=progress` (replace `sdX` with the stick; everything on it is erased).
3. Start the PC from the stick and choose **Install**. When it asks how to partition, choose to use the entire disk. This erases everything on it, Windows included, so back up first.
4. When it asks for a root password, **leave it empty**. Debian then lets the user you make next use `sudo`.
5. At **Software selection**, untick everything except **SSH server** and **standard system utilities**. Untick the desktop: the screen brings its own.
6. When it has restarted, sign in with your user and run `sudo apt install curl`.
7. Then paste the line from **It already has Debian** in Homeframe. It installs the screen software, restarts once and shows a code. Adopt it as above.

Or choose **Adopt over SSH**: Homeframe signs in to the PC once with its password (it is not kept) and installs the screen software itself. See [SSH and the address](raspberry-pi-ssh.md); the steps are the same for a mini PC.

## What is not supported

- **32-bit systems.** Use the 64-bit (amd64) image.
- **Ubuntu.** Its Chromium only comes as a snap, which the screen cannot use. Use the Homeframe image or Debian instead.

## Common problems

- **The PC starts Windows, not the stick**: press the boot menu key sooner, or turn off **Fast Boot** in the firmware settings. Some PCs also need **Secure Boot** off.
- **The screen says it cannot find a Homeframe server**: check that the PC and your Homeframe server are on the same home network. You can also type the server's address on the screen.
- **It works but looks slow, in the light tier**: the graphics are not working. On Debian, run `sudo apt install firmware-amd-graphics` (AMD) or `sudo apt install intel-media-va-driver` (Intel), then restart.
