# Use a mini PC as a screen

A small PC behind a monitor makes a strong wall screen. A Ryzen or Intel N100 mini PC runs everything Homeframe has, with every effect and several live cameras, and it is often cheaper than a Pi 5 with its case, power supply and card.

## Which mini PC

| Mini PC | What you get |
|---|---|
| AMD Radeon or Intel graphics, about 2020 or newer, a processor with 4 or more threads and 8 GB of memory | Everything, plus video on the screen itself ([Watch on a wall screen](watch-on-a-wall-screen.md)), up to 12 live cameras, and full-quality video on an enlarged camera |
| AMD Radeon or Intel graphics, about 2020 or newer, 4 GB of memory or more | Everything, with every effect and several live cameras |
| Older or slower mini PCs | Everything, with lighter effects |
| A mini PC whose graphics are not working | No live camera video, simpler motion. Install the graphics firmware to get more. |

It must be a 64-bit PC (almost every PC from the last 15 years is). NVIDIA graphics are not tested.

## What you need

- The mini PC, its power supply, and a screen. A touchscreen, a mouse or a keyboard: any one of them is enough for the setup.
- A USB stick of 2 GB or more. Everything on it is erased.
- A computer to write the stick on, with [Raspberry Pi Imager](https://www.raspberrypi.com/software/), [balenaEtcher](https://etcher.balena.io/) or [Rufus](https://rufus.ie/) (all free).
- For the screen to find Homeframe afterwards: a network cable, or your Wi-Fi name and password. The install itself needs no network.

The stick starts PCs with UEFI firmware (nearly every PC since about 2012) and older ones with a legacy BIOS. **Secure Boot** can stay on: the stick and the installed system start through Debian's signed boot loader.

**Installing Homeframe erases the mini PC's disk, Windows included.** Copy off anything you want to keep first.

## Download the Homeframe image

1. In Homeframe, open **Screens**, then **Add a screen**, then **Mini PC**.
2. Choose **Download the Homeframe image**. The file is called `homeframe-pc-amd64.iso` and is about 900 MB. It is the version that matches your Homeframe server.
3. To check the download, compare it with **Its checksum (SHA-256)**, next to the link. On Windows run `certutil -hashfile homeframe-pc-amd64.iso SHA256`; on a Mac or Linux run `shasum -a 256 homeframe-pc-amd64.iso`. The answer must match the checksum file. This step is optional.

## Write the USB stick

Use any one of these:

- **Raspberry Pi Imager**: for **Device**, pick **No filtering**. For **Operating System**, choose **Use custom** and pick the file. For **Storage**, pick the USB stick. Skip the customization; the PC asks for what it needs.
- **balenaEtcher**: **Flash from file**, pick the file, pick the USB stick, **Flash**.
- **Rufus** (Windows): pick the USB stick and the file, and choose **Start**. When Rufus asks how to write it, choose **DD mode**.

## Set it up from the stick

1. Put the stick in the mini PC, connect the screen (and the network cable, if you use one), and switch it on.
2. Straight away, press its boot menu key a few times. It is usually **F7**, **F11**, **F12** or **Esc**, depending on the maker; the first screen often says which. Pick the USB stick.
3. The Homeframe mark shows, then **Welcome to Homeframe**. Under the button, **Language** changes the language of the setup screens (English or Arabic), and **Keyboard** sets the layout of a keyboard plugged into the PC (German, French, UK and so on); the keyboard on the screen is the same in every layout. Both work by touch, with a mouse, or with Tab, the arrow keys and Enter. Then choose **Get started**.
4. **Network**: with a network cable plugged in there is nothing to do. Without one, pick your Wi-Fi network and type its password, or choose **My network is not listed** for one that hides its name. You can also choose **Skip for now**: nothing is downloaded during the install.
5. **Disk**: it shows the PC's internal disk by size and model, with what is on it; with several disks, pick one. Choose **Continue**, tick **Erase everything on** that disk, and choose **Erase and install**. Everything on that disk is deleted, Windows included. USB disks and the stick itself are never offered.
6. It shows each step and a percentage. On a mini PC with an SSD this takes about a minute; an older PC or a slow stick takes a few minutes.
7. When it says **Homeframe is installed**, take the stick out and choose **Restart now**.
8. The screen shows **Set up this screen**, the name of the Homeframe server it found, a code like `K7P-4QX`, and under it a **Setup key** like `ABCD-EFGH`.

If you joined Wi-Fi during setup, the screen joins it by itself after the restart. The password is kept only in the PC's own network settings, readable by the system alone. If you skipped the network and no cable is plugged in, the screen shows its own Wi-Fi setup after the restart: pick your network there and type its password.

The keyboard layout you chose stays with the installed screen, for a keyboard plugged into it later. The words on the installed screen are in the language you choose in Homeframe (**Design**, then **Look**, then **Language and units**), not the setup's.

If setup stops with **Homeframe was not installed**, it shows the last lines of its log and you can try again; the stick is not changed. If it says **No disk to install on**, the PC has no internal disk of 8 GB or more that Homeframe may erase. The screen lists each disk the PC does show and why it is not used (a USB disk, the stick itself, part of a RAID or LVM set, smaller than 8 GB).

## Adopt it

1. In Homeframe, open **Screens**, then **Add a screen**. The PC is listed under **Waiting to be set up**.
2. Choose **Adopt** and type the code shown on the screen.
3. Type the **Setup key** shown under the code. The dash and capital letters do not matter.
4. Give it a name and a room, and choose its board.

If the PC is not listed, its screen is still looking for Homeframe: press **Type the address instead** on it and type the address **Add a screen** shows ([why](network-discovery.md#if-the-screen-cant-find-your-homeframe)).

The setup key proves the screen is talking to your Homeframe, not another one on the network: the screen only trusts the server that knew its setup key. That holds however the screen found the address: announced by the server, passed on by another screen or Home Assistant, or typed. If Homeframe says the setup key does not match, check it on the screen and type it again. If the screen found a Homeframe that is not yours, choose **Not this Homeframe** on the screen.

You never need to install it again for updates. See [Screen updates](screen-updates.md).

## Settings in the PC's firmware (BIOS)

These make the screen come back by itself after a power cut. Open the firmware settings by pressing **Del** or **F2** as the PC starts. The names differ between makers; look under **Power**, **Chipset** or **Advanced**.

- **Restore on AC power loss**: set it to **Power On** or **Last State**, so the PC starts again when the power comes back.
- **Sleep and ErP**: turn **ErP** (or "deep sleep") off if the PC will not start by itself after a power cut. Leave sleep off; Homeframe turns the screen off, not the PC.
- **Wake-on-LAN** (optional): turn it on if you want to start the PC from the network.

## If the stick does not start: the text installer

A few PCs cannot start the setup stick: the screen stays dark with both entries of its first menu, or the PC never shows the menu. Each release has a second image for those, `homeframe-pc-amd64-text.iso` (about 800 MB). It is Debian's own installer with Homeframe's answers filled in. It works in plain text screens with a keyboard, and it downloads the system while it installs, so the PC needs a network cable or Wi-Fi during the install, and it takes 15 to 20 minutes.

In **Add a screen**, then **Mini PC**, open **Other ways: the text installer, or Debian yourself** and choose **Download the text installer**. Write it to a USB stick and start the PC from it as above. Then:

1. With a network cable plugged in, it gets an address from your network and checks that the internet answers, and asks nothing when both work. If one does not, it says which and what to check: see [Common problems](#common-problems). Only if no network cable is plugged in: it lists the Wi-Fi networks it found, the strongest first. Choose yours and type its password. A network marked **(no password)** needs none. If your network hides its name, choose **Type the name of a hidden network**. A network marked **(WPA3 only: cannot be joined here)** accepts only the newest Wi-Fi security, which the text installer cannot join: see [Common problems](#common-problems).
2. One screen asks to erase the disk it names. Check that it is the mini PC's own disk, and confirm.
3. It installs by itself for about 15 to 20 minutes, then restarts. Take the stick out.
4. The screen shows **Set up this screen**, with its code and setup key, the same as after the setup stick.

## Other way: install Debian yourself

If you would rather install the system yourself, Homeframe can install itself on Debian. In **Add a screen**, then **Mini PC**, open **Other ways: the text installer, or Debian yourself** and choose **It already has Debian**.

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

- **The PC starts Windows, not the stick**: press the boot menu key sooner, or turn off **Fast Boot** in the firmware settings.
- **The screen stays dark after the Homeframe mark**: start from the stick again and pick **Set up Homeframe (if the screen stays dark)** in the first menu. If it is still dark, use [the text installer](#if-the-stick-does-not-start-the-text-installer).
- **The PC says the stick cannot be started, or names Secure Boot**: Secure Boot normally stays on. A few PCs only trust Windows until you allow other systems: in the firmware settings, look for **Secure Boot** and allow "third-party" or "Microsoft UEFI CA" keys, or turn Secure Boot off.
- **The password was not accepted**: type it again; capital letters matter. If it says it could not connect, the PC may be too far from the router: move it closer and try again.
- **Your Wi-Fi is not on the list**: move the PC closer to the router and choose **Look again**. Networks that need a work or school sign-in are not listed; use a network cable, or choose **Skip for now** and plug a cable in later.
- **The setup says "Plug in a network cable"**: no cable is plugged in, and the PC has no Wi-Fi card that Homeframe can use. Plug a cable in, or choose **Skip for now**: the install does not need a network. The screen needs the cable afterwards to find Homeframe.
- **It says "No disk to install on"**: the PC's own disk is smaller than 8 GB, is part of a RAID or LVM set, or is missing. A USB disk is never offered. The screen lists the disks it found and why each is not used. If the PC's own disk is not on that list at all, open the firmware settings and look for the storage mode (often under **Advanced** or **Storage**): set to **RAID** or **Intel RST**, it can hide the disk; **AHCI** shows it. Then start from the stick again.
- **The text installer says it cannot join your Wi-Fi, or marks it "WPA3 only"**: the text installer joins WPA2 networks, and networks set to WPA2/WPA3 together. It cannot join one that accepts only WPA3, listed or hidden. Plug a network cable from your router into the PC for the install and choose **I plugged in a network cable**. Afterwards, start the PC without the cable: the screen shows its own Wi-Fi setup, which joins WPA3 networks. Or set the Wi-Fi security to **WPA2/WPA3** in your router's settings and choose **Search again**. The setup stick does not have this limit.
- **The text installer says "Your network did not give this PC an address"**: the cable is plugged in, but nothing at its other end handed the PC an address. Check that the cable runs to your router (or to a switch or wall socket that leads to it) and that the router is on; restarting the router often helps. Then choose **Try again**. Nothing on the PC's disk has been changed. If the PC has Wi-Fi, **Use Wi-Fi instead** is offered too. **Type the network settings by hand** is only for a network without automatic addresses: it opens Debian's own questions.
- **The text installer says "This PC cannot reach the internet"** (or that your Wi-Fi network does not reach it): the PC is on your network, but the internet does not answer, and the text installer downloads the system as it installs. Check that a phone on the same network can open a website. If it cannot, restart the router or wait for the connection to come back. If it can, the PC may be on a guest network, or one that asks each device to sign in first: plug it into the router itself, or choose another Wi-Fi network. Then choose **Try again**. The setup stick does not need the internet to install.
- **The text installer says "Plug in a network cable"**: the same, but the text installer cannot go on without a network. Plug a network cable from your router into the PC, wait a few seconds, and choose **Try again**.
- **The screen keeps looking for Homeframe**: press **Type the address instead** on the screen and type Homeframe's address. In Homeframe, **Screens** → **Add a screen** shows it (numbers with dots between them, then `:8080`). This happens when the PC is on another part of your network than the server (wired and Wi-Fi on separate networks, a guest Wi-Fi network). See [If the screen can't find your Homeframe](network-discovery.md#if-the-screen-cant-find-your-homeframe).
- **The clock on the screen is hours off**: the screen takes your home's time zone from Homeframe within a minute of being adopted, usually without a restart (a screen updated from older software restarts its browser once). If it stays wrong, update the screen's software (Settings → System → Wall screens → **Update**), and set the time zone in Home Assistant (Settings → System → General), or `TZ` for the Homeframe server.
- **A USB microphone, camera or touchscreen does nothing, and there is no way to log in to look**: Screens → the screen → Device → **Look inside this screen**. The device report lists what the PC detected, and remote access (SSH) can be turned on for a while. [Look inside a screen](look-inside-a-screen.md)
- **Taps do nothing, or things open by themselves**: the touchscreen may be sending touches nobody made, or touches at positions off the screen. It comes from the touchscreen, its cable or its driver, not from Homeframe. The screen's Device page says so when it sees it (the **touch** reading turns to "phantom touches" or "touches off screen"). Unplug the touchscreen's USB cable and plug it in again, try another USB port or cable, and make sure nothing rests on the glass. Until it is fixed: Screens → the screen → Device → **Ignore touch**. The screen takes no touch and is still a display; a mouse and a keyboard still work.
- **The screen keeps restarting and has a touchscreen**: a touchscreen that sends touches nobody made can stop the screen's display program as it starts. Homeframe listens to the touchscreen for a second before each start and leaves a faulty one out, so the screen comes up as a display; the Device page says **Touch is off on this screen** and why. It is checked again every time the screen starts. Unplug the touchscreen's USB cable and plug it in again, or try another USB port or cable; until then, use a mouse.
- **It works but looks slow, in the light tier**: the graphics are not working. On Debian, run `sudo apt install firmware-amd-graphics` (AMD) or `sudo apt install intel-media-va-driver` (Intel), then restart.
