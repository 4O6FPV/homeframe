# The Homeframe images

A Homeframe image is a ready-made copy of a screen's operating system with the screen software already on it. You write it to an SD card (Raspberry Pi) or a USB stick (mini PC), switch the device on, and it shows a code to adopt in Homeframe. Nothing has to be typed on the device.

This page says what is in an image, where it comes from, and how it is kept up to date. To set up a screen with one, see [Set up a Pi with Raspberry Pi Imager](raspberry-pi-imager.md).

## Where they come from

Each Homeframe release has its images attached, built from the same release as your server:

- **homeframe-pi-arm64.img.xz**: Raspberry Pi 5, 4, 3 and Zero 2 W.
- **homeframe-pc-amd64.iso**: mini PCs. A USB stick that starts the PC into Homeframe's own setup.
- **homeframe-pc-amd64-text.iso**: a text installer, for the few mini PCs the first one cannot start.

Next to each one are two small files:

- **.sha256**: a fingerprint of the file. If what you downloaded has a different fingerprint, it is damaged or not ours: download it again.
- **.sig**: our signature on that fingerprint, so you can check the file came from the project.

The image-signing key's fingerprint is `62655b598fe7d5081fd2b8a7658ce0e500a9bac885ae892ea2755c246ce55ba7`
(SHA-256 of the public key, `homeframe-images.pub.pem`, attached to each
release). Check it with
`openssl pkey -pubin -in homeframe-images.pub.pem -outform DER | sha256sum`:
a release whose key has another fingerprint is not ours.

The key to check the signatures with, **homeframe-images.pub.pem**, is attached to every release next to the images. Every release is signed with the same key, so keep the copy you first downloaded and compare a new one with it.

Homeframe's **Add a screen** links to the images that match your server's version.

## What is in the Raspberry Pi image

- **Raspberry Pi OS Lite (64-bit)**, the current release (Trixie), built with Raspberry Pi's own tools in the same way Raspberry Pi builds theirs.
- **The screen software**, waiting to be adopted. On first start it looks for your Homeframe server on your home network, and shows a code, a setup key and the name of the server it found. Without a network it first shows its own Wi-Fi setup, with keys on the screen to type the password: a touchscreen needs no keyboard.
- **A newer graphics driver** (Mesa 24.2 or later) from Raspberry Pi. Older versions left the last moments of each animation off the screen on a Pi 5.
- **A Homeframe start-up screen** instead of scrolling text, and a dark "Starting Homeframe" page until the first screen is ready. No login prompt shows on the screen. If you made a user in Imager and want to log in with a keyboard, press Ctrl+Alt+F2.
- **Settings that spare the SD card**, which is how most Pis on a wall eventually fail. The screen's log and its temporary files stay in memory, and when memory runs short it is compressed in memory instead of written to the card. The card is still written normally for updates.

What is not in it:

- **No password and no account.** You choose the user and password in Raspberry Pi Imager. A card written without Imager's settings has no way to log in at all, and does not offer to make an account for whoever plugs in a keyboard.
- **No Wi-Fi details.** Imager adds yours when it writes the card, or you pick your network on the screen's own Wi-Fi setup. After the first start, the screen removes the Wi-Fi password and the scrambled copy of your password that Imager left on the card's boot partition (it keeps them where only the system can read them), and stops reading setup files from the card or from a USB stick.
- **Nothing about your Homeframe server.** The screen trusts a server only after you adopt it with the code and the setup key it shows. The setup key proves the screen is talking to your Homeframe, not another one on the network. From then on the screen accepts updates signed by that server alone.
- **No remote login.** SSH is off unless you turn it on in Imager.
- **No personal details of any kind.** Everyone downloads the same image.

## What is in the mini PC image

- **A complete Debian 13 system** with the screen software and nothing else. The USB stick runs it to show Homeframe's setup screens, then copies it to the PC's disk. Nothing is downloaded during the install, so every PC set up from one release gets the same system.
- **The same screen software**, waiting to be adopted with a code and a setup key.
- **The graphics drivers and firmware a mini PC needs**, including Debian's non-free firmware for Wi-Fi and graphics cards.
- **No password, no Wi-Fi details, no remote login, nothing about your server.** Everyone downloads the same image. Wi-Fi you join during setup is saved on that PC alone.

The text installer, **homeframe-pc-amd64-text.iso**, is the official Debian 13 installer, set to install the same small system over the network. It asks one question: whether to erase the computer's disk.

See [Set up a mini PC](mini-pc.md).

## Writing it with Raspberry Pi Imager

You need Raspberry Pi Imager 2.0 or newer. Older versions write the card but drop your Wi-Fi and user settings.

Imager only offers its settings (Wi-Fi, name, user, SSH) for images it knows about. So open Homeframe's list rather than picking the image file:

- **Download the Homeframe Imager file** (`homeframe.rpi-imager-manifest`) in **Add a screen** and double-click it. Imager opens with **Homeframe** on its list of operating systems.
- Or open the **Open Homeframe in Raspberry Pi Imager** link in **Add a screen**.
- Or, in Imager, open **App Options**, then **Content Repository**, choose **Use custom URL**, and paste the address of the release's **os_list_homeframe.json**.

Last, as an advanced way: if you pick the downloaded image file with **Use custom**, Imager writes it but offers none of its settings. The Pi then has no Wi-Fi details, so it needs a network cable, or you pick your Wi-Fi on the screen's own setup when it starts.

## How the images stay up to date

You do not need a new image for a screen you already have. Once a screen is adopted it updates itself:

- **The screen software** updates from your Homeframe server when you update Homeframe ([Screen updates](screen-updates.md)).
- **Raspberry Pi OS** installs its security updates at the time you choose under **System updates**.

A new image matters only for new screens, or for a card you write again. Each Homeframe release brings a fresh image with the latest Raspberry Pi OS fixes, so a new screen starts close to current.

## How an image is made

For people who build Homeframe themselves.

- **Raspberry Pi**: `image/pi/build.sh` runs Raspberry Pi's image builder (pi-gen, a fixed version) in Docker. It makes Raspberry Pi OS Lite, adds Homeframe's own step, `image/pi/stage-homeframe`, and writes the `.img.xz`, its `.sha256`, and the Imager list. It installs the screen software the same way **Add a screen** does, in a mode meant for images. On a normal computer the build takes one to three hours.
- **Mini PC**: `image/pc/build-live.sh` builds the setup stick in Docker, from the day of Debian's archive named in `image/pc/live/snapshot`, so the same release builds the same system on any day. `image/pc/build.sh` builds the text installer from Debian's own installer image, checked against Debian's signed checksums. `image/pc/test-vm-live.sh` starts the stick in a virtual PC. Each takes about a quarter of an hour.
- **Signing**: a release is signed after the build (`image/sign.sh`) with the ed25519 private key in the repository secret `HOMEFRAME_IMAGE_SIGNING_KEY`, and a release without it fails rather than publish unsigned images. The key never goes in the repository; its public half is derived from it and attached to the release as `homeframe-images.pub.pem`. For a local build, `image/pi/build.sh` signs too when given the key. To check a signature:

  ```
  openssl pkeyutl -verify -pubin -inkey homeframe-images.pub.pem -rawin \
    -in homeframe-pi-arm64.img.xz.sha256 -sigfile homeframe-pi-arm64.img.xz.sig
  ```

- **Releases**: tagging a release (`v` and the screen software's version) builds the images on GitHub and attaches them to that release. The steps are in `.github/workflows/images.yml`.
- **Checks**: `python3 -m pytest image/tests` checks the build files and the Imager list. The build checks the finished image before writing it: no keys, no passwords, SSH off, the screen software waiting to pair.
