"""ADB to the TVs: discover / deploy / make-default / rollback (ported from the Homeframe hub).

The address always comes from the TV's latest heartbeat (db.tvs.last_ip /
adb_port), never from a hard-coded list, so a DHCP change doesn't break it.
Until a TV has run Homeframe once (no heartbeat yet), an address is given by
hand for discovery. The adb key is the hub's, at <tv data>/android/adbkey,
presented through ADB_VENDOR_KEYS (see _env), so no TV has to answer its
"Allow USB debugging" prompt again.

Safety (doc): discovery is read-only and saves a backup before any change;
never `pm uninstall` a system package; disabling the stock launcher
(Method B) needs an explicit flag.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shlex
import time
from typing import Any

from homeframe.tv import store

#: The TV app's id. A TV still on an older id is moved to this one by an
#: update (migrate.py).
PACKAGE = "app.homeframe.tv"


def home_activity(package: str = PACKAGE) -> str:
    return f"{package}/.HomeActivity"


def dream(package: str = PACKAGE) -> str:
    return f"{package}/.SlideshowDreamService"


def key_service(package: str = PACKAGE) -> str:
    return f"{package}/{package}.KeyService"


HOME_ACTIVITY = home_activity()
DREAM = dream()


DISCOVERY = [
    ("model", "getprop ro.product.model"),
    ("manufacturer", "getprop ro.product.manufacturer"),
    ("android", "getprop ro.build.version.release"),
    ("sdk", "getprop ro.build.version.sdk"),
    (
        "home_default",
        "cmd package resolve-activity --brief -a android.intent.action.MAIN"
        " -c android.intent.category.HOME",
    ),
    (
        "home_all",
        "cmd package query-activities --brief -a android.intent.action.MAIN"
        " -c android.intent.category.HOME",
    ),
    ("screensaver_components", "settings get secure screensaver_components"),
    ("screensaver_enabled", "settings get secure screensaver_enabled"),
    ("screensaver_activate_on_sleep", "settings get secure screensaver_activate_on_sleep"),
    ("screen_off_timeout", "settings get system screen_off_timeout"),
    ("sleep_timeout", "settings get secure sleep_timeout"),
    ("packages", "pm list packages"),
    ("packages_disabled", "pm list packages -d"),
    (
        "leanback_apps",
        "cmd package query-activities --brief -a android.intent.action.MAIN"
        " -c android.intent.category.LEANBACK_LAUNCHER",
    ),
]


class AdbError(Exception):
    pass


def backups_dir() -> str:
    return store.path("backups")


def _env() -> dict[str, str]:
    """Present the key every TV already trusts, and only that one.

    ADB_VENDOR_KEYS names the hub's key (copied to <tv data>/android/adbkey in
    the move). ANDROID_USER_HOME does *not* steer adb's key — found the hard
    way on 2026-10-28: adb ignored it, minted a fresh key under $HOME/.android,
    and two TVs raised "Allow USB debugging?" for a stranger. HOME is pointed
    into the data dir too, so whatever adb writes there persists and no
    default-location key is ever made in the container.
    """
    home = store.path("adbhome")
    os.makedirs(home, exist_ok=True)
    return {**os.environ, "HOME": home, "ADB_VENDOR_KEYS": store.path("android", "adbkey")}


async def _run(*args: str, timeout: float = 30) -> str:
    try:
        proc = await asyncio.create_subprocess_exec(
            "adb", *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=_env(),
        )
    except OSError as exc:
        raise AdbError(f"adb could not start: {exc}") from exc
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError as exc:
        proc.kill()
        raise AdbError(f"adb {' '.join(args[:3])} timed out") from exc
    return out.decode(errors="replace").strip()


async def connect(ip: str, port: int = 5555) -> str:
    target = f"{ip}:{port}"
    out = await _run("connect", target, timeout=15)
    if "connected" not in out:
        raise AdbError(f"can't connect to {target}: {out}")
    state = await _run("-s", target, "get-state", timeout=10)
    if "device" not in state:
        raise AdbError(
            f"{target} is {state or 'not authorized'}: press Allow on the TV, then retry"
        )
    return target


# Developer options → "Disable adb authorization timeout" (Android 11+) writes this
# global: 0 keeps a TV's "Always allow" for good, instead of Android forgetting
# the hub after 7 days without a connection (Settings'
# AdbAuthorizationTimeoutPreferenceController; unticked restores the 7-day default).
AUTH_TIMEOUT_SETTING = "adb_allowed_connection_time"
# Android 11 is where the timeout (and Wireless debugging's pairing) arrived;
# an older TV's "Always allow" never lapses.
AUTH_TIMEOUT_SDK = 30


async def check(ip: str, port: int = 5555) -> dict[str, Any]:
    """Where a TV stands for the setup guide, without raising for the TV's part.

    `unreachable` (nothing answers at the address), `unauthorized` (the TV is
    showing its Allow prompt), `offline` (adb sees it but it is not talking yet)
    or `ready`, with the model, Android version and whether the authorization
    lasts. Polled every couple of seconds, so a TV adb already holds is only
    asked its state: connecting again would raise a second Allow prompt.
    """
    target = f"{ip}:{port}"
    try:
        state = await _run("-s", target, "get-state", timeout=10)
        if "not found" in state or "no devices" in state:
            out = await _run("connect", target, timeout=15)
            # "failed to authenticate": it answered and is waiting on the Allow prompt.
            if "authenticate" in out:
                return {"state": "unauthorized", "target": target}
            if "connected" not in out or "cannot" in out or "failed" in out:
                return {"state": "unreachable", "target": target, "detail": out[-200:]}
            state = await _run("-s", target, "get-state", timeout=10)
    except AdbError as exc:
        if "could not start" in str(exc):
            raise
        return {"state": "unreachable", "target": target, "detail": str(exc)}
    if "unauthorized" in state:
        return {"state": "unauthorized", "target": target}
    # Exactly "device": "error: device offline" says device too.
    if state.strip() != "device":
        # "offline" while it is still starting adb up; "not found" if it dropped again.
        return {"state": "offline" if "offline" in state else "unreachable", "target": target}
    model = (await shell(target, "getprop ro.product.model")).strip()
    android = (await shell(target, "getprop ro.build.version.release")).strip()
    sdk = (await shell(target, "getprop ro.build.version.sdk")).strip()
    return {
        "state": "ready",
        "target": target,
        "model": model,
        "android": android,
        "keeps_authorization": await _keeps_authorization(target, sdk),
    }


async def _keeps_authorization(target: str, sdk: str) -> bool:
    if not sdk.isdigit() or int(sdk) < AUTH_TIMEOUT_SDK:
        return True
    return (await shell(target, f"settings get global {AUTH_TIMEOUT_SETTING}")).strip() == "0"


async def keep_authorized(target: str) -> bool:
    """Tick "Disable adb authorization timeout" from here; True when the TV took it."""
    sdk = (await shell(target, "getprop ro.build.version.sdk")).strip()
    if sdk.isdigit() and int(sdk) >= AUTH_TIMEOUT_SDK:
        await shell(target, f"settings put global {AUTH_TIMEOUT_SETTING} 0")
    return await _keeps_authorization(target, sdk)


#: Where Android's Wireless debugging listens: a port it picks at random at
#: every restart. adbd binds port 0, so the kernel picks it from its
#: ephemeral range (Linux: 32768-60999); seen 30000-47000 on tablets so far,
#: and a scan that stopped at 50000 missed the top 38 % of the range.
WIRELESS_PORTS = range(30000, 61000)


async def _open(ip: str, port: int, gate: asyncio.Semaphore) -> int | None:
    async with gate:
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), 0.5)
        except (OSError, TimeoutError):
            return None
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
        return port


async def find_wireless_port(ip: str, ports: range = WIRELESS_PORTS) -> str | None:
    """The port a paired device's Wireless debugging moved to, as a connected
    target, or `None`. Every open port in the range is tried with `adb
    connect`; only the debugging port of a device that trusts this server's
    key answers as a device."""
    gate = asyncio.Semaphore(512)
    found = await asyncio.gather(*(_open(ip, p, gate) for p in ports))
    for port in (p for p in found if p is not None):
        try:
            return await connect(ip, port)
        except AdbError:
            with contextlib.suppress(AdbError):
                await _run("disconnect", f"{ip}:{port}", timeout=5)
    return None


#: Classic network ADB. Wireless debugging (Android 11+) turns itself off when
#: the tablet's Wi-Fi drops and comes back on a new random port; adbd switched
#: to TCP mode (`adb tcpip`) keeps listening here through any reconnect, until
#: the tablet restarts. Only keys the tablet already trusts are let in.
TCPIP_PORT = 5555


async def tcpip(target: str, ip: str, port: int = TCPIP_PORT, wait: float = 8.0) -> str:
    """Switch the device's adbd to classic network ADB on `port` (it restarts:
    the connection on `target` drops) and connect there; the new target.
    Raises `AdbError` when the port does not answer as a device in `wait` s."""
    out = await _run("-s", target, "tcpip", str(port), timeout=15)
    if "restarting" not in out.lower() and str(port) not in out:
        raise AdbError(f"tcpip on {target}: {out[-200:] or 'no answer'}")
    with contextlib.suppress(AdbError):
        await _run("disconnect", target, timeout=5)
    deadline = time.monotonic() + wait
    last: AdbError | None = None
    while time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        try:
            return await connect(ip, port)
        except AdbError as exc:
            last = exc
    raise last or AdbError(f"{ip}:{port} did not answer after tcpip")


async def pair(ip: str, pair_port: int, code: str) -> str:
    """Wireless debugging's "Pair device with pairing code" (Android 11+ / Google TV).

    Pairing uses its own short-lived port; the TV is then connected on the port
    shown under "IP address & Port" on the Wireless debugging screen.
    """
    code = code.strip()
    if not (code.isdigit() and len(code) == 6):
        raise AdbError("the pairing code is the 6 digits on the TV")
    target = f"{ip}:{pair_port}"
    out = await _run("pair", target, code, timeout=20)
    if "Successfully paired" not in out:
        raise AdbError(f"pairing with {target} failed: {out[-200:] or 'no answer'}")
    return out


async def shell(target: str, cmd: str, timeout: float = 30) -> str:
    return await _run("-s", target, "shell", cmd, timeout=timeout)


async def screencap(target: str) -> bytes:
    """The TV's screen as PNG bytes (the hub's remote shows it live)."""
    proc = await asyncio.create_subprocess_exec(
        "adb",
        "-s",
        target,
        "exec-out",
        "screencap",
        "-p",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=_env(),
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 15)
    except TimeoutError as exc:
        proc.kill()
        raise AdbError("screenshot timed out") from exc
    if not out.startswith(b"\x89PNG"):
        raise AdbError("no screenshot (TV asleep or busy)")
    return out


async def text(target: str, value: str) -> str:
    """Type into whatever field has focus. `input text` needs spaces as %s and shell quoting."""
    safe = "".join(c for c in value if c.isprintable())[:200].replace("%", "%%").replace(" ", "%s")
    return await shell(target, "input text " + "'" + safe.replace("'", "'\\''") + "'")


async def discover(room: str, ip: str, port: int = 5555) -> dict[str, Any]:
    """Read-only inventory + backup file (doc step 1)."""
    target = await connect(ip, port)
    info: dict[str, Any] = {
        "room": room,
        "target": target,
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    for key, cmd in DISCOVERY:
        info[key] = await shell(target, cmd)
    os.makedirs(backups_dir(), exist_ok=True)
    path = os.path.join(backups_dir(), f"{room}-{time.strftime('%Y%m%d-%H%M%S')}.txt")
    with open(path, "w") as fh:
        for k, v in info.items():
            fh.write(f"## {k}\n{v}\n\n")
    info["backup_file"] = path
    home = (info["home_default"].splitlines() or [""])[-1].strip()
    info["summary"] = {
        "model": info["model"],
        "android": info["android"],
        "sdk": info["sdk"],
        "home_default": home,
        "stock_launcher": home.split("/")[0] if "/" in home else "",
        "screensaver": info["screensaver_components"],
        "screen_off_timeout": info["screen_off_timeout"],
        "favorites_found": [
            p
            for p in (
                "com.google.android.youtube.tv",
                "com.plexapp.android",
                "com.apple.atve.androidtv.appletv",
                "com.silicondust.view",
                "com.netflix.ninja",
                "com.disney.disneyplus",
                "com.hulu.livingroomplus",
                "com.spotify.tv.android",
                "com.wbd.stream",
                "com.hbo.hbonow",
            )
            if f"package:{p}" in info["packages"]
        ],
    }
    return info


def first_backup(room: str) -> dict[str, str]:
    """Values recorded by the most recent discovery of `room` (what rollback restores)."""
    files = (
        sorted(f for f in os.listdir(backups_dir()) if f.startswith(room + "-"))
        if os.path.isdir(backups_dir())
        else []
    )
    if not files:
        raise AdbError(f"no backup for {room}: run discovery first")
    text = open(os.path.join(backups_dir(), files[0])).read()  # the FIRST backup is the stock state
    out = {}
    for m in re.finditer(r"## (\w+)\n(.*?)\n\n", text + "\n\n", re.S):
        out[m.group(1)] = m.group(2).strip()
    return out


async def install_apk(target: str, apk: str) -> str:
    """`adb install -r`, and nothing after it: the plain install any app's
    deploy starts from (the TV's below, the tablet's in panels/android.py)."""
    out = await _run("-s", target, "install", "-r", apk, timeout=300)
    if "Success" not in out:
        raise AdbError(out[-400:])
    return out


def in_front(focused: str, package: str, reported_app: str | None = None) -> bool:
    """Whether Homeframe (or nothing) is what the TV shows, from `dumpsys window`'s
    mFocusedApp line: the cue to put Home back after anything that stops the app.

    Nothing focused (asleep, or between apps) counts as Home: Homeframe is the
    launcher. Under the screensaver the app's own last report says what is
    underneath (`reported_app`, the app in front; empty or ours means Home)."""
    # The screensaver first: Android runs it as a DreamActivity in the dream's own
    # package (ours), whatever app is underneath.
    if "DreamActivity" in focused:
        return reported_app in (None, "", package)
    return package in focused or "ActivityRecord" not in focused


async def install(target: str, apk: str, package: str = PACKAGE, reopen: bool = False) -> str:
    """The TV app: install, compile ahead of time, then the TV's own grants and services.

    Each of the first two steps stops the app. With `reopen` (Homeframe was in
    front) Home is started again straight after each, so the app underneath
    (YouTube, Plex) is not left on the screen for the ~20 s the rest takes
    (2026-11-27)."""
    # Both stop the app: its key service is let go first (quiet_key_service), and
    # grant() turns it back on at the end (or here, if the install fails).
    quieted = await quiet_key_service(target, package)
    try:
        out = await install_apk(target, apk)
    except AdbError:
        if quieted != "off":  # it was on: the app it had keeps its keys
            with contextlib.suppress(AdbError):
                await accessibility(target, add=key_service(package))
        raise
    if reopen:
        await _reopen(target, package)
    await compile_ahead(target, package, reopen=reopen)
    await grant(target, package)
    return out


#: How long a disabled key service is given to unbind before the app is stopped anyway.
QUIET_TIMEOUT = 10.0
QUIET_POLL = 0.5


async def quiet_key_service(target: str, package: str = PACKAGE) -> str:
    """Turn the app's key service off and wait until Android has unbound it, before
    anything kills the app (an install, a force-stop, an uninstall). Other enabled
    accessibility services are kept. 'off' (it wasn't enabled: nothing done),
    'unbound', or 'still_bound' (not let go within QUIET_TIMEOUT; carry on anyway).

    On Android 11 (the Shields) stopping the app while the service is bound can take
    the whole system down: the living room Shield's system_server died with "Service
    not registered: AccessibilityServiceConnection" (onNullBinding) at the deploy's
    force-stop, 2026-11-27, and the TV restarted under the deploy. Turned back on
    after with `accessibility(add=...)` / health.ensure_key_service."""
    from homeframe.tv.health import key_service_state

    service = key_service(package)
    cur = (await shell(target, "settings get secure enabled_accessibility_services")).strip()
    enabled = [x for x in cur.split(":") if x and x != "null"]
    if service not in enabled:
        return "off"
    rest = [x for x in enabled if x != service]
    await shell(
        target,
        "settings put secure enabled_accessibility_services "
        + shlex.quote(":".join(rest) or "null"),
    )
    deadline = time.monotonic() + QUIET_TIMEOUT
    while True:
        dump = await shell(target, "dumpsys accessibility", timeout=20)
        if key_service_state(dump, service) != "bound":
            return "unbound"
        if time.monotonic() >= deadline:
            return "still_bound"
        await asyncio.sleep(QUIET_POLL)


async def _reopen(target: str, package: str) -> None:
    try:
        await open_side_by_side(target, package)
    except AdbError:
        pass


async def compile_ahead(target: str, package: str = PACKAGE, reopen: bool = False) -> bool:
    """Compile the app's UI code ahead of time, from the baseline profile it ships.

    `adb install` leaves an app interpreted ("status=verify") until the TV's idle
    maintenance gets to it: on the office Streamer, Back to Home spent ~460 ms just
    measuring and each highlight move ~16 ms recomposing (2026-11-26). The app's
    profile installer writes the profile, ART compiles it (~12 s), and the app is
    stopped so its next start (provisioning, just after) runs the compiled code.
    Its key service is let go before the stop (quiet_key_service), and grant()
    turns it back on. Best effort: a TV that refuses keeps working, only slower
    until maintenance."""
    try:
        await quiet_key_service(target, package)
        await shell(target, f"am broadcast -a androidx.profileinstaller.action.INSTALL_PROFILE "
                            f"{package}/androidx.profileinstaller.ProfileInstallReceiver")
        out = await shell(target, f"cmd package compile -f -m speed-profile {package}", timeout=180)
        # stop it (and with `reopen`, start Home again in the same command: `am start -S`)
        if reopen:
            await shell(target, f"am start -S -n {home_activity(package)}")
        else:
            await shell(target, f"am force-stop {package}")
    except AdbError:
        return False
    return "Success" in out


async def grant(target: str, package: str = PACKAGE) -> None:
    """Everything the TV app is given over ADB beyond what installing grants."""
    await shell(target, f"appops set {package} SYSTEM_ALERT_WINDOW allow")
    # Lets the TV's own Settings screen change when the screensaver starts.
    await shell(target, f"appops set {package} WRITE_SETTINGS allow")
    # lets the app tell whether Plex is already running (warm links play directly)
    await shell(target, f"appops set {package} GET_USAGE_STATS allow")
    # media-session access, to confirm Plex links started playing (and retry if not)
    await shell(target, f"cmd notification allow_listener {package}/{package}.MediaWatch")
    # lets Homeframe turn wireless debugging back on after a reboot (Streamers switch it off,
    # which closed ADB for the hub and HA until someone re-enabled it at the TV)
    await shell(target, f"pm grant {package} android.permission.WRITE_SECURE_SETTINGS")
    # remote volume -> room music speaker while music plays (KeyService); keep other services
    await accessibility(target, add=key_service(package))


async def accessibility(target: str, add: str = "", remove: str = "") -> str:
    """Turn one accessibility service on (`add`) and/or one off (`remove`), keeping
    the TV's others; the list as it was before."""
    cur = (await shell(target, "settings get secure enabled_accessibility_services")).strip()
    others = [x for x in cur.split(":") if x and x != "null" and x not in (add, remove)]
    # always re-set it: after an update Android keeps the setting but doesn't rebind the service
    await shell(target, "settings put secure enabled_accessibility_services null")
    await shell(
        target,
        "settings put secure enabled_accessibility_services "
        + shlex.quote(":".join(others + ([add] if add else [])) or "null"),
    )
    await shell(target, "settings put secure accessibility_enabled 1")
    return cur


async def installed(target: str, packages: tuple[str, ...]) -> set[str]:
    """Which of `packages` the TV has installed."""
    out = await shell(target, "pm list packages")
    have = {line.strip().removeprefix("package:") for line in out.splitlines()}
    return {p for p in packages if p in have}


async def uninstall(target: str, package: str) -> str:
    """Remove one of the TV app's installs (never a system package)."""
    out = await _run("-s", target, "uninstall", package, timeout=60)
    if "Success" not in out:
        raise AdbError(out[-400:] or f"{package} was not removed")
    return out


async def provision(
    target: str,
    room: str,
    hub_url: str,
    tv_token: str,
    ha_url: str,
    ha_token: str,
    package: str = PACKAGE,
) -> str:
    """Hand the app its room and credentials. Tokens are passed as arguments, never logged."""
    # Google TV Streamers drop network ADB at every boot unless Homeframe re-enables wireless
    # debugging; never on a Shield (that replaced its classic 5555 port, 2026-10-27).
    model = (await shell(target, "getprop ro.product.model")).strip()
    keep = "1" if any(m in model for m in ("Google TV Streamer", "Chromecast")) else "0"
    args = " ".join(
        f"--es {k} {shlex.quote(v)}"
        for k, v in (
            ("room", room),
            ("hub_url", hub_url),
            ("tv_token", tv_token),
            ("ha_url", ha_url),
            ("ha_token", ha_token),
            ("keep_adb_wifi", keep),
        )
    )
    return await shell(target, f"am start -n {package}/.ProvisionActivity {args}")


async def open_side_by_side(target: str, package: str = PACKAGE) -> str:
    return await shell(target, f"am start -n {home_activity(package)}")


SETUP_WIZARD = "com.google.android.tungsten.setupwraith"


async def wifi_owners(target: str) -> list[tuple[str, str]]:
    """(SSID, package that saved it) for each saved Wi-Fi network, from dumpsys wifi."""
    out = await shell(target, "dumpsys wifi", timeout=60)
    sect = out.split("Configured networks Begin", 1)[-1].split("Configured networks End", 1)[0]
    res, ssid = [], ""
    for line in sect.splitlines():
        m = re.search(r'SSID: "([^"]*)"', line) or re.search(r'^\s*ID: \d+ SSID: "([^"]*)"', line)
        if m:
            ssid = m.group(1)
        c = re.search(r"\bcname=([\w.]+)", line)
        if c and ssid:
            res.append((ssid, c.group(1)))
    return res


async def use_on_screen_keyboard(target: str) -> str:
    """Make Gboard (or the Leanback keyboard) the TV's default input method again, in place
    of a phone bridge that draws none (keyboards.py). Returns the one set."""
    from homeframe.tv import keyboards

    installed = (await shell(target, "ime list -a -s")).splitlines()
    chosen = keyboards.pick(installed)
    if chosen is None:
        raise AdbError("This TV has no on-screen keyboard installed (Gboard or Leanback).")
    await shell(target, f"ime enable {shlex.quote(chosen)}")
    await shell(target, f"ime set {shlex.quote(chosen)}")
    now = (await shell(target, "settings get secure default_input_method")).strip()
    if now != chosen:
        raise AdbError(f"The TV kept {now or 'no keyboard'} as its keyboard.")
    return chosen


async def set_home_activity(target: str, component: str = HOME_ACTIVITY) -> str:
    """Make `component` the default HOME (the TV's, or another app's)."""
    return await shell(target, f"cmd package set-home-activity {shlex.quote(component)}")


async def make_default(
    target: str, disable_stock: bool = False, stock: str = "", package: str = PACKAGE
) -> list[str]:
    """Method A (set-home-activity); Method B (disable-user the stock launcher) only when asked."""
    if disable_stock and stock:
        # Disabling an app makes Android delete every Wi-Fi network that app saved. Google TV's
        # setup wizard usually saved the home Wi-Fi at first setup: disabling it dropped the
        # office TV off Wi-Fi and wireless debugging (2026-10-27). Refuse until it's re-saved.
        owners = await wifi_owners(target)
        risky = sorted({ssid for ssid, owner in owners if owner in (stock, SETUP_WIZARD)})
        if risky:
            raise AdbError(
                f"The TV's Wi-Fi ({', '.join(risky)}) was saved by Google's setup/launcher "
                "and would be deleted. On the TV: Settings > Network & Internet > the network "
                "> Forget, then join it "
                "again (or use Ethernet), and retry."
            )
    done = [await set_home_activity(target, home_activity(package))]
    if disable_stock and stock:
        done.append(await shell(target, f"pm disable-user --user 0 {shlex.quote(stock)}"))
        # Google TV: with its launcher off, the setup wizard's RecoveryActivity answers HOME
        # (higher priority than any app, and its component can't be disabled from adb), so
        # the wizard goes too. It only runs at first setup/recovery.
        if SETUP_WIZARD in await shell(target, f"pm list packages {SETUP_WIZARD}"):
            done.append(await shell(target, f"pm disable-user --user 0 {SETUP_WIZARD}"))
        done.append(await set_home_activity(target, home_activity(package)))
    done.append(await shell(target, f"settings put secure screensaver_components {dream(package)}"))
    done.append(await shell(target, "settings put secure screensaver_enabled 1"))
    return done


async def rollback(
    target: str, room: str, uninstall: bool = False, package: str = PACKAGE
) -> list[str]:
    """Restore exactly what the first discovery recorded (doc step 4)."""
    b = first_backup(room)
    home = (b.get("home_default", "").splitlines() or [""])[-1].strip()
    if "/" not in home:
        raise AdbError(f"backup for {room} has no stock HOME activity")
    done = [
        await shell(target, f"pm enable {home.split('/')[0]}"),
        await shell(target, f"pm enable {SETUP_WIZARD} 2>/dev/null || true"),
        await shell(target, f"cmd package set-home-activity {shlex.quote(home)}"),
    ]
    if b.get("screensaver_components") not in (None, "", "null"):
        done.append(
            await shell(
                target,
                "settings put secure screensaver_components "
                + shlex.quote(b["screensaver_components"]),
            )
        )
    if b.get("screen_off_timeout", "").isdigit():
        done.append(
            await shell(target, f"settings put system screen_off_timeout {b['screen_off_timeout']}")
        )
    if uninstall:
        await quiet_key_service(target, package)
        done.append(await _run("-s", target, "uninstall", package, timeout=60))
    await shell(target, "input keyevent KEYCODE_HOME")
    return done
