"""Checks on the Raspberry Pi image layer (image/pi, image/imager).

No build here: these check that the pi-gen stage is complete, that it keeps
the promises the image makes (no secrets, SSH off, Imager customization kept,
SD-friendly settings that win over install.sh's), and that the Imager list
template and its filler produce what Raspberry Pi Imager reads.

    python3 -m pytest image/tests
"""

from __future__ import annotations

import hashlib
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PI = ROOT / "image" / "pi"
STAGE = PI / "stage-homeframe"
IMAGER = ROOT / "image" / "imager"
TEMPLATE = IMAGER / "os_list_homeframe.json"
FILL = IMAGER / "fill_os_list.py"
FIRST_BOOT = STAGE / "04-first-boot"
SEED_CLEANUP = FIRST_BOOT / "files" / "seed-cleanup"
CHECKS = STAGE / "99-checks" / "00-run.sh"
SIGN = ROOT / "image" / "sign.sh"
WORKFLOWS = ROOT / ".github" / "workflows"

DEVICES = {"pi5-64bit", "pi4-64bit", "pi3-64bit"}
OS_KEYS = {
    "name", "description", "icon", "url", "extract_size", "extract_sha256",
    "image_download_size", "image_download_sha256", "release_date", "init_format", "devices",
}


def _scripts() -> list[Path]:
    return sorted(p for p in STAGE.rglob("*.sh")) + [PI / "build.sh", SIGN]


def test_stage_layout() -> None:
    assert (STAGE / "prerun.sh").is_file()
    assert (STAGE / "EXPORT_IMAGE").is_file()
    subs = sorted(p.name for p in STAGE.iterdir() if p.is_dir())
    assert subs == ["00-agent", "01-mesa", "02-splash", "03-sd-card", "04-first-boot", "99-checks"], subs
    for script in [*_scripts(), SEED_CLEANUP]:
        assert os.access(script, os.X_OK), f"{script} is not executable"


def test_shell_scripts_parse() -> None:
    for script in _scripts():
        subprocess.run(["bash", "-n", str(script)], check=True)
    subprocess.run(["sh", "-n", str(SEED_CLEANUP)], check=True)


def test_agent_installed_in_image_mode_without_server() -> None:
    run = (STAGE / "00-agent" / "00-run.sh").read_text()
    assert re.search(r"install\.sh --image --pair\b", run)
    assert "--url" not in run, "the server is found on first boot, never baked in"
    # /tmp is a fresh tmpfs inside every on_chroot: the copy must live elsewhere.
    assert "/tmp/" not in run
    assert "rm -rf" in run


def test_journal_dropin_wins_over_install_sh() -> None:
    sd = STAGE / "03-sd-card"
    dropin = sd / "files" / "journald-95-homeframe-image.conf"
    # Installed under the name after the prefix, next to install.sh's own.
    installed = dropin.name.removeprefix("journald-")
    assert installed > "90-hadash-journald.conf", "must sort after install.sh's drop-in"
    assert f"journald.conf.d/{installed}" in (sd / "01-run.sh").read_text()
    text = dropin.read_text()
    assert "Storage=volatile" in text
    assert re.search(r"^RuntimeMaxUse=\d+M$", text, re.M)


def test_build_config_bakes_no_secret() -> None:
    build = (PI / "build.sh").read_text()
    # pi-gen needs a first-user password once its console rename wizard is off
    # (that wizard makes a sudo user for anyone with a keyboard): a random one
    # per build, which 04-first-boot locks and 99-checks checks.
    (line,) = re.findall(r"^FIRST_USER_PASS=.*$", build, re.M)
    assert line == 'FIRST_USER_PASS="$FIRST_PASS"'
    assert re.search(r'^FIRST_PASS="\$\(python3 -c .import secrets; print\(secrets\.token_hex\(32\)\).\)"$', build, re.M)
    assert re.search(r"^DISABLE_FIRST_BOOT_USER_RENAME=1$", build, re.M)
    assert 'rm -f "$PIGEN/config"' in build
    assert re.search(r"usermod -p '!' \"\$\{FIRST_USER_NAME\}\"", (FIRST_BOOT / "00-run.sh").read_text())
    assert re.search(r"^ENABLE_SSH=0$", build, re.M)
    assert re.search(r"^ENABLE_CLOUD_INIT=1$", build, re.M)
    # Pinned pi-gen: a tag and the commit it must resolve to.
    assert re.search(r'^PI_GEN_TAG="\d{4}-\d{2}-\d{2}-raspios-\w+-arm64"$', build, re.M)
    assert re.search(r'^PI_GEN_COMMIT="[0-9a-f]{40}"$', build, re.M)


def _entry(doc: dict) -> dict:
    (entry,) = doc["os_list"]
    return entry


def test_template_structure() -> None:
    doc = json.loads(TEMPLATE.read_text())
    entry = _entry(doc)
    assert OS_KEYS <= set(entry), OS_KEYS - set(entry)
    assert entry["name"] == "Homeframe"
    # Trixie's pi-gen writes cloud-init's files to the boot partition; Imager
    # only customizes an image whose entry names a format it can apply.
    assert entry["init_format"] == "cloudinit-rpi"
    assert set(entry["devices"]) == DEVICES
    tags = {t for dev in doc["imager"]["devices"] for t in dev["tags"]}
    assert DEVICES <= tags


def _fill(tmp_path: Path, payload: bytes, *extra: str) -> tuple[Path, dict]:
    img = tmp_path / "homeframe-pi-arm64.img.xz"
    img.write_bytes(lzma.compress(payload, format=lzma.FORMAT_XZ))
    out = tmp_path / "os_list_homeframe.json"
    subprocess.run(
        [sys.executable, "-I", str(FILL), "--template", str(TEMPLATE), "--image", str(img),
         "--base-url", "https://example.invalid/releases/download/v9.9.9/",
         "--release-date", "2026-01-02", "--out", str(out), *extra],
        check=True,
    )
    return img, json.loads(out.read_text())


def test_fill_writes_sizes_hashes_and_urls(tmp_path: Path) -> None:
    payload = os.urandom(4096) * 3
    img, doc = _fill(tmp_path, payload)
    entry = _entry(doc)
    raw = img.read_bytes()
    assert entry["url"] == "https://example.invalid/releases/download/v9.9.9/homeframe-pi-arm64.img.xz"
    assert entry["icon"] == "https://example.invalid/releases/download/v9.9.9/homeframe-icon.svg"
    assert entry["extract_size"] == len(payload)
    assert entry["extract_sha256"] == hashlib.sha256(payload).hexdigest()
    assert entry["image_download_size"] == len(raw)
    assert entry["image_download_sha256"] == hashlib.sha256(raw).hexdigest()
    assert entry["release_date"] == "2026-01-02"
    # The manifest Imager opens on a double-click is the same list.
    manifest = tmp_path / "homeframe.rpi-imager-manifest"
    assert json.loads(manifest.read_text()) == doc
    assert not re.search(r"REPLACE_|@@", json.dumps(doc))
    sublist = json.loads((tmp_path / "os_sublist_homeframe.json").read_text())
    assert sublist == {"os_list": doc["os_list"]}


def test_fill_sets_the_website_or_leaves_out_a_placeholder(tmp_path: Path) -> None:
    _, doc = _fill(tmp_path, b"x" * 100, "--website", "https://example.invalid/docs/")
    assert _entry(doc)["website"] == "https://example.invalid/docs/"
    # The template's placeholder never reaches a list: Raspberry Pi's form asks
    # for the website, and a dead one is worse than none.
    _, doc = _fill(tmp_path, b"x" * 100, "--website", "https://" + "replace_" + "owner.github.io/x/")
    assert "website" not in _entry(doc)


def test_template_has_no_filled_values_committed() -> None:
    entry = _entry(json.loads(TEMPLATE.read_text()))
    assert entry["extract_size"] == 0 and entry["image_download_size"] == 0


def test_build_is_the_committed_tree() -> None:
    build = (PI / "build.sh").read_text()
    # git archive of the commit (as image/pc/build.sh), not a copy of the work tree.
    assert 'archive --format=tar "$COMMIT" agent' in build
    assert 'archive --format=tar "$COMMIT" image/pi/stage-homeframe' in build
    assert "cp -a" not in build and "ls-files" not in build
    assert "status --porcelain --untracked-files=no" in build
    assert 'HOMEFRAME_ALLOW_DIRTY:-0}" != "1"' in build
    assert 'export HOMEFRAME_COMMIT="$COMMIT"' in build
    assert 'echo "commit=${HOMEFRAME_COMMIT:-unknown}"' in CHECKS.read_text()


def test_build_signing_key_file_removed_on_any_exit() -> None:
    build = (PI / "build.sh").read_text()
    made = build.index('tmp_key="$(umask 077 && mktemp)"')
    trap = build.index("trap 'rm -f \"$tmp_key\"' EXIT")
    written = build.index('> "$tmp_key"')
    assert made < trap < written


def _awk_program(text: str, marker: str) -> str:
    """The single-quoted awk program on the line that contains marker."""
    for line in text.splitlines():
        if marker in line and "awk '" in line:
            return line.split("awk '", 1)[1].rsplit("'", 1)[0]
    raise AssertionError(f"no awk program with {marker!r}")


@pytest.mark.skipif(not shutil.which("awk"), reason="needs awk")
@pytest.mark.parametrize(
    ("line", "flagged"),
    [
        ('device_token = "CHANGE-ME"', False),  # the example config, in pair mode
        ('device_token = ""', False),
        ('device_token="CHANGE-ME"  # set by the admin', False),
        ('# device_token = "real"', False),
        ('device_token = "Zk3-real_token"', True),
        ('  device_token = "CHANGE-ME-2"', True),
        ("device_token = 'single'", True),
    ],
)
def test_checks_token_placeholder_allowed_real_token_fails(tmp_path: Path, line: str, flagged: bool) -> None:
    prog = _awk_program(CHECKS.read_text(), "device_token")
    toml = tmp_path / "hadash-agent.toml"
    toml.write_text(f'[server]\nurl = ""\npair = true\n{line}\n')
    found = subprocess.run(["awk", prog, str(toml)], check=False).returncode == 0
    assert found is flagged


def test_example_config_placeholder_is_what_checks_allow() -> None:
    example = (ROOT / "agent" / "hadash-agent.example.toml").read_text()
    assert re.search(r'^device_token = "CHANGE-ME"$', example, re.M)


def test_checks_cover_the_image_promises() -> None:
    text = CHECKS.read_text()
    for needle in [
        '[ -f "$R/etc/hadash-agent/discover" ]',
        "sockets.target.wants/ssh.socket",
        "multi-user.target.wants/ssh.service",
        "-name authorized_keys -o -name authorized_keys2",
        "/var/lib/hadash-agent/paired.json",
        "/var/lib/hadash-agent/server.json",
        "discovery_secret",
        "fs_label:[[:space:]]*null",
        "cloud-init.target.wants/homeframe-seed-cleanup.service",
        "/etc/cloud/cloud-init.disabled",
        "fmask=0077",
        "dmask=0077",
        "userconfig.service",
        "piwiz.desktop",
        '$1 == "pi" && $2 ~ /^[!*]+$/',
    ]:
        assert needle in text, needle


def test_the_first_start_leaves_out_what_can_wait(tmp_path: Path) -> None:
    """#257: no trim of the whole card in the middle of the first start (the
    weekly timer does it), and no "after an update" jobs for what the build
    did; the checks hold the image to both."""
    run = (FIRST_BOOT / "00-run.sh").read_text()
    dropin = FIRST_BOOT / "files" / "fstrim-10-homeframe-first-boot.conf"
    lines = [line for line in dropin.read_text().splitlines() if line and not line.startswith("#")]
    assert lines == ["[Unit]", "ConditionFirstBoot=no"]
    assert f"fstrim.service.d/{dropin.name.removeprefix('fstrim-')}" in run
    # The stamps: only after the work is seen to be done, and in the form
    # systemd reads (seconds first, then TIMESTAMP_NSEC).
    stamps = run[run.index("systemd-sysusers\n"):]
    for needle in ("test -s /etc/ld.so.cache", "test -s /var/lib/systemd/catalog/database",
                   "for dir in etc var; do", '"${ROOTFS_DIR}/${dir}/.updated"', "TIMESTAMP_NSEC=%s"):
        assert needle in stamps, needle
    # ...as the build writes them: /usr's own time in nanoseconds, one stamp
    # each, not older than /usr.
    (tmp_path / "usr").mkdir()
    for name in ("etc", "var"):
        (tmp_path / name).mkdir()
    tail = run[run.index('usr_ns="$(stat'):]
    subprocess.run(["bash", "-euc", tail], env={**os.environ, "ROOTFS_DIR": str(tmp_path)}, check=True)
    usr = (tmp_path / "usr").stat()
    for name in ("etc", "var"):
        stamp = tmp_path / name / ".updated"
        assert stamp.read_text().splitlines()[1] == f"TIMESTAMP_NSEC={usr.st_mtime_ns}"
        assert stamp.stat().st_mtime >= usr.st_mtime and stamp.stat().st_mode & 0o777 == 0o644
    checks = CHECKS.read_text()
    for needle in ("fstrim.service.d/10-homeframe-first-boot.conf", "timers.target.wants/fstrim.timer",
                   '"$R/$dir/.updated"', 'readlink "$R/etc/systemd/system/getty@tty1.service"'):
        assert needle in checks, needle
    # Still made on the screen, at its first start: nothing here turns off
    # the host keys, the filesystem's growth or cloud-init (Imager's settings).
    for stage in sorted(STAGE.rglob("*.sh")):
        text = stage.read_text()
        for unit in ("regenerate_ssh_host_keys", "rpi-resize", "systemd-growfs"):
            assert unit not in text, (stage, unit)


def test_checks_cover_the_first_start_on_a_touch_panel() -> None:
    """A Pi with a DSI touchscreen and no keyboard: the display overlay stays
    automatic, and the screen's own Wi-Fi setup has what it needs."""
    text = CHECKS.read_text()
    for needle in [
        "^display_auto_detect=1",
        "^dtoverlay=vc4-kms-v3d",
        "multi-user.target.wants/hadash-wifi.path",
        "timers.target.wants/hadash-wifi-keeper.timer",
        "wifi.powersave = 2",
        "/usr/bin/nmcli",
        "/usr/sbin/iw",
        "-/etc/modprobe.d",
        "HADASH_PANEL_URL=file:///usr/lib/hadash-kiosk/starting.html",
        '[ -s "$R/usr/lib/hadash-kiosk/starting.html" ]',
        "HADASH_PANEL_URL=about:blank",
    ]:
        assert needle in text, needle
    # What the checks look for is what the agent ships.
    helper = (ROOT / "agent" / "systemd" / "hadash-helper").read_text()
    assert re.search(r'radio.*==.*"on"', helper)
    assert "wifi.powersave = 2" in (ROOT / "agent" / "systemd" / "90-hadash-wifi-powersave.conf").read_text()
    assert "-/etc/modprobe.d" in (ROOT / "agent" / "systemd" / "hadash-wifi.service").read_text()
    assert '_cmd("IW", "iw")' in helper
    # Nothing in our stage turns the automatic display overlay off.
    for script in STAGE.rglob("*.sh"):
        assert "display_auto_detect=0" not in script.read_text(), script


def test_the_browser_starts_on_a_dark_page_not_a_white_one() -> None:
    """Between the splash and the first screen the browser shows its start
    page: "Starting" on the setup screens' dark ground. One mechanism: the
    installer's page (agent/kiosk/starting.html), named by install.sh --pair;
    the stage writes no address of its own, and the checks take nothing else."""
    install = (ROOT / "agent" / "install.sh").read_text()
    assert 'PANEL_URL="file:///usr/lib/hadash-kiosk/starting.html"' in install
    assert "install.sh --image --pair" in (STAGE / "00-agent" / "00-run.sh").read_text()
    page = (ROOT / "agent" / "kiosk" / "starting.html").read_text()
    assert "background:#0b0e13" in page and "Starting" in page
    assert "--bg: #0b0e13" in (ROOT / "agent" / "hadash_agent" / "setup.html").read_text()
    # No second starting page in the stage.
    assert not (STAGE / "02-splash" / "files" / "starting-url").exists()
    for script in STAGE.rglob("*.sh"):
        text = script.read_text()
        assert "data:text/html" not in text, script
        assert "HADASH_PANEL_URL=" not in text or script == CHECKS, script
    checks = CHECKS.read_text()
    assert "HADASH_PANEL_URL=data:" not in checks
    # The check is on the exact line and fails the build otherwise, and a
    # white start stays refused.
    wanted = "grep -qx 'HADASH_PANEL_URL=file:///usr/lib/hadash-kiosk/starting.html' \"$R/etc/hadash-kiosk.env\" || bad"
    assert wanted in checks
    assert "grep -qx 'HADASH_PANEL_URL=about:blank' \"$R/etc/hadash-kiosk.env\" && bad" in checks
    assert "background:#0b0e13" in checks


def test_cloud_init_reads_the_boot_partition_only() -> None:
    cfg = (FIRST_BOOT / "files" / "99_zz-homeframe.cfg").read_text()
    # After Raspberry Pi's 99_raspberry-pi.cfg, so it wins.
    assert "99_zz-homeframe.cfg" > "99_raspberry-pi.cfg"
    body = [ln for ln in cfg.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    assert body == [
        "datasource:",
        "  NoCloud:",
        "    seedfrom: file:///boot/firmware",
        "    fs_label: null",
    ]
    run = (FIRST_BOOT / "00-run.sh").read_text()
    assert "/etc/cloud/cloud.cfg.d/99_zz-homeframe.cfg" in run
    assert "systemctl enable homeframe-seed-cleanup.service" in run
    unit = (FIRST_BOOT / "files" / "homeframe-seed-cleanup.service").read_text()
    assert "After=cloud-final.service" in unit
    assert "ConditionPathExists=!/etc/cloud/cloud-init.disabled" in unit
    assert "RequiresMountsFor=/boot/firmware" in unit
    # cloud-final.service is After=multi-user.target: wanted by that target
    # this unit would be an ordering cycle.
    assert "WantedBy=cloud-init.target" in unit
    assert "multi-user" not in unit.split("[Unit]", 1)[1]
    assert not re.search(r"^After=.*cloud-init\.target", unit, re.M)


@pytest.mark.skipif(not shutil.which("awk"), reason="needs awk")
def test_boot_partition_mounted_root_only(tmp_path: Path) -> None:
    prog = _awk_program((FIRST_BOOT / "00-run.sh").read_text(), "fmask")
    # pi-gen's fstab (stage1/01-sys-tweaks/files/fstab), before export-image.
    fstab = (
        "proc            /proc           proc    defaults          0       0\n"
        "BOOTDEV  /boot/firmware  vfat    defaults          0       2\n"
        "ROOTDEV  /               ext4    defaults,noatime  0       1\n"
    )
    once = subprocess.run(["awk", prog], input=fstab, capture_output=True, text=True, check=True).stdout
    twice = subprocess.run(["awk", prog], input=once, capture_output=True, text=True, check=True).stdout
    assert once == twice
    rows = [ln.split() for ln in once.splitlines()]
    assert rows[1] == ["BOOTDEV", "/boot/firmware", "vfat", "defaults,fmask=0077,dmask=0077", "0", "2"]
    assert once.splitlines()[0] == fstab.splitlines()[0]
    assert once.splitlines()[2] == fstab.splitlines()[2]


IMAGER_USER_DATA = """#cloud-config
hostname: kitchen
users:
- name: someone
  passwd: $5$abc$notarealhash
"""
IMAGER_NETWORK = """network:
  version: 2
  wifis:
    renderer: NetworkManager
    wlan0:
      access-points:
        "Home":
          password: "not-a-real-psk"
"""


def _seed_root(tmp_path: Path, network: str, cloud_rc: int, nm_types: str) -> tuple[Path, dict]:
    root = tmp_path / "root"
    fw = root / "boot" / "firmware"
    fw.mkdir(parents=True)
    (fw / "user-data").write_text(IMAGER_USER_DATA)
    (fw / "network-config").write_text(network)
    (fw / "meta-data").write_text("instance_id: rpios-image\n")
    (fw / "userconf.txt").write_text("someone:$5$x\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "cloud-init").write_text(f"#!/bin/sh\nexit {cloud_rc}\n")
    (bin_dir / "nmcli").write_text(f"#!/bin/sh\nprintf '%s' '{nm_types}'\n")
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)
    env = {**os.environ, "HADASH_ROOT": str(root), "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    return root, env


def _secrets_left(root: Path) -> bool:
    fw = root / "boot" / "firmware"
    return "notarealhash" in (fw / "user-data").read_text() or "not-a-real-psk" in (fw / "network-config").read_text()


@pytest.mark.skipif(not shutil.which("timeout"), reason="needs coreutils timeout")
@pytest.mark.parametrize(
    ("network", "cloud_rc", "nm_types", "cleaned"),
    [
        (IMAGER_NETWORK, 0, "802-11-wireless\nloopback\n", True),
        (IMAGER_NETWORK, 2, "802-11-wireless\n", True),   # done, recoverable errors
        (IMAGER_NETWORK, 1, "802-11-wireless\n", False),  # cloud-init failed: retry
        (IMAGER_NETWORK, 0, "802-3-ethernet\n", False),   # Wi-Fi not NetworkManager's yet
        ("# no network from Imager\n#  wifis:\n", 0, "", True),
    ],
)
def test_seed_cleanup(tmp_path: Path, network: str, cloud_rc: int, nm_types: str, cleaned: bool) -> None:
    root, env = _seed_root(tmp_path, network, cloud_rc, nm_types)
    subprocess.run([str(SEED_CLEANUP)], env=env, check=True, capture_output=True)
    disabled = root / "etc" / "cloud" / "cloud-init.disabled"
    fw = root / "boot" / "firmware"
    if cleaned:
        assert disabled.is_file()
        assert not _secrets_left(root)
        assert (fw / "user-data").read_text().startswith("#cloud-config\n")
        assert not (fw / "userconf.txt").exists()
        assert (fw / "meta-data").read_text() == "instance_id: rpios-image\n"
    else:
        assert not disabled.exists()
        assert (fw / "user-data").read_text() == IMAGER_USER_DATA
        assert (fw / "network-config").read_text() == network


@pytest.mark.skipif(not shutil.which("timeout"), reason="needs coreutils timeout")
def test_seed_cleanup_runs_once(tmp_path: Path) -> None:
    root, env = _seed_root(tmp_path, IMAGER_NETWORK, 0, "802-11-wireless\n")
    (root / "etc" / "cloud").mkdir(parents=True)
    (root / "etc" / "cloud" / "cloud-init.disabled").write_text("")
    subprocess.run([str(SEED_CLEANUP)], env=env, check=True, capture_output=True)
    assert _secrets_left(root), "already disabled: nothing is touched"


def test_install_image_mode_is_offline() -> None:
    install = (ROOT / "agent" / "install.sh").read_text()
    start = install.index('echo "==> agent"')
    block = install[start:install.index("# The version the admin's Updates table", start)]
    image, other = block.split("\nelse\n", 1)
    assert 'if [[ "$IMAGE" -eq 1 ]]; then' in image
    assert "--upgrade pip" not in image
    assert "--no-index --no-build-isolation" in image
    assert "--no-index --no-deps" in image
    assert "python3-setuptools" in image and '"${APT[@]}" install' in image
    # Not image mode: unchanged.
    assert '"$PREFIX/venv/bin/pip" install --quiet --upgrade pip' in other
    assert '"$PREFIX/venv/bin/pip" install --quiet "$SOURCE_DIR"' in other
    # --no-index works only while the agent has no runtime dependencies.
    pyproject = (ROOT / "agent" / "pyproject.toml").read_text()
    assert re.search(r"^dependencies = \[\]$", pyproject, re.M)


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")
def test_sign_refuses_a_release_without_key_and_signs_with_one(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "x.img").write_bytes(b"image")
    subprocess.run("sha256sum x.img > x.img.sha256", shell=True, cwd=out, check=True)
    base = {k: v for k, v in os.environ.items() if k != "HOMEFRAME_IMAGE_SIGNING_KEY"}
    base.update(FILE="x.img", OUT=str(out), RUNNER_TEMP=str(tmp_path))
    no_key = subprocess.run([str(SIGN)], env={**base, "TAG": "v1.2.3"}, capture_output=True, check=False)
    assert no_key.returncode != 0
    assert not (out / "x.img.sig").exists()
    # Without a tag (an artifact-only run) it stays unsigned and succeeds.
    subprocess.run([str(SIGN)], env=base, capture_output=True, check=True)
    key = tmp_path / "k.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(key)], check=True, capture_output=True)
    keydir = tmp_path / "keys"
    keydir.mkdir()
    env = {**base, "TAG": "v1.2.3", "HOMEFRAME_IMAGE_SIGNING_KEY": key.read_text(), "RUNNER_TEMP": str(keydir)}
    subprocess.run([str(SIGN)], env=env, capture_output=True, check=True)
    pub = out / "homeframe-images.pub.pem"
    assert "PUBLIC KEY" in pub.read_text() and "PRIVATE" not in pub.read_text()
    subprocess.run(
        ["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", str(pub), "-rawin",
         "-in", str(out / "x.img.sha256"), "-sigfile", str(out / "x.img.sig")],
        check=True, capture_output=True,
    )
    assert list(keydir.iterdir()) == [], "the temporary key file is removed"


def _jobs(text: str) -> dict[str, str]:
    """Top-level jobs of a workflow, as text, keyed by id (no YAML parser here)."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


@pytest.mark.parametrize("name", ["images.yml", "release.yml"])
def test_workflow_actions_pinned_and_read_only(name: str) -> None:
    text = (WORKFLOWS / name).read_text()
    uses = re.findall(r"uses:\s*(\S+)(.*)$", text, re.M)
    assert uses
    for ref, rest in uses:
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref), f"{ref} is not pinned by commit"
        assert re.fullmatch(r"\s*# v\d+\.\d+\.\d+", rest), f"{ref} has no version comment"
    assert re.search(r"^permissions:\n  contents: read\n(?!  \w)", text, re.M)
    checkouts = text.count("uses: actions/checkout@")
    assert text.count("persist-credentials: false") == checkouts


def test_images_workflow_only_attach_writes_and_signs_separately() -> None:
    text = (WORKFLOWS / "images.yml").read_text()
    jobs = _jobs(text)
    assert set(jobs) == {"pi-image", "pc-image", "attach"}
    for job, body in jobs.items():
        writes = "contents: write" in body
        assert writes == (job == "attach"), job
    for job in ("pi-image", "pc-image"):
        body = jobs[job]
        # The tag's commit, checked.
        assert "format('refs/tags/{0}', env.TAG)" in body
        assert 'git rev-parse --verify "refs/tags/$TAG^{commit}"' in body
        # The key only in the Sign step, after the build; never in Build.
        steps = re.split(r"\n      - ", body)
        build = next(s for s in steps if s.startswith("name: Build"))
        sign_i = next(i for i, s in enumerate(steps) if s.startswith("name: Sign"))
        assert steps.index(build) < sign_i
        assert "SIGNING_KEY" not in build
        assert "image/sign.sh" in steps[sign_i]
        assert "homeframe-images.pub.pem" in body
    attach = jobs["attach"]
    assert "fail_on_unmatched_files: true" in attach
    assert "out/homeframe-images.pub.pem" in attach
    assert "openssl pkeyutl -verify" in attach


def test_release_workflow_job_permissions() -> None:
    jobs = _jobs((WORKFLOWS / "release.yml").read_text())
    assert "packages: write" in jobs["image"]
    assert "contents: write" in jobs["publish"]
    for job in ("preflight", "tv-app", "image"):
        assert "contents: write" not in jobs[job], job


def test_each_install_image_lists_its_packages_for_the_release() -> None:
    """docs/SOURCE-OFFER.md: every image's packages and versions beside it."""
    checks = (ROOT / "image/pi/stage-homeframe/99-checks/00-run.sh").read_text()
    assert 'cp "${STAGE_WORK_DIR}/packages-homeframe.txt" "${DEPLOY_DIR}/pi-arm64-packages.txt"' in checks
    assert "pi-arm64-packages.txt" in (ROOT / "image/pi/build.sh").read_text()
    # The text installer: the installer's own packages and the ISO's pool.
    text = (ROOT / "image/pc/build.sh").read_text()
    assert "var/lib/dpkg/status" in text and "-find /pool" in text
    assert "MANIFEST=pc-amd64-text-packages.txt" in text and '"/out/$MANIFEST"' in text
    # The setup stick: read from the system itself (image/tests/test_pc_live.py).
    stick = (ROOT / "image/pc/build-live.sh").read_text()
    assert "homeframe-pc-amd64.iso) MANIFEST=pc-amd64-packages.txt" in stick
    jobs = _jobs((WORKFLOWS / "images.yml").read_text())
    assert "out/pi-arm64-packages.txt" in jobs["pi-image"]
    lists = ("out/pc-amd64-packages.txt", "out/pc-amd64-text-packages.txt")
    for name in lists:
        assert name in jobs["pc-image"]
    for name in ("out/pi-arm64-packages.txt", *lists):
        assert name in jobs["attach"]


def test_the_mini_pc_image_is_the_setup_stick_and_the_text_installer_its_fallback() -> None:
    """One job builds both: every existing link (homeframe-pc-amd64.iso) gets the
    setup stick, and the Debian-installer image keeps a name of its own."""
    assert 'NAME="${NAME:-homeframe-pc-amd64.iso}"' in (ROOT / "image/pc/build-live.sh").read_text()
    assert 'NAME="${NAME:-homeframe-pc-amd64-text.iso}"' in (ROOT / "image/pc/build.sh").read_text()
    jobs = _jobs((WORKFLOWS / "images.yml").read_text())
    steps = re.split(r"\n      - ", jobs["pc-image"])
    stick = next(s for s in steps if s.startswith("name: Build\n"))
    fallback = next(s for s in steps if s.startswith("name: Build the text installer\n"))
    assert "image/pc/build-live.sh" in stick and "NAME: homeframe-pc-amd64.iso\n" in stick
    assert "image/pc/build.sh" in fallback and "NAME: homeframe-pc-amd64-text.iso\n" in fallback
    # A release: no root shell, nothing on the kernel line, the pinned day.
    assert 'HF_TEST: "0"' in stick and 'HF_EXTRA: ""' in stick and 'HF_SNAPSHOT: ""' in stick
    assert 'HF_EXTRA: ""' in fallback and "SIGNING_KEY" not in fallback
    # Both are signed by the one script, checked and attached, with their sums.
    sign = next(s for s in steps if s.startswith("name: Sign"))
    assert "for file in homeframe-pc-amd64.iso homeframe-pc-amd64-text.iso; do" in sign
    assert 'FILE="$file" image/sign.sh' in sign
    attach = jobs["attach"]
    assert "homeframe-pc-amd64.iso homeframe-pc-amd64-text.iso; do" in attach
    for iso in ("homeframe-pc-amd64.iso", "homeframe-pc-amd64-text.iso"):
        for end in ("", ".sha256", ".sig"):
            assert f"out/{iso}{end}\n" in jobs["pc-image"], iso + end
            assert f"out/{iso}{end}\n" in attach, iso + end
