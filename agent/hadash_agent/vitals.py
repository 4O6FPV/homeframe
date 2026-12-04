"""The Pi's vitals for the admin's Device health page (#123).

Four cheap readings, each from one small kernel file, read on every report:

- the Wi-Fi signal in dBm (/proc/net/wireless), and whether the Pi is on
  Wi-Fi or a cable (/sys/class/net/<iface>/operstate);
- the processor's temperature (/sys/class/thermal/thermal_zone0/temp, in
  thousandths of a degree): a Pi in a closed case throttles at 80 °C and
  the page stutters long before anyone thinks of heat;
- seconds since the Pi started (/proc/uptime): a screen that keeps
  rebooting shows a short uptime before anyone notices the reboots.

Each is `None` when the file is not there or does not read (a desktop
without Wi-Fi, a container in the tests): the server reads `None` as "not
said", never as a fault. Nothing here writes or runs anything.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path("/")


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="ascii", errors="replace")
    except OSError:
        return None


def wifi_rssi_dbm(root: Path = ROOT) -> int | None:
    """The strongest wireless interface's signal level in dBm, or None.

    /proc/net/wireless has two header lines, then one per interface:
    ``wlan0: 0000   58.  -52.  -256 ...``: link quality, level, noise. The
    level is dBm on every driver a Pi ships with (brcmfmac).
    """
    text = _read(root / "proc/net/wireless")
    if not text:
        return None
    best: int | None = None
    for line in text.splitlines()[2:]:
        _iface, _, rest = line.partition(":")
        fields = rest.split()
        if len(fields) < 3:
            continue
        try:
            level = int(float(fields[2].rstrip(".")))
        except ValueError:
            continue
        # 0 and positive levels are a driver with nothing to say yet.
        if -127 < level < 0 and (best is None or level > best):
            best = level
    return best


def network(root: Path = ROOT) -> str | None:
    """`wifi` when a wireless interface is up, else `ethernet` when a cable
    is, else None (offline, or not readable)."""
    net = root / "sys/class/net"
    try:
        interfaces = sorted(p for p in net.iterdir() if p.name != "lo")
    except OSError:
        return None
    wired = False
    for iface in interfaces:
        if (_read(iface / "operstate") or "").strip() != "up":
            continue
        if (iface / "wireless").exists() or (iface / "phy80211").exists():
            return "wifi"
        if (iface / "device").exists():
            # A real adapter, not a bridge or a VPN's tunnel.
            wired = True
    return "ethernet" if wired else None


def temp_c(root: Path = ROOT) -> float | None:
    """The SoC's temperature in °C, to a tenth, or None."""
    text = _read(root / "sys/class/thermal/thermal_zone0/temp")
    try:
        milli = int((text or "").strip())
    except ValueError:
        return None
    value = round(milli / 1000, 1)
    return value if -40 <= value <= 150 else None


def uptime_s(root: Path = ROOT) -> int | None:
    """Whole seconds since boot, or None."""
    text = _read(root / "proc/uptime")
    try:
        return int(float((text or "").split()[0]))
    except (IndexError, ValueError):
        return None


def report(root: Path = ROOT) -> dict[str, object]:
    """The fields for the agent's report; each reading on its own, so one
    that fails never costs the others."""
    readings = {
        "wifi_rssi_dbm": wifi_rssi_dbm(root),
        "network": network(root),
        "temp_c": temp_c(root),
        "uptime_s": uptime_s(root),
    }
    return {key: value for key, value in readings.items() if value is not None}
