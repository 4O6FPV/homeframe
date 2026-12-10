#!/usr/bin/python3
"""Homeframe setup: the program behind the setup screens on the USB stick.

Root's, on 127.0.0.1 only. It serves the screens (ui/) to the kiosk browser
and a small JSON API they drive (README.md lists it):

    GET  /api/state            everything the screens show, polled every second
    POST /api/wifi/scan        look for Wi-Fi networks again
    POST /api/wifi/connect     {"ssid", "password", "hidden"}: join; the result is in the state
    POST /api/locale           {"language": "<id>"} and/or {"keyboard": "<id>"}: the screens'
                               language, a plugged-in keyboard's layout (hf_locale.py)
    POST /api/install          {"disk": "<id>", "erase": true}
    POST /api/retry            after a failure: back to choosing
    POST /api/restart | /api/poweroff
    GET  /api/log              the install log, as text (not used by the screens)

The contract is the screens' own: image/brand/setup-ui/API.md.

Every /api request needs the per-start token (in the page's URL fragment,
which a browser never sends) and a loopback Host, as the screen's own setup
page does (agent/hadash_agent/setup.py): a web page reached over the Wi-Fi
just joined can neither read the state nor start an install.

The erase needs the screens' confirmation (a box ticked on a screen that
names the disk), `"erase": true` in the request, and a disk the rules allow
at that moment (hf_disks.py, the installer's rules). hf-install.sh checks
the rules again before it wipes anything.

The Wi-Fi passphrase is in one request body and one root-only keyfile
(hf_net.py). It is never logged, printed or kept in this process.
"""

from __future__ import annotations

import json
import mimetypes
import os
import secrets
import socket
import subprocess  # nosec B404 - fixed argv
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import hf_disks  # noqa: E402
import hf_locale  # noqa: E402
import hf_net  # noqa: E402

RUN = Path(os.environ.get("HF_SETUP_RUN", "/run/homeframe-setup"))
UI = Path(os.environ.get("HF_SETUP_UI", str(HERE / "ui")))
INSTALL = os.environ.get("HF_SETUP_INSTALL", str(HERE / "hf-install.sh"))
PORT = int(os.environ.get("HF_SETUP_PORT", "8765"))
#: labwc's environment file (the setup screen's keyboard layout, hf_locale.py).
LABWC_ENV = Path(os.environ.get("HF_SETUP_LABWC_ENV", str(HERE / "labwc" / "environment")))
LOG_TAIL = 14
#: The steps hf-install.sh names, in order, and the step the screens show for
#: each (image/brand/setup-ui/API.md has words for these four).
STEPS = ("check", "partition", "format", "copy", "configure", "bootloader", "finish")
SHOWN = {"check": "erase", "partition": "erase", "format": "erase", "copy": "copy",
         "configure": "settings", "bootloader": "settings", "finish": "finish"}
SHOWN_STEPS = ("erase", "copy", "settings", "finish")


class Install:
    """One run of hf-install.sh, and what it has said so far."""

    def __init__(self, net: hf_net.Net, locale: hf_locale.Locale | None = None) -> None:
        self.net = net
        self.locale = locale
        self.lock = threading.Lock()
        self.state = "idle"  # idle | running | done | failed
        self.step = ""
        self.failed_step = ""
        self.percent = 0
        self.disk: dict | None = None
        self.lines: list[str] = []
        self.started = 0.0
        self.finished = 0.0
        self.wifi_kept = False

    def start(self, disk: dict) -> bool:
        with self.lock:
            if self.state != "idle":
                return False
            self.state, self.step, self.failed_step, self.percent = "running", "check", "", 0
            self.disk, self.lines, self.started, self.finished = disk, [], time.time(), 0.0
        threading.Thread(target=self._run, args=(disk,), daemon=True).start()
        return True

    def _run(self, disk: dict) -> None:
        RUN.mkdir(parents=True, exist_ok=True)
        log_path = RUN / "install.log"
        env = dict(os.environ, HF_LOG=str(log_path))
        if self.locale is not None:
            env.update(self.locale.env())
        keyfile = self.net.keyfile()
        if keyfile:
            env["HF_WIFI_KEYFILE"] = keyfile
        self.wifi_kept = bool(keyfile)
        code = 1
        try:
            with open(log_path, "w", encoding="utf-8") as log:
                os.chmod(log_path, 0o600)
                proc = subprocess.Popen([INSTALL, disk["path"]], stdout=subprocess.PIPE,  # nosec B603
                                        stderr=subprocess.STDOUT, text=True, errors="replace", env=env,
                                        start_new_session=True)
                assert proc.stdout is not None
                for raw in proc.stdout:
                    line = raw.rstrip("\n")
                    if line.startswith("@"):
                        self._marker(line)
                    if not line.startswith("@pct"):
                        log.write(line + "\n")
                        log.flush()
                        if not line.startswith("@"):
                            with self.lock:
                                self.lines = (self.lines + [line])[-LOG_TAIL:]
                code = proc.wait()
        except OSError as exc:
            with self.lock:
                self.lines.append(f"could not start the install: {exc}")
        with self.lock:
            self.finished = time.time()
            if code == 0:
                self.state, self.percent = "done", 100
            else:
                self.state = "failed"
                self.failed_step = self.failed_step or self.step

    def _marker(self, line: str) -> None:
        word, _, rest = line.partition(" ")
        with self.lock:
            if word == "@step" and rest in STEPS:
                self.step = rest
            elif word == "@pct" and rest.isdigit():
                self.percent = max(self.percent, min(100, int(rest)))
            elif word == "@failed":
                self.failed_step = rest

    def reset(self) -> bool:
        """After a failure: back to choosing (the screens' Try again)."""
        with self.lock:
            if self.state != "failed":
                return False
            # hf-install.sh lets go of the disk when it stops; once more here, so
            # a disk it left mounted is not then refused as "in use".
            subprocess.run(["/usr/bin/umount", "-R", "-l", str(RUN / "target")],  # nosec B603
                           capture_output=True, check=False)
            self.state, self.step, self.failed_step, self.percent, self.lines = "idle", "", "", 0, []
            return True

    def snapshot(self) -> dict:
        with self.lock:
            return {"state": self.state, "step": self.step, "percent": self.percent,
                    "failed_step": self.failed_step, "log": list(self.lines)}


class App:
    def __init__(self) -> None:
        self.token = secrets.token_urlsafe(24)
        self.net = hf_net.Net()
        self.locale = hf_locale.Locale(UI, RUN, LABWC_ENV)
        self.install = Install(self.net, self.locale)
        self.version = (HERE / "VERSION").read_text().strip() if (HERE / "VERSION").exists() else ""
        self.test = (HERE / "TEST").exists()
        self.scan_wanted = threading.Event()
        self.scanning = False
        self.join_lock = threading.Lock()
        self.holds_cache: dict[str, tuple[float, list[str]]] = {}

    def state(self) -> dict:
        """The state, as image/brand/setup-ui/API.md describes it."""
        inst = self.install.snapshot()
        phase = {"idle": "setup", "running": "installing", "done": "done", "failed": "failed"}[inst["state"]]
        net = self.net.state()
        wifi = net["wifi"]
        error = None
        if wifi["state"] == "failed":
            reason = "wrong_password" if wifi["error"] == "wrong_password" else "failed"
            error = {"ssid": wifi["ssid"], "reason": reason}
        out: dict = {
            "phase": phase,
            "version": self.version,
            "network": {
                # Plugged in and the network answers on it.
                "cable": net["cable"] and net["online"],
                "wifi": {
                    "available": net["wifi_card"],
                    "scanning": self.scanning,
                    "networks": [{"ssid": n["ssid"], "signal": n["signal"], "secure": n["secure"]}
                                 for n in net["networks"] if not n["enterprise"]],
                    "connecting": wifi["ssid"] if wifi["state"] == "connecting" else None,
                    "connected": wifi["ssid"] if wifi["state"] == "connected" else None,
                    "error": error,
                },
            },
            "disks": [] if phase == "installing" else [
                {"id": d["name"], "name": d["model"], "size_bytes": d["size_bytes"], "holds": self.holds(d["name"])}
                for d in hf_disks.candidates()],
            "install": {"steps": list(SHOWN_STEPS), "step": SHOWN.get(inst["step"], "erase"),
                        "percent": inst["percent"]},
            # The person takes the stick out first: no countdown, the button restarts.
            "done": {"restart_in": None},
            "locale": self.locale.state(),
        }
        if phase == "setup" and not out["disks"]:
            # "No disk to install on": what the computer does show, and the
            # rule that keeps each out, so the person can tell a disk that
            # was not found from one that may not be erased.
            out["disks_seen"] = [
                {"name": d["model"], "size_bytes": d["size_bytes"], "why": d["why"]}
                for d in hf_disks.refused()][:8]
        if phase == "failed":
            failed = inst["failed_step"] or inst["step"]
            out["failure"] = {
                "step": SHOWN.get(failed, "erase"),
                # Certain only when it stopped before anything was wiped.
                "disk_changed": failed != "check",
                "log": inst["log"][-8:],
            }
        return out

    def holds(self, name: str) -> list[str]:
        """What is on a disk (hf_disks.holds), asked at most every 10 seconds."""
        now = time.time()
        kept = self.holds_cache.get(name)
        if kept and now - kept[0] < 10:
            return kept[1]
        found = hf_disks.holds(name)
        self.holds_cache[name] = (now, found)
        return found

    def scanner(self) -> None:
        """Keep the list of networks fresh while nothing is being installed."""
        last_rescan = 0.0
        while True:
            asked = self.scan_wanted.wait(timeout=5)
            self.scan_wanted.clear()
            if self.install.state == "running" or self.net.wifi["state"] == "connecting":
                continue
            rescan = asked or time.time() - last_rescan > 20
            self.scanning = rescan
            try:
                self.net.scan(rescan=rescan)
                if rescan:
                    last_rescan = time.time()
            except (OSError, subprocess.SubprocessError):
                pass
            self.scanning = False

    # --- actions ---------------------------------------------------------------
    def connect(self, body: dict) -> tuple[int, dict]:
        ssid, psk, hidden = body.get("ssid"), body.get("password", ""), body.get("hidden") is True
        if not hf_net.valid_ssid(ssid):
            return 400, {"error": "bad_ssid"}
        if not hf_net.valid_psk(psk):
            return 400, {"error": "bad_password"}
        if self.install.state == "running":
            return 409, {"error": "installing"}
        if not self.join_lock.acquire(blocking=False):
            return 409, {"error": "busy"}

        def run() -> None:
            try:
                self.net.join(ssid, psk, hidden)
            except (OSError, subprocess.SubprocessError):
                self.net.forget(keep_state=True)
                self.net.wifi = {"state": "failed", "ssid": ssid, "error": "failed"}
            finally:
                self.join_lock.release()

        self.net.wifi = {"state": "connecting", "ssid": ssid, "error": ""}
        threading.Thread(target=run, daemon=True).start()
        return 202, {"ok": True}

    def choose_locale(self, body: dict) -> tuple[int, dict]:
        if self.install.state == "running":
            return 409, {"error": "installing"}
        return self.locale.choose(body)

    def start_install(self, body: dict) -> tuple[int, dict]:
        name = body.get("disk")
        disks = {d["name"]: d for d in hf_disks.candidates()}
        if not isinstance(name, str) or name not in disks:
            return 400, {"error": "not_a_disk"}
        # Only with the screens' confirmation: `true`, nothing that is merely truthy.
        if body.get("erase") is not True:
            return 400, {"error": "not_confirmed"}
        if not self.install.start(disks[name]):
            return 409, {"error": "already"}
        return 202, {"ok": True}

    @staticmethod
    def power(what: str) -> tuple[int, dict]:
        subprocess.Popen(["/usr/bin/systemctl", "--no-block", what])  # nosec B603
        return 202, {"ok": True}


def ui_files() -> dict[str, tuple[Path, str]]:
    """The setup pages' files by their path under ui/, with their content type.

    Regular files only, and only those that really are inside ui/ (a link out
    of it is left out).
    """
    root = UI.resolve()
    files: dict[str, tuple[Path, str]] = {}
    if not root.is_dir():
        return files
    for found in root.rglob("*"):
        real = found.resolve()
        if not found.is_file() or root not in real.parents:
            continue
        ctype = mimetypes.guess_type(found.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        files[found.relative_to(root).as_posix()] = (real, ctype)
    return files


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "HomeframeSetup"

        def log_message(self, *_args) -> None:  # nothing per request: no noise, no bodies
            return

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: dict) -> None:
            self._send(code, json.dumps(data).encode(), "application/json")

        def _allowed(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "localhost"):
                return False
            given = self.headers.get("X-Setup-Token") or ""
            return secrets.compare_digest(given, app.token)

        def _static(self, path: str) -> None:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("127.0.0.1", "localhost"):
                self._json(403, {"error": "forbidden"})
                return
            # Only a file that is really in ui/: the request picks one from
            # the list of what is there, and never names a path to open.
            found = ui_files().get(path.lstrip("/") or "index.html")
            if found is None:
                self._json(404, {"error": "not_found"})
                return
            target, ctype = found
            self._send(200, target.read_bytes(), ctype)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if not path.startswith("/api/"):
                self._static(path)
                return
            if not self._allowed():
                self._json(403, {"error": "forbidden"})
                return
            if path == "/api/state":
                self._json(200, app.state())
            elif path == "/api/log":
                try:
                    text = (RUN / "install.log").read_text(errors="replace")
                except OSError:
                    text = ""
                self._send(200, text.encode(), "text/plain; charset=utf-8")
            else:
                self._json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if not self._allowed():
                self._json(403, {"error": "forbidden"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}") if 0 <= length <= 4096 else None
            except ValueError:
                body = None
            if not isinstance(body, dict):
                self._json(400, {"error": "bad_request"})
                return
            if path == "/api/wifi/scan":
                app.scan_wanted.set()
                code, data = 202, {"ok": True}
            elif path == "/api/wifi/connect":
                code, data = app.connect(body)
            elif path == "/api/locale":
                code, data = app.choose_locale(body)
            elif path == "/api/install":
                code, data = app.start_install(body)
            elif path == "/api/retry":
                code, data = (200, {"ok": True}) if app.install.reset() else (409, {"error": "not_failed"})
            elif path == "/api/restart":
                code, data = app.power("reboot")
            elif path == "/api/poweroff":
                code, data = app.power("poweroff")
            else:
                code, data = 404, {"error": "not_found"}
            self._json(code, data)

    return Handler


def notify_ready() -> None:
    """systemd's readiness message (Type=notify), without a library."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(addr)
            sock.sendall(b"READY=1")
        except OSError:
            pass


def main() -> None:
    app = App()
    RUN.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(app))
    # The kiosk's browser opens this; the token is after the #, so it is in
    # no request line and no log. Readable by the kiosk's user only.
    url = RUN / "url"
    fd = os.open(url, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w") as handle:
        handle.write(f"http://127.0.0.1:{PORT}/index.html#{app.token}\n")
    try:
        import grp
        os.chown(url, 0, grp.getgrnam(os.environ.get("HF_SETUP_GROUP", "hadash")).gr_gid)
    except (KeyError, OSError):
        pass
    # The keyboard layout chosen before a restart of this program or its screen.
    app.locale.apply_keyboard(reconfigure=False)
    threading.Thread(target=app.scanner, daemon=True).start()
    app.scan_wanted.set()
    notify_ready()
    server.serve_forever()


if __name__ == "__main__":
    main()
