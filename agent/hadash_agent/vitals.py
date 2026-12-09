"""The Pi's vitals for the admin's Device health page (#123).

Four cheap readings, each from one small kernel file, read on every report:

- the Wi-Fi signal in dBm (/proc/net/wireless), and whether the Pi is on
  Wi-Fi or a cable (/sys/class/net/<iface>/operstate);
- the processor's temperature (/sys/class/thermal/thermal_zone0/temp, in
  thousandths of a degree): a Pi in a closed case throttles at 80 °C and
  the page stutters long before anyone thinks of heat. A mini PC is read
  from its processor's own sensor (/sys/class/hwmon: k10temp on AMD,
  coretemp on Intel), since many have no thermal zone, or one that reads
  the board;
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


#: A PC's processor sensors under /sys/class/hwmon, best first: AMD (k10temp,
#: or zenpower where it replaces it), then Intel (coretemp). A Pi has none of
#: these and keeps reading its thermal zone.
_CPU_HWMON = ("k10temp", "zenpower", "coretemp")
#: Which of a sensor's readings is the processor as a whole, best first, by
#: the label the driver gives it; unlabeled or unknown, the hottest one.
_CPU_LABELS = ("tdie", "tctl", "package id 0")


def _degrees(text: str | None) -> float | None:
    """Thousandths of a degree as the kernel writes them, in °C to a tenth."""
    try:
        milli = int((text or "").strip())
    except ValueError:
        return None
    value = round(milli / 1000, 1)
    return value if -40 <= value <= 150 else None


def _hwmon_temp(root: Path) -> float | None:
    """A PC processor's own sensor (k10temp, coretemp), or None."""
    try:
        chips = sorted((root / "sys/class/hwmon").iterdir())
    except OSError:
        return None
    named = {(_read(chip / "name") or "").strip(): chip for chip in reversed(chips)}
    for name in _CPU_HWMON:
        chip = named.get(name)
        if chip is None:
            continue
        readings: dict[str, float] = {}
        try:
            inputs = sorted(chip.glob("temp*_input"))
        except OSError:
            inputs = []
        for path in inputs:
            value = _degrees(_read(path))
            if value is None:
                continue
            label = _read(path.with_name(path.name.replace("_input", "_label")))
            readings[(label or path.name).strip().lower()] = value
        for label in _CPU_LABELS:
            if label in readings:
                return readings[label]
        if readings:
            return max(readings.values())
    return None


def _zone_temp(root: Path) -> float | None:
    """The first thermal zone (a Pi's SoC); on a PC, the processor package's
    zone before the board's own (acpitz reads a fixed number on many)."""
    zones = root / "sys/class/thermal"
    try:
        found = sorted(zones.glob("thermal_zone*"))
    except OSError:
        found = []
    for zone in found:
        if (_read(zone / "type") or "").strip() == "x86_pkg_temp":
            value = _degrees(_read(zone / "temp"))
            if value is not None:
                return value
    return _degrees(_read(zones / "thermal_zone0/temp"))


def temp_c(root: Path = ROOT) -> float | None:
    """The processor's temperature in °C, to a tenth, or None: a PC's own
    sensor where there is one, else the thermal zone (every Pi)."""
    value = _hwmon_temp(root)
    return value if value is not None else _zone_temp(root)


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
