"""The setup's network half: is there a cable, which Wi-Fi networks are in
range, join one. NetworkManager does the work (nmcli); this only asks it.

The passphrase goes from the request straight into one root-only
NetworkManager keyfile (the same file the screen's own Wi-Fi setup writes,
agent/systemd/hadash-helper `wifi`): never on a command line, never in a log.
The stick's /etc is in memory; hf-install.sh copies that one file to the disk.
"""

from __future__ import annotations

import os
import re
import subprocess  # nosec B404 - fixed argv
import threading
import time
import uuid
from pathlib import Path

WIFI_ID = "homeframe-wifi"
NM_DIR = Path("/etc/NetworkManager/system-connections")
KEYFILE = NM_DIR / f"{WIFI_ID}.nmconnection"
NMCLI = "/usr/bin/nmcli"


def valid_ssid(ssid: object) -> bool:
    if not isinstance(ssid, str) or not ssid:
        return False
    return len(ssid.encode("utf-8")) <= 32 and all(ch.isprintable() for ch in ssid)


def valid_psk(psk: object) -> bool:
    """Empty (open), 8-63 printable ASCII, or 64 hex digits (a raw key)."""
    if not isinstance(psk, str):
        return False
    if psk == "":
        return True
    if len(psk) == 64:
        return re.fullmatch(r"[0-9A-Fa-f]{64}", psk) is not None
    return 8 <= len(psk) <= 63 and all(" " <= ch <= "~" for ch in psk)


def _keyfile_value(text: str) -> str:
    text = text.replace("\\", "\\\\")
    return "\\s" + text[1:] if text.startswith(" ") else text


def wifi_keyfile(ssid: str, psk: str, uid: str, hidden: bool = False) -> bytes:
    """NetworkManager's own keyfile; the same lines as hadash-helper's (a test
    keeps the two the same), plus `hidden=true` for a network that does not
    announce its name. The SSID is written as its bytes."""
    lines = [
        "[connection]", f"id={WIFI_ID}", f"uuid={uid}", "type=wifi", "autoconnect=true",
        "autoconnect-priority=10", "",
        "[wifi]", "mode=infrastructure",
        "ssid=" + "".join(f"{b};" for b in ssid.encode("utf-8")),
    ]
    if hidden:
        lines.append("hidden=true")
    lines.append("")
    if psk:
        lines += ["[wifi-security]", "key-mgmt=wpa-psk", f"psk={_keyfile_value(psk)}", ""]
    lines += ["[ipv4]", "method=auto", "", "[ipv6]", "method=auto", ""]
    return "\n".join(lines).encode()


def split_terse(line: str) -> list[str]:
    """One `nmcli -t` line: fields separated by ':', '\\:' and '\\\\' escaped."""
    out, cur, i = [], "", 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    out.append(cur)
    return out


def parse_networks(text: str) -> list[dict]:
    """`nmcli -t -f IN-USE,SSID,SIGNAL,SECURITY device wifi list` as a list,
    one entry per name (the strongest), strongest first. Hidden ones (no
    name) are left out: they are typed."""
    best: dict[str, dict] = {}
    for line in text.splitlines():
        f = split_terse(line)
        if len(f) < 4 or not f[1]:
            continue
        try:
            signal = max(0, min(100, int(f[2])))
        except ValueError:
            signal = 0
        sec = f[3].strip()
        entry = {
            "ssid": f[1],
            "signal": signal,
            "secure": bool(sec) and sec != "--",
            # WPA-Enterprise (a user name and a certificate) cannot be joined here.
            "enterprise": "802.1X" in sec,
            "in_use": f[0].strip() == "*",
        }
        old = best.get(f[1])
        if old is None or signal > old["signal"] or entry["in_use"]:
            if old is not None and old["in_use"]:
                entry["in_use"] = True
            best[f[1]] = entry
    return sorted(best.values(), key=lambda n: (-n["signal"], n["ssid"]))


def classify_failure(code: int, text: str) -> str:
    """Why `nmcli connection up` failed, as one word the screen has words for.
    (nmcli never prints the passphrase; the text is not kept.)"""
    low = text.lower()
    if "secrets were required" in low or "802-11-wireless-security" in low or "wrong password" in low:
        return "wrong_password"
    if "no network with ssid" in low or "ssid not found" in low or "could not be found" in low:
        return "not_found"
    if "ip configuration" in low:
        return "no_address"
    if code == 3 or "timeout" in low or "timed out" in low:
        # Most often a wrong password: the access point never answers it.
        return "timeout"
    return "failed"


class Net:
    """What the setup knows about the network, kept fresh by a thread."""

    def __init__(self, sys_root: str = "", run=subprocess.run) -> None:
        self.root = sys_root
        self.run = run
        self.lock = threading.Lock()
        self.networks: list[dict] = []
        self.scanned_at = 0.0
        #: idle | connecting | connected | failed
        self.wifi = {"state": "idle", "ssid": "", "error": ""}

    # --- facts ---------------------------------------------------------------
    def _ifaces(self) -> list[Path]:
        return [p for p in sorted(Path(self.root + "/sys/class/net").glob("*")) if (p / "device").exists()]

    @staticmethod
    def _wireless(dev: Path) -> bool:
        return (dev / "wireless").exists() or (dev / "phy80211").exists()

    def has_wifi(self) -> bool:
        return any(self._wireless(d) for d in self._ifaces())

    def cable(self) -> bool:
        """A wired interface with link."""
        for dev in self._ifaces():
            if self._wireless(dev):
                continue
            try:
                if (dev / "carrier").read_text().strip() == "1":
                    return True
            except OSError:
                continue
        return False

    def has_wired(self) -> bool:
        return any(not self._wireless(d) for d in self._ifaces())

    def online(self) -> bool:
        """An IPv4 default route (as hadash-helper's check)."""
        try:
            rows = Path(self.root + "/proc/net/route").read_text().splitlines()[1:]
        except OSError:
            return False
        return any(len(f) > 2 and f[0] != "lo" and f[1] == "00000000" for f in (r.split() for r in rows))

    # --- Wi-Fi ---------------------------------------------------------------
    def scan(self, rescan: bool = False) -> None:
        if not self.has_wifi():
            with self.lock:
                self.networks = []
            return
        if rescan:
            self.run([NMCLI, "device", "wifi", "rescan"], capture_output=True, timeout=20, check=False)
            time.sleep(2)
        done = self.run([NMCLI, "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"],
                        capture_output=True, text=True, timeout=20, check=False)
        with self.lock:
            if done.returncode == 0:
                self.networks = parse_networks(done.stdout)
            self.scanned_at = time.time()

    def join(self, ssid: str, psk: str, hidden: bool = False) -> None:
        """Write the connection and bring it up; the result is in self.wifi.
        A connection that did not come up is deleted again: a wrong
        passphrase is not kept, and never reaches the disk."""
        with self.lock:
            self.wifi = {"state": "connecting", "ssid": ssid, "error": ""}
        self.forget(keep_state=True)
        NM_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = KEYFILE.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(wifi_keyfile(ssid, psk, str(uuid.uuid4()), hidden))
        os.replace(tmp, KEYFILE)
        self.run([NMCLI, "connection", "load", str(KEYFILE)], capture_output=True, timeout=20, check=False)
        try:
            up = self.run([NMCLI, "--wait", "45", "connection", "up", "id", WIFI_ID],
                          capture_output=True, text=True, timeout=60, check=False)
            code, text = up.returncode, (up.stderr or "") + (up.stdout or "")
        except subprocess.TimeoutExpired:
            code, text = 3, "timeout"
        if code == 0:
            with self.lock:
                self.wifi = {"state": "connected", "ssid": ssid, "error": ""}
            return
        self.forget(keep_state=True)
        with self.lock:
            self.wifi = {"state": "failed", "ssid": ssid, "error": classify_failure(code, text)}

    def forget(self, keep_state: bool = False) -> None:
        self.run([NMCLI, "connection", "delete", "id", WIFI_ID], capture_output=True, timeout=20, check=False)
        for leftover in (KEYFILE, KEYFILE.with_suffix(".tmp")):
            try:
                leftover.unlink()
            except OSError:
                pass
        if not keep_state:
            with self.lock:
                self.wifi = {"state": "idle", "ssid": "", "error": ""}

    def keyfile(self) -> str:
        """The keyfile to carry to the disk: only a connection that came up."""
        with self.lock:
            ok = self.wifi["state"] == "connected"
        return str(KEYFILE) if ok and KEYFILE.is_file() else ""

    def state(self) -> dict:
        with self.lock:
            return {
                "cable": self.cable(),
                "wired": self.has_wired(),
                "wifi_card": self.has_wifi(),
                "online": self.online(),
                "networks": list(self.networks),
                "wifi": dict(self.wifi),
            }
