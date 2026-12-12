"""One TV over adb: keys, the focused element (uiautomator), the app in front, atrace.

Inputs go through `input keyevent` (they skip accessibility key filters; volume and
mute are never sent). Reading focus is a `uiautomator dump`: about 2 s on a Shield,
so a crawl is slow but needs nothing installed on the TV.
"""
from __future__ import annotations

import html
import re
import subprocess
import time

KEYS = {"UP": "DPAD_UP", "DOWN": "DPAD_DOWN", "LEFT": "DPAD_LEFT", "RIGHT": "DPAD_RIGHT", "OK": "DPAD_CENTER",
        "BACK": "BACK", "HOME": "HOME"}
# Keys a crawl may send. OK is not here: it only goes through Device.ok(), on a named target.
SAFE = {"UP", "DOWN", "LEFT", "RIGHT", "BACK", "HOME"}

_NODE = re.compile(r"<node ([^>]*?)/?>")
_ATTR = re.compile(r'([\w-]+)="([^"]*)"')
_BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


def parse_nodes(xml: str) -> list[dict]:
    return [dict(_ATTR.findall(m.group(1))) for m in _NODE.finditer(xml)]


def bounds(node: dict) -> tuple[int, int, int, int] | None:
    m = _BOUNDS.match(node.get("bounds", ""))
    return tuple(map(int, m.groups())) if m else None  # type: ignore[return-value]


def focus_of(xml: str) -> dict | None:
    """The focused element of a uiautomator dump: label (its own text or description, else the
    first text inside it), bounds, and how many nodes claim focus (DPAD-2 wants exactly one)."""
    ns = parse_nodes(xml)
    focused = [n for n in ns if n.get("focused") == "true"]
    if not focused:
        return None
    n = focused[-1]
    label = n.get("text") or n.get("content-desc") or ""
    b = bounds(n)
    if not label and b:
        i = ns.index(n)
        for m in ns[i + 1:i + 40]:
            mb = bounds(m)
            if mb and mb[0] >= b[0] and mb[1] >= b[1] and mb[2] <= b[2] and mb[3] <= b[3]:
                t = m.get("text") or m.get("content-desc")
                if t:
                    label = t
                    break
    return {"label": label.replace("&amp;", "&")[:80], "bounds": n.get("bounds", ""), "package": n.get("package", ""),
            "n_focused": len(focused)}


def labels_of(xml: str, package: str) -> list[str]:
    """Every text and description an app's nodes carry (a button with only a mark has its
    description), in order, once each: what `shows` / `hides` expectations look in."""
    out: list[str] = []
    for n in parse_nodes(xml):
        if n.get("package") != package:
            continue
        for t in (n.get("text"), n.get("content-desc")):
            t = html.unescape(t or "").strip()
            if t and t not in out:
                out.append(t)
    return out


def texts_of(xml: str, package: str) -> list[str]:
    """Every text an app draws in a uiautomator dump (its own nodes only), in order, once each."""
    out: list[str] = []
    for n in parse_nodes(xml):
        t = html.unescape(n.get("text") or "").strip()
        if t and n.get("package") == package and t not in out:
            out.append(t)
    return out


# Android's en-XA pseudo-locale (a debug or qa build: isPseudoLocalesEnabled) writes each
# strings.xml sentence accented and padded, in brackets: "[Ûþ ñéxţ one two]".
_PSEUDO = re.compile(r"^\[.*[^\x00-\x7f].*\]$", re.S)
# Words a person reads (the screens' i18n scanner's heuristic): a capital, a word, a space, a word.
_WORDS = re.compile(r"[A-Z][a-z'’]+[,.]?\s+[A-Za-z'’]+")


def pseudo_report(texts: list[str]) -> dict:
    """Under en-XA: which texts came from strings.xml (pseudo) and which are plain English
    sentences still written in code (plain). Numbers, names and single words are neither."""
    pseudo = [t for t in texts if _PSEUDO.match(t)]
    plain = [t for t in texts if t not in pseudo and _WORDS.search(t) and not re.search(r"[^\x00-\x7f’]", t)]
    return {"pseudo": pseudo, "plain": plain}


def activity_of(line: str) -> str:
    """The component in a dumpsys line naming the resumed activity (either Android's form)."""
    m = re.search(r"ActivityRecord\{\S+ \S+ (\S+)", line)
    return m.group(1) if m else ""


def ident(f: dict | None) -> str:
    return f"{f['label']}@{f['bounds']}" if f else "NONE"


class Device:
    def __init__(self, target: dict, package: str = "app.homeframe.tv"):
        self.adb = list(target.get("adb", ["adb"])) + ["-s", target["serial"]]
        self.package = package
        # the server's id for this TV and a command that asks the server for a test chip (walk "test_chip" steps)
        self.tv_id = target.get("tv_id", "")
        self.command_cmd = target.get("command_cmd")

    def sh(self, cmd: str, timeout: int = 40) -> str:
        p = subprocess.run(self.adb + ["shell", cmd], capture_output=True, timeout=timeout)
        return p.stdout.decode(errors="replace")

    def key(self, name: str) -> None:
        if name not in SAFE:
            raise ValueError(f"key {name!r} is not one a crawl sends (OK only through ok())")
        self.sh(f"input keyevent {KEYS[name]}")

    def keys(self, names: list[str]) -> None:
        """Several keys in one adb call, as fast as the TV takes them (a quick thumb)."""
        for n in names:
            if n not in SAFE:
                raise ValueError(f"key {n!r} is not one a crawl sends")
        self.sh("; ".join(f"input keyevent {KEYS[n]}" for n in names))

    def burst(self, names: list[str], ok_on: str | None = None) -> bool:
        """Keys back to back in one `input` call (a few ms apart: a press during the transition
        the previous one started). OK may be among them only when the highlight is on [ok_on]
        now; returns False (nothing sent) otherwise."""
        if "OK" in names:
            f = self.focus()
            if not ok_on or not f or not f["label"].startswith(ok_on):
                return False
        for n in names:
            if n != "OK" and n not in SAFE:
                raise ValueError(f"key {n!r} is not one a crawl sends")
        self.sh("input keyevent " + " ".join(KEYS[n] for n in names))
        return True

    def focus(self) -> dict | None:
        for _ in range(3):
            xml = self.sh("uiautomator dump /data/local/tmp/tvcrawl.xml >/dev/null 2>&1; cat /data/local/tmp/tvcrawl.xml")
            if "<hierarchy" in xml:
                return focus_of(xml)
            time.sleep(0.5)
        return None

    def activity(self) -> str:
        # Android 11 (Shield) prints mResumedActivity; 12+ (Google TV Streamer) topResumedActivity=
        out = self.sh("dumpsys activity activities | grep -m1 -E 'mResumedActivity|topResumedActivity='")
        return activity_of(out)

    def ok(self, label_prefix: str) -> dict | None:
        """OK, only when the highlight is on the element named [label_prefix] (an OK anywhere
        else could start a film, switch a light or open an app). Returns the focus it pressed on,
        or None (nothing pressed)."""
        f = self.focus()
        if not f or not f["label"].startswith(label_prefix):
            return None
        self.sh(f"input keyevent {KEYS['OK']}")
        return f

    def awake(self) -> bool:
        return "mWakefulness=Awake" in self.sh("dumpsys power | grep mWakefulness=")

    def music_fake(self, on: bool) -> None:
        """A QA build's pretend music mode session (HF_MUSIC_FAKE=1 builds only; a store build
        ignores it): the music mode screen with nothing reaching the server or a speaker."""
        self.sh("am start -a android.intent.action.MAIN -c android.intent.category.HOME "
                f"-n {self.package}/.HomeActivity --ez music_fake {'true' if on else 'false'}")

    def demo(self, mode: bool | str) -> None:
        """The app's demo house (no server, no Home Assistant: docs/DEMO.md), as a Guest TV sees it
        with "guest"; False ends it and the TV's own set-up comes back. The app starts over."""
        if mode not in (True, False, "guest"):
            raise ValueError(f"demo is true, false or \"guest\", not {mode!r}")
        on = "true" if mode else "false"
        guest = "true" if mode == "guest" else "false"
        self.sh(f"am start -n {self.package}/.ProvisionActivity --ez demo {on} --ez demo_guest {guest}")

    def set_locale(self, tag: str) -> str | None:
        """The app's own language (Android 13+ per-app locales; "" puts it back to the system's).
        en-XA, the pseudo-locale, needs a debug or qa build. Returns why it could not, or None."""
        if tag and not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", tag):
            raise ValueError(f"not a locale tag: {tag!r}")
        out = self.sh(f"cmd locale set-app-locales {self.package} --locales '{tag}' 2>&1; echo rc=$?")
        if "rc=0" not in out or "Unknown command" in out or "Exception" in out:
            return f"set-app-locales failed (Android 13+ only; on a Shield set the language in Settings): {out.strip()[:160]}"
        return None

    def labels(self) -> list[str]:
        xml = self.sh("uiautomator dump /data/local/tmp/tvcrawl.xml >/dev/null 2>&1; cat /data/local/tmp/tvcrawl.xml")
        return labels_of(xml, self.package)

    def texts(self) -> list[str]:
        xml = self.sh("uiautomator dump /data/local/tmp/tvcrawl.xml >/dev/null 2>&1; cat /data/local/tmp/tvcrawl.xml")
        return texts_of(xml, self.package)

    # -- the screen at rest ------------------------------------------------------------------
    THUMB = (96, 54)

    def thumb(self) -> bytes:
        """The screen now as a 96x54 grayscale thumbnail (raw bytes): enough to see a layer left
        half faded, a dialog still up, a highlight in the wrong place; blind to text detail."""
        p = subprocess.run(self.adb + ["exec-out", "screencap", "-p"], capture_output=True, timeout=40)
        w, h = self.THUMB
        q = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-vf", f"scale={w}:{h}:flags=area,format=gray",
                            "-f", "rawvideo", "pipe:1"], input=p.stdout, capture_output=True, timeout=40)
        return q.stdout

    def frames_rendered(self, window_s: float) -> int | None:
        """Frames the app drew during [window_s] of doing nothing (gfxinfo): at rest it should be
        none, or only what is meant to move (a progress line, a clock's minute)."""
        self.sh(f"dumpsys gfxinfo {self.package} reset >/dev/null")
        time.sleep(window_s)
        out = self.sh(f"dumpsys gfxinfo {self.package}")
        m = re.search(r"Total frames rendered:\s*(\d+)", out)
        return int(m.group(1)) if m else None

    SCREENS = {"night", "morning", "weather", "search", "music", "settings", "apps", "calendar", "lists"}

    def open_screen(self, name: str) -> None:
        """One of Homeframe's own screens, the way a server command opens it (no house action)."""
        if name not in self.SCREENS:
            raise ValueError(f"screen {name!r} is not one tvcrawl opens")
        self.sh("am start -a android.intent.action.MAIN -c android.intent.category.HOME "
                f"-n {self.package}/.HomeActivity --es screen {name}")

    # -- a second remote: the living room's Sofabaton, replayed through Android's `hid` tool ------
    # What the Sofabaton X1S ("Sofabaton 695B", a Bluetooth HID keyboard) sends the Shield, from its
    # hub backup: the arrows as keyboard usages, OK as consumer Menu Pick (0x41), Back and Home as
    # AC Back / AC Home, Play/Pause 0xCD, Play 0xB0, FF 0xB3, REW 0xB4. Its volume and mute go by IR
    # to the TV and never reach the box. Menu (0x40) is left out: on a Shield it opens Sleep.
    HID_KB = {"UP": 0x52, "DOWN": 0x51, "LEFT": 0x50, "RIGHT": 0x4F}
    HID_CC = {"OK": 0x41, "BACK": 0x224, "HOME": 0x223, "PLAY_PAUSE": 0xCD, "PLAY": 0xB0, "FF": 0xB3, "REW": 0xB4}
    HID_DESC = [0x05, 0x01, 0x09, 0x06, 0xA1, 0x01, 0x85, 0x01, 0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7, 0x15, 0x00,
                0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02, 0x95, 0x01, 0x75, 0x08, 0x81, 0x01, 0x95, 0x06,
                0x75, 0x08, 0x15, 0x00, 0x25, 0xFF, 0x05, 0x07, 0x19, 0x00, 0x29, 0xFF, 0x81, 0x00, 0xC0,
                0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0x85, 0x02, 0x15, 0x00, 0x26, 0xFF, 0x03, 0x19, 0x00, 0x2A,
                0xFF, 0x03, 0x75, 0x10, 0x95, 0x01, 0x81, 0x00, 0xC0]

    @classmethod
    def hid_script(cls, names: list[str], gap_ms: int = 700) -> str:
        """The `hid` tool's command lines for [names] pressed on the Sofabaton (pure: testable)."""
        import json as _json
        lines = [{"id": 1, "command": "register", "name": "Sofabaton QA", "vid": 0x1D5A, "pid": 0xC0D9,
                  "bus": "bluetooth", "descriptor": cls.HID_DESC},
                 {"id": 1, "command": "delay", "duration": 2500}]
        for n in names:
            if n in cls.HID_KB:
                down, up = [1, 0, 0, cls.HID_KB[n], 0, 0, 0, 0, 0], [1, 0, 0, 0, 0, 0, 0, 0, 0]
            elif n in cls.HID_CC:
                u = cls.HID_CC[n]
                down, up = [2, u & 0xFF, u >> 8], [2, 0, 0]
            else:
                raise ValueError(f"the Sofabaton has no key {n!r} a crawl sends")
            lines += [{"id": 1, "command": "report", "report": down}, {"id": 1, "command": "delay", "duration": 80},
                      {"id": 1, "command": "report", "report": up}, {"id": 1, "command": "delay", "duration": gap_ms}]
        lines.append({"id": 1, "command": "delay", "duration": 1200})
        return "\n".join(_json.dumps(x) for x in lines) + "\n"

    def sofabaton(self, names: list[str], ok_on: str | None = None, gap_ms: int = 700) -> bool:
        """[names] pressed on a replayed Sofabaton (a virtual Bluetooth HID remote, gone when the
        script ends). OK / PLAY_PAUSE / PLAY only when the highlight is on [ok_on] now."""
        if any(n in ("OK", "PLAY_PAUSE", "PLAY", "FF", "REW") for n in names):
            f = self.focus()
            if not ok_on or not f or not f["label"].startswith(ok_on):
                return False
        script = self.hid_script(names, gap_ms)
        # on the command line (an adb run through `docker exec` has no stdin to pipe a file through)
        import base64 as _b64
        b = _b64.b64encode(script.encode()).decode()
        self.sh(f"echo {b} | base64 -d > /data/local/tmp/tvcrawl-hid.json && hid /data/local/tmp/tvcrawl-hid.json >/dev/null 2>&1",
                timeout=60 + len(names) * 2)
        return True

    def meminfo(self) -> dict:
        """The app's memory now (dumpsys meminfo): total PSS, Java and native heap, views, in kB."""
        # by pid: on a Shield (Android 11) the package name printed the system-wide summary
        out = self.sh(f"dumpsys meminfo $(pidof {self.package} | cut -d' ' -f1)")
        def num(pat):
            m = re.search(pat, out)
            return int(m.group(1)) if m else None
        return {"pss": num(r"TOTAL PSS:\s*(\d+)") or num(r"TOTAL\s+(\d+)"), "java": num(r"Java Heap:\s*(\d+)"),
                "native": num(r"Native Heap:\s*(\d+)"), "graphics": num(r"Graphics:\s*(\d+)"),
                "views": num(r"Views:\s*(\d+)"), "activities": num(r"Activities:\s*(\d+)")}

    def screencap(self, path: str) -> None:
        p = subprocess.run(self.adb + ["exec-out", "screencap", "-p"], capture_output=True, timeout=40)
        with open(path, "wb") as fh:
            fh.write(p.stdout)

    def pid(self) -> str:
        return self.sh(f"pidof {self.package}").strip().split(" ")[0]

    def trace_keys(self, keys: list[str], gap_s: float = 1.0, buffer_kb: int = 32768) -> str:
        """atrace (input, view) around [keys] sent [gap_s] apart; the text dump."""
        for k in keys:
            if k not in SAFE:
                raise ValueError(f"key {k!r} is not one a crawl sends")
        cats = f"-b {buffer_kb} -a {self.package} input view"
        self.sh(f"atrace --async_start {cats} >/dev/null 2>&1")
        time.sleep(0.5)
        self.sh("; ".join(f"input keyevent {KEYS[k]}; sleep {gap_s}" for k in keys), timeout=60 + int(len(keys) * gap_s))
        time.sleep(0.8)
        return self.sh(f"atrace --async_stop {cats}", timeout=60)
