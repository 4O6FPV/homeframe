#!/usr/bin/env python3
"""A backlight that misbehaves on request (the lab VM), as a FUSE directory.

Mounted where a kernel's /sys/class/backlight would be, it holds one device
with the files the Pi agent uses: brightness, bl_power, max_brightness,
actual_brightness. A `mode` file beside the device says how writes behave:

    ok      a write is taken at once and actual_brightness follows
    hang    a write blocks for HANG seconds (default 40) and fails with
            ETIMEDOUT, as a display controller that stopped answering on I2C
    stuck   a write succeeds and actual_brightness never changes

`writes` lists every write seen (time, file, value, outcome).

    fake-backlight.py MOUNTPOINT [DEVICE-NAME] [HANG-SECONDS]

Needs python3-fusepy and /dev/fuse; run as root (allow_other).
"""
import errno
import stat
import sys
import threading
import time

try:
    from fusepy import FUSE, FuseOSError, Operations  # Debian's name for the module
except ImportError:
    from fuse import FUSE, FuseOSError, Operations


class Backlight(Operations):
    def __init__(self, name: str, hang: float) -> None:
        self.name, self.hang = name, hang
        self.lock = threading.Lock()
        self.values = {"brightness": "255", "bl_power": "0", "max_brightness": "255", "actual_brightness": "255"}
        self.mode = "ok"
        self.log: list[str] = []
        self.started = time.time()

    def _text(self, path: str) -> str | None:
        if path == "/mode":
            return self.mode + "\n"
        if path == "/writes":
            return "".join(self.log)
        leaf = path.removeprefix(f"/{self.name}/")
        return self.values[leaf] + "\n" if leaf in self.values else None

    def getattr(self, path, fh=None):
        base = {"st_uid": 0, "st_gid": 0, "st_atime": self.started, "st_mtime": self.started, "st_ctime": self.started}
        if path in ("/", f"/{self.name}"):
            return {**base, "st_mode": stat.S_IFDIR | 0o755, "st_nlink": 2}
        text = self._text(path)
        if text is None:
            raise FuseOSError(errno.ENOENT)
        writable = path == "/mode" or path.endswith(("/brightness", "/bl_power"))
        # World-writable, as the installer's udev rule leaves a real one for the agent.
        return {**base, "st_mode": stat.S_IFREG | (0o666 if writable else 0o444), "st_nlink": 1, "st_size": len(text)}

    def readdir(self, path, fh):
        if path == "/":
            return [".", "..", self.name, "mode", "writes"]
        return [".", "..", *self.values]

    def open(self, path, flags):
        return 0

    def truncate(self, path, length, fh=None):
        return 0

    def read(self, path, size, offset, fh):
        text = self._text(path)
        if text is None:
            raise FuseOSError(errno.ENOENT)
        return text.encode()[offset:offset + size]

    def write(self, path, data, offset, fh):
        value = data.decode(errors="replace").strip()
        if path == "/mode":
            if value not in ("ok", "hang", "stuck"):
                raise FuseOSError(errno.EINVAL)
            self.mode = value
            return len(data)
        leaf = path.removeprefix(f"/{self.name}/")
        if leaf not in ("brightness", "bl_power"):
            raise FuseOSError(errno.EACCES)
        mode, at = self.mode, time.time() - self.started
        if mode == "hang":
            time.sleep(self.hang)
            self.log.append(f"{at:8.1f}s {leaf}={value} ETIMEDOUT after {self.hang:.0f}s\n")
            raise FuseOSError(errno.ETIMEDOUT)
        with self.lock:
            self.values[leaf] = value
            if mode == "ok" and leaf == "brightness":
                self.values["actual_brightness"] = value
        self.log.append(f"{at:8.1f}s {leaf}={value} {'taken' if mode == 'ok' else 'taken, nothing changed'}\n")
        return len(data)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    FUSE(Backlight(sys.argv[2] if len(sys.argv) > 2 else "10-0045", float(sys.argv[3]) if len(sys.argv) > 3 else 40.0),
         sys.argv[1], foreground=True, allow_other=True, default_permissions=False, direct_io=True)
