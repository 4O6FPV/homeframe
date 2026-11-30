# SSH and the Pi's address

Two ways to set up a Pi need to reach it from another computer: **It already has Raspberry Pi OS** (you paste one line in a terminal on the Pi) and **Adopt over SSH** (Homeframe signs in to the Pi once). Both need SSH turned on and the Pi's name or address.

## Turn on SSH

- **When you write the card**: in Raspberry Pi Imager's OS customisation, turn on **SSH** with password authentication. Older versions of Imager have it on the **Services** tab (**Enable SSH**); newer ones under **Remote access**.
- **On a Pi that is already running**, with a keyboard and the screen: sign in, type `sudo raspi-config`, choose **Interface Options**, then **SSH**, then **Yes**.

## Find the Pi's address

Try these in order:

1. **Its name.** The hostname you chose in Imager, followed by `.local`, like `hall-screen.local`. Most computers and phones find a Pi this way.
2. **Your router's list of devices.** Its app or admin page lists what is connected; look for the hostname. The address is four numbers with dots between them.
3. **On the Pi itself**, with a keyboard and the screen: type `hostname -I`. The first address is the one to use.

Homeframe's **Add a screen** page also lists computers it finds on your network under **Found on your network**.

## Open a terminal on the Pi from a computer

- **Mac or Linux**: open **Terminal** and type `ssh`, a space, then the username, an `@` and the address (the hostname followed by `.local` works too).
- **Windows**: open **Terminal** or **PowerShell** and type the same.

The first time, it asks whether to trust the Pi: type `yes`. Then type the Pi's password; nothing shows while you type it.

## What Homeframe keeps

With **Adopt over SSH**, Homeframe uses the password once to leave its own key on the Pi, and signs in with that key from then on. The password is not stored anywhere. To stop Homeframe signing in, remove the line that ends in `hadash-server` from `~/.ssh/authorized_keys` on the Pi.
