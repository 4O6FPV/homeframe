# Looking inside a screen: design and security review

Issue #235. A screen installed from a Homeframe image has no login: `root` and the `homeframe` user have locked passwords, and no SSH server runs. That is right for an appliance, and it left an owner with no way to see whether a USB device was detected. This adds two ways in, both started by an admin from the screen's Device page. What people read is [help/look-inside-a-screen.md](help/look-inside-a-screen.md); this page is for whoever changes the code.

Status: built and covered by tests with fakes. **Not yet run on real hardware**; the checks to do are at the end.

## The pieces

| Piece | Where | Runs as |
|---|---|---|
| Admin routes, state, the grant | `backend/homeframe/panels/support.py`, `api/screen_support.py` | the server |
| The password hash (SHA-512 crypt) | `backend/homeframe/auth/sha512crypt.py` | the server |
| The report, carrying the grant, reporting state | `agent/hadash_agent/support.py` | the agent's user (unprivileged) |
| `support-logs`, `ssh`, `ssh-expire` | `agent/systemd/hadash-helper` | root |
| Units | `hadash-support-logs.path/.service`, `hadash-ssh.path/.service`, `hadash-ssh-expire.timer/.service` | systemd |
| The admin section | `frontend/admin/components/screen/ScreenSupport.tsx` (loaded on demand) | the browser |

Screen software 0.7.1.

## The device report

1. An admin presses **Get the device report**. The server records it (audit trail, the screen's history) and sends the `device_report` directive.
2. The agent gathers it on its own thread, one at a time, without root: DMI, `/proc`, `/sys/bus/usb`, `/proc/asound`, `pactl`, V4L2, `/proc/bus/input/devices`, DRM, `/sys/class/net`, `/proc/modules`. Every command has a 5 second limit.
3. The kernel's messages and the journals are root's to read. The agent asks the root helper (`/run/hadash/logs-request`, an id and nothing else); `hadash-helper support-logs` returns exactly the last 200 lines of `dmesg` and the last 80 journal lines of `hadash-agent.service` and `hadash-kiosk.service`, in root's own directory, and removes the file when the agent has read it. Nothing in the request chooses what is read. Its unit is sandboxed (`ProtectSystem=strict`, writes only its own directory).
4. The agent redacts everything with the doctor's redactor (`doctor.redact`: device token, discovery and pairing secrets, the server's address, Wi-Fi names and passphrases, the host name, account names, IP and MAC addresses) and bounds it: 12 KB a part, 140 KB of messages, under 256 KB in all. The report never reads a Wi-Fi name or passphrase to begin with, and USB serial numbers are not read.
5. The server takes it only for the request that is waiting, redacts it again with the house's own words (`system/redact.py`: people, rooms, screens), bounds it again, and keeps the latest per screen in memory only.

## Remote access (SSH)

1. An admin gives a public key, or asks for a one-time password, and a time: 1 hour by default, 24 at most; "until I turn it off" only with a key.
2. The server builds a **grant** (`v`, `action`, a nonce, `issued_ms`, `seconds`, and either `key` or `hash`) and signs `homeframe-ssh-grant-v1\0` + the grant with its ed25519 update key. With a password: 20 random letters and digits, returned once in the answer to the request (`Cache-Control: no-store`), and only its SHA-512 crypt hash goes in the grant.
3. The grant travels as the `support_ssh` directive. The agent writes it to `/run/hadash/ssh-request` without using it.
4. `hadash-helper ssh` (root) checks the signature against the key root pinned in `/etc/hadash-agent/update-key.pem`, the grant's shape, that it is within 15 minutes of the screen's clock, and that it is newer than the last grant used. Then: installs `openssh-server` and `sudo` if missing; makes the user `homeframe-support` (or refuses if an account of that name was already there); writes the key to `/etc/ssh/homeframe-support/authorized_keys` (root's) or sets the hash with `chpasswd -e` on stdin; writes `/etc/sudoers.d/homeframe-support` and `/etc/ssh/sshd_config.d/10-homeframe-support.conf`; asks `sshd -T` whether it reads those rules as written, and stops if it does not; starts the server.
5. The deadline is in root's state file (`/var/lib/hadash-update/ssh-state.json`). `hadash-ssh-expire.timer` (enabled only while a deadline runs) checks every minute and 45 seconds after a start.
6. Off (asked, or the deadline): the drop-in, the key, the sudo rule go; the account is locked and expired; its sessions are ended; an SSH server Homeframe switched on is switched off.

sshd's rules, when the SSH server is Homeframe's own: `PermitRootLogin no`, `PasswordAuthentication no`, `AllowUsers homeframe-support`, and inside `Match User homeframe-support` either `AuthenticationMethods publickey` or, only when a password was chosen, `PasswordAuthentication yes`. On a machine that already ran an SSH server (a Raspberry Pi set up by hand), only the `Match User` block is added and nothing global: the owner's own sign-in is not touched, and at the end only our user and drop-in are removed.

## Security review

**Who can turn it on.** Admins only. Every route depends on `require_admin` (a signed-in account whose role is `admin`, plus the CSRF token on every change); a signed-in non-admin gets 403 and an anonymous caller 401, and both are tested. Each request is in the audit trail with who asked, the method, the time limit and the key's fingerprint; an end the screen made itself is recorded too.

**What the server stores.** The screen's reported state and who asked. Not the password, not its hash, not the public key (its fingerprint is in the audit trail). The password exists in the answer to one request and in the admin's browser until that page section closes.

**The directive path is not what protects this.** The agent's socket to the server is authenticated one way: the screen proves itself with its device token. Many houses serve the admin over plain HTTP, and an agent can be told not to verify TLS, so something on the path could put a directive on that socket. For everything a directive could do before this change, that meant "blank a screen". For SSH it would mean root, so the directive is only the envelope: **root acts on the signature**, with the same pinned key and the same `openssl` check as an over-the-air update. Remote access is therefore exactly as strong as updates: whoever can sign with the server's update key can already install root code on the screen.

**What somebody with a screen's device token can do.** Connect as that screen: read its directives (and so see a grant: a public key, or the hash of a 115-bit password, neither useful) and post reports (a made-up device report is taken only while an admin's request is waiting; a made-up state is only a wrong word in the admin). They **cannot** ask for remote access (the routes are the admin's), cannot make a grant (no signing key), and the token opens nothing on the screen itself.

**What the agent's user can do** (the agent, or the kiosk browser if it were exploited: both can write `/run/hadash`). Turn remote access **off**; get a refusal written to the state file; ask for the device report's log lines (the kernel's and its own units' last lines, which is the one thing here it could not read before). It **cannot** turn SSH on: an unsigned, altered, stale or already used grant is refused before anything is changed, and a symlink or FIFO in place of the request is not followed. A screen from an image that is not yet adopted can be pinned to a key once by that user (the existing pairing design, `hadash-helper pin`); that is the same trust root updates have, and this adds nothing to it.

**Replay.** A grant is used once: root keeps the newest `issued_ms` it accepted and refuses anything not newer, and anything more than 15 minutes from its clock. A screen whose clock is wrong refuses (the admin says why) rather than accepts.

**Expiry.** Kept on the screen, enforced by root, independent of the server and the agent. It survives a restart. If the clock is found to be earlier than when a timed grant was given (no clock battery), access ends. An install that was cut short is undone after 45 minutes. A password never comes without a deadline.

**The password.** Made with `secrets`, 20 characters from 55 (about 115 bits), so its hash is safe to send across the house network and guessing over SSH is hopeless. It is shown in the admin: on an admin served over plain HTTP, something on the network could read that page. Use a key, or HTTPS, where the network is not trusted (SECURITY.md, "What is out of scope").

**Why the server sends a SHA-512 crypt hash** (and not the password for the screen to hash, and not a slower hash). Code scanning flags `auth/sha512crypt.py` as a weak password hash (`py/weak-sensitive-data-hashing`); this is what was weighed.

- *Send the password and let root run `chpasswd`* (the screen's own method, yescrypt on Debian 13). The grant is signed, not encrypted, and the socket it travels on may be plain HTTP (above). Whoever reads a grant today, something on the network path or a holder of the screen's device token, gets a hash that is no use; they would get the password to an account with `sudo`. Encrypting it to the screen needs a key that root on the screen holds, which is the same missing piece as known limit 1. Not done.
- *A slower hash from a maintained library* (bcrypt, yescrypt). Screens on 0.7.1 to 0.7.3 take only `$6$` with the default rounds (`_SSH_HASH` in the helper), so this file would have to stay for them, or a one-time password would stop working on them until they are updated. A slower hash buys time against guessing a password a person chose. This one is 115 random bits and stops working when remote access ends; no hash speed makes it guessable.
- *The same hash from a library, or from libxcrypt through `ctypes`.* The same algorithm with the scanner no longer looking at it, for a new dependency or a server that only runs where libxcrypt is. Not a fix.

So the hash stays: `$6$` is what `/etc/shadow` reads on every system a screen runs, the algorithm is checked against the reference vectors and `openssl passwd -6` in the tests, and SHA-512 is computed in one place (`_sha512`). The condition that makes this right is that the password is made by `make_password` and never chosen by a person; if that ever changes, this has to change with it.

**The support user.** `sudo` without a password, so it is root for as long as it is on; that is the point ("so the owner can really look around") and why the time limit and the indicator exist. Its key file is root's, outside its home, so it cannot leave itself a key for later; a determined holder of root could of course change the machine in other ways while signed in. Turning it off ends its sessions.

**What it reads without `sudo` (#256).** At every turn-on the account is added to the groups `adm`, `systemd-journal` and `video` (those that exist), so `journalctl` and `vcgencmd` answer, and its PATH has the `sbin` directories (`iw`, `ip`, `rfkill`): `SetEnv PATH=` in its `Match User` block for a command given on the `ssh` line, and `/etc/profile.d/homeframe-support.sh` (removed at turn-off) for a shell. That file does nothing for any other user. None of this is new power: the account has `sudo` for as long as it can sign in, and is locked and expired otherwise. The agent's log lines hold no pairing code and no token (addresses are logged without their query and fragment; `tools/pilab/pair_offline.py` checks it).

**No sound session of its own.** Debian starts PipeWire and WirePlumber for every user who signs in (socket activation), and a second sound server opens the same USB microphone and speaker the kiosk's uses. Root writes a drop-in per unit in `/etc/systemd/user/<unit>.d/10-homeframe-support.conf` (`pipewire.socket`, `pipewire.service`, `pipewire-pulse.socket`, `pipewire-pulse.service`, `wireplumber.service`, `pulseaudio.socket`, `pulseaudio.service`) saying `ConditionUser=!homeframe-support`: when the account is made, at every turn-on, and once after the update to 0.7.3 for an account from before. Other users' sessions are untouched, and nothing is written into anybody's home. A session already open keeps the units it started until it ends.

**Host keys.** None are in any image. They are made on the machine (`ssh-keygen -A`): at install by the PC setup stick, or the first time remote access is turned on.

### Known limits

1. A grant is not bound to one screen. Something on the network path that sees a grant could deliver it to another screen of the same server within 15 minutes. It would open that screen to the admin's own key or password, for the same time. Binding needs an identity for the screen that root holds itself; tracked as a follow-up.
2. Beside an SSH server that was already there, its global rules (root login, passwords for other users) stay the owner's. Homeframe's promise "root never, passwords only when chosen" holds for the SSH server it switches on itself.
3. The log lines for the report sit in a world-readable file in root's directory between the helper writing them and the agent reading them (under a second), or until the next report if the agent died in between.
4. The state the admin shows is what the screen reports. The deadline does not depend on it.
5. Debian-family systems only (`apt`, `ssh.service`, `/etc/ssh/sshd_config.d`). On a system whose `sshd_config` does not include that directory, turning on fails closed ("would not read Homeframe's rules").

## The images

- **Mini PC image:** `openssh-server` is installed and switched off (`image/pc/live/packages.txt`, checked in `build-in-container.sh`), with no host keys in the image. Chosen over installing on demand because the screens that most need this are the ones that are hard to reach: a screen with no route to a Debian mirror could never get it. The cost is about 2 MB and a switched-off service.
- **Raspberry Pi image:** Raspberry Pi OS already carries `openssh-server`; the image's checks already require it off and without host keys.
- **Screens already installed** have no SSH server unless their owner added one: it is installed on demand, and the admin says so while it does.

## How it reaches a screen that is already installed

Over the air, with screen software 0.7.1. The helper and the agent arrive with the update. The six new units arrive either at the screen's next start (`_add_missing_units`, as before), or without a restart: when the agent needs one that is missing it nudges the update helper with a request that carries no request id, and the new helper adds its missing units before it ignores the request. No reinstall, and normally no restart.

## Not yet verified on real hardware

Do these in order on a mini PC from the image and on a Pi that was installed by hand with SSH already on.

1. Update to 0.7.1. Without restarting, press **Get the device report**: the eight parts arrive; **Recent system messages** has kernel lines (the units arrived through the nudge: `systemctl status hadash-support-logs.path`).
2. Plug in a USB microphone and a camera; get the report again; both are under **USB devices** with a driver, and under **Sound** and **Cameras**.
3. Read the report for anything that should not be there (addresses, Wi-Fi name, host name).
4. Turn remote access on with a key for 1 hour. On a screen with no SSH server: the admin says it is installing; then **On**. `ssh homeframe-support@<address>` works; `sudo -i` works; `ssh root@…` and a password sign-in are refused.
5. `sshd -T | grep -i -E 'permitrootlogin|passwordauthentication|allowusers'` on the screen matches the rules above.
6. Restart the screen: remote access is still on with the same deadline. Set the deadline a few minutes ahead (turn off, turn on again is fine) and wait: the session ends, `systemctl is-enabled ssh` says disabled, the admin says **Off**, Activity has both lines.
7. Turn on with a one-time password; sign in with it; **Turn off**; the open session ends at once and the password no longer works.
8. On the hand-installed Pi: turn on and off; the owner's own SSH sign-in works before, during and after, and `ssh.service` stays enabled.
9. Unplug the network from a screen with no SSH server and turn on: the admin says there is no internet connection.
10. Build the PC image: the build's own checks pass (`ssh.service` not enabled, no host keys); on a PC installed from it, step 4 needs no download.
