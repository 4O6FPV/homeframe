# Set up a Pi with Raspberry Pi Imager

The easiest way to make a new wall screen. You open Homeframe's list in Raspberry Pi Imager, write the card, put it in the Pi, and adopt the screen in Homeframe with the code and setup key it shows. You never need a keyboard on the Pi, and you never type its password into Homeframe.

## What you need

- A Raspberry Pi 5, 4 or 3 (see [Raspberry Pi wall screens](raspberry-pi.md) for what each can do), its own power supply, and a screen.
- A microSD card of 16 GB or more, from a known brand.
- A computer with [Raspberry Pi Imager](https://www.raspberrypi.com/software/) **2.0 or newer** (free) and a way to put the card in it. Older versions write the card but drop your Wi-Fi and user settings.
- Your Wi-Fi name and password, or a network cable to the Pi.

## Open Homeframe in Imager

1. In Homeframe, open **Screens**, then **Add a screen**, then **Raspberry Pi**.
2. Choose **Download the Homeframe Imager file**. The file is called `homeframe.rpi-imager-manifest`. It is small: it tells Imager where the Homeframe image is, for the version that matches your Homeframe server. Imager downloads the image itself and checks it.
3. Put the card in your computer and double-click the file. Raspberry Pi Imager opens with **Homeframe** in its list of operating systems.

The file does not open Imager? In Homeframe, open **The file does not open Imager?** and use one of these instead:

- **Open Homeframe in Raspberry Pi Imager**: a link that opens Imager on the same list.
- **The list's address**: in Imager, open **App Options**, then **Content Repository**, choose **Use custom URL**, and paste the address Homeframe shows (it ends in `os_list_homeframe.json`). Use **Copy** to copy it.

## Pick Homeframe in Imager

1. **Device**: pick your Pi.
2. **Operating System**: pick **Homeframe**.
3. **Storage**: pick the card. Check that it is the card and not another drive: everything on it is erased.
4. When Imager offers to customize the OS, say yes and set:
   - **Hostname**: a name for the screen, like `hall-screen`. Small letters, numbers and dashes.
   - **Username and password**: choose both and keep them somewhere safe. Homeframe does not need them.
   - **Capital city, time zone and keyboard layout**: where you live. The screen's clock uses the time zone, and the Wi-Fi uses the country.
   - **Wi-Fi**: your network's name and password (and your country, if Imager asks for it here). Not needed with a network cable. A Pi 3 or Zero 2 W only sees 2.4 GHz networks.
   - **SSH**: not needed. Turn it on if you want to reach the Pi from a computer later ([how](raspberry-pi-ssh.md)).
5. Write the card. It takes a few minutes. Then eject it.

## Start the Pi

1. Put the card in the Pi, connect the screen, and switch it on.
2. The screen stays dark for a few seconds, then shows the Homeframe name while the Pi starts. The first start takes a few minutes (longer on a Pi 3): the Pi makes the card's space its own and applies what you set in Imager.
3. The Pi joins your network and looks for your Homeframe server: **Looking for Homeframe on your network**. While it is still joining your Wi-Fi the screen may show **Connect to Wi-Fi** for a moment. Wait: it moves on by itself.
4. The screen shows **Set up this screen**, the name of the Homeframe server it found, a code like `K7P-4QX`, and under it a **Setup key** like `ABCD-EFGH`.

If the Pi has no network when it starts (no cable, and no Wi-Fi set in Imager, or a wrong password), the screen shows its own Wi-Fi setup, **Connect to Wi-Fi**: touch your network, type its password on the keys the screen shows, and touch **Connect**. Each network shows its signal strength, and a lock when it needs a password; with many networks in range, **More** shows the next ones. If your network hides its name, touch **My network is not listed** and type the name first. A touchscreen is enough. With a screen that is not a touchscreen, plug in a USB keyboard: Tab and Enter pick the network, and the password is typed on it.

If you have more than one Homeframe server, the screen asks which one to use. If it found a Homeframe that is not yours, choose **Not this Homeframe** on the screen.

## Adopt it

1. In Homeframe, open **Screens**, then **Add a screen**. The Pi is listed under **Waiting to be set up**.
2. Choose **Adopt** and type the code shown on the screen.
3. Type the **Setup key** shown under the code. The dash and capital letters do not matter.
4. Give it a name and a room, and choose its board. The screen opens its board a moment later.

If the Pi is not listed, its screen is still looking for Homeframe: press **Type the address instead** on it and type the address **Add a screen** shows ([why](network-discovery.md#if-the-screen-cant-find-your-homeframe)).

The code is what keeps this safe: only somebody who can see the screen can adopt it, so a Pi on your network cannot be taken by anybody else. The setup key proves the screen is talking to your Homeframe, not another one on the network: the screen only trusts the server that knew its setup key, and from then on it trusts that server alone. If Homeframe says the setup key does not match, check it on the screen and type it again.

## Advanced: the image file

You can also write the image file itself. In **Add a screen**, then **Raspberry Pi**, open **Advanced: the image file** and choose **Download the image file**. The file is called `homeframe-pi-arm64.img.xz`; you do not need to unpack it.

To check the download, compare it with **Its checksum (SHA-256)**, next to the link. On Windows run `certutil -hashfile homeframe-pi-arm64.img.xz SHA256`; on a Mac or Linux run `shasum -a 256 homeframe-pi-arm64.img.xz`. The answer must match the checksum file.

In Imager, for **Operating System**, scroll to the bottom, choose **Use custom**, and pick the file. Imager then offers **no** Wi-Fi, user or other settings. The Pi needs a network cable, or you pick your Wi-Fi on the screen's own setup when it starts (a touchscreen, or a USB keyboard). Nobody can log in to a Pi set up this way: there is no user.

## Updates

You never need to write the card again for updates. Homeframe keeps the Pi up to date by itself. See [Screen updates](screen-updates.md).

## If it does not appear

- **The screen stays on Connect to Wi-Fi**: the Pi could not join the Wi-Fi set in Imager (a mistyped name or password, or a 5 GHz-only network on a Pi 3). Touch your network on the screen and type the password there. You do not need to write the card again.
- **Connect to Wi-Fi lists no networks**: a card written without Imager's settings starts with Wi-Fi switched off, and the screen switches it on. Give it a minute. Still nothing: use a network cable, or write the card again from Homeframe's list with your Wi-Fi set. Such a card has no Wi-Fi country either: when you pick your network, the screen takes the country from what the networks around it announce, so nobody has to type one. Where no network in range announces a country, or yours is missing from the list, touch **Choose your Wi-Fi country** under the list and pick your country: a letter, then its name. The screen then looks again on the channels your country allows.
- **The screen stays dark**: check the Pi's power supply and the screen's cable, and that the card is pushed in all the way. After 15 minutes with nothing, write the card again.
- **Imager offered no settings**: you picked the image file with **Use custom**, or Imager is older than 2.0. Open Homeframe's list instead (see above), or use a network cable or the screen's own Wi-Fi setup.
- **The screen keeps looking for Homeframe**: press **Type the address instead** on the screen and type Homeframe's address. In Homeframe, **Screens** → **Add a screen** shows it (numbers with dots between them, then `:8080`). This happens when the Pi is on another part of your network than the server (wired and Wi-Fi on separate networks, a guest Wi-Fi network), or when the router keeps Wi-Fi devices apart ("client isolation" or "AP isolation"; turn that off for your home network). See [If the screen can't find your Homeframe](network-discovery.md#if-the-screen-cant-find-your-homeframe).
- **The screen shows the code but nothing is waiting in Homeframe**: the code changes every 10 minutes, and the list updates by itself. Wait a moment.

## Other way: the official Raspberry Pi OS

If you would rather start from Raspberry Pi's own system, Homeframe can install itself on it. In **Add a screen**, then **Raspberry Pi**, open **Other ways: the official Raspberry Pi OS**.

### Write the card

1. In Imager, for **Operating System**, pick **Raspberry Pi OS (other)**, then **Raspberry Pi OS Lite (64-bit)**. Lite has no desktop; the screen brings its own.
2. Customize it as above (hostname, username and password, Wi-Fi, time zone), and write the card.

### Add the first-boot lines

1. When Imager is done, take the card out and put it back in. A drive called **bootfs** appears.
2. In Homeframe, choose **New Pi: Raspberry Pi Imager** and copy the **First-boot lines for user-data**.
3. On bootfs, open the file **user-data** in a text editor (Notepad, TextEdit in plain-text mode, or any code editor).
4. Paste the lines at the end of the file and save it.
   - If the file already has a line that says `runcmd:`, paste only the two lines that start with a dash, under that line.
5. Eject the card, put it in the Pi and switch it on. The first start takes about 15 minutes: the Pi installs the screen software from your Homeframe server, restarts once and shows a code. Adopt it as above (type the setup key too if the screen shows one).

No **user-data** file on bootfs? The card was written by an older Imager, or with an older image that sets itself up another way. Choose **It already has Raspberry Pi OS** in Homeframe instead: start the Pi, then paste one line on it.

If the Pi cannot reach your Homeframe server: the first-boot lines name the server by the address you opened Homeframe with. If that address only works on your computer (like `localhost`), open Homeframe by its network name or address and copy the lines again.
