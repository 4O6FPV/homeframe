# Source code for the open-source software in our images

Homeframe's own code is in this repository. The images we publish also carry
other people's open-source software, unmodified:

- the **server, add-on and demo container images** are built on Debian (the
  `python:3.13-slim` base) and include Debian packages such as `bash`,
  `coreutils`, the GNU C library, `ffmpeg` and `adb`;
- the optional **updater helper image** is built on Alpine Linux (the
  `python:3.13-alpine` base) and includes Alpine packages such as BusyBox,
  `apk-tools`, musl and the Docker command-line tools, plus cosign;
- the **Raspberry Pi image** is Raspberry Pi OS Lite (built with pi-gen), with
  the Linux kernel and a whole operating system around Homeframe's screen
  software;
- the **mini PC image** (the setup stick, `homeframe-pc-amd64.iso`) is a
  complete Debian 13 system, the one it copies to the PC's disk: the Linux
  kernel, GRUB and Debian's signed shim, Plymouth, NetworkManager, Mesa,
  Chromium and the rest of a small Debian, plus Debian's `non-free-firmware`
  packages for graphics, Wi-Fi, Bluetooth and sound and the processor
  microcode, which are redistributed unmodified under their own licenses
  (each package's `copyright` file is in the image under `/usr/share/doc`);
- the **mini PC text installer** (`homeframe-pc-amd64-text.iso`) is Debian's
  own installer image with our settings added.

Some of these programs are under the GNU General Public License (GPL), the
GNU Lesser General Public License (LGPL) or similar licenses, which give you
the right to their source code.

## Where the source is

Every release lists, beside each image, **exactly which packages and versions
it contains** (`*-packages.txt`, one `name version` per line, read from the
image itself with `dpkg-query`, or Alpine's package database for the updater
helper; for the mini PC text installer, the installer's own
packages and the ISO's package pool: what it downloads while it installs comes
from Debian directly). The files are `server-`, `addon-`, `demo-` and `updater-<arch>-packages.txt`
for the container images, `pi-arm64-packages.txt` for the Raspberry Pi image,
`pc-amd64-packages.txt` for the mini PC image (every package of the system on
the setup stick, and the two live-boot packages whose scripts are in its
start-up image) and `pc-amd64-text-packages.txt` for the mini PC text
installer. The mini PC image is built from one day of Debian's archive
(`image/pc/live/snapshot` in the release's source), so
<https://snapshot.debian.org> at that day holds exactly those versions. The source for each of those versions is
published by the projects we take them from, and stays available:

| Image | Source for the listed versions |
| --- | --- |
| Server, add-on and demo images | Debian: <https://sources.debian.org> and, for any past version, <https://snapshot.debian.org> (`apt-get source <package>=<version>`) |
| Updater helper image | Alpine: each package's build recipe (its upstream source and Alpine's patches) at <https://gitlab.alpinelinux.org/alpine/aports>, on the branch of the Alpine release the image names; CPython at <https://www.python.org/downloads/source/>; cosign at <https://github.com/sigstore/cosign> (the listed tag) |
| Raspberry Pi image | Raspberry Pi OS: <https://archive.raspberrypi.com/debian/> (`deb-src`), Debian as above, the Linux kernel at <https://github.com/raspberrypi/linux>, and pi-gen at <https://github.com/RPi-Distro/pi-gen> |
| Mini PC image (the setup stick) | Debian, as above (the `main` and `non-free-firmware` components); firmware and microcode packages that have no source are listed in the package list, with their licenses in the image |
| Mini PC text installer | Debian, as above, including the installer at <https://salsa.debian.org/installer-team> |

## Written offer

For at least three years after we last distribute a given image, we will give
anyone who asks a complete machine-readable copy of the source code of the
GPL- and LGPL-licensed software in it, matching the versions listed for that
image, for no more than our cost of physically performing the distribution.

To ask, open an issue at
<https://github.com/homeframe/homeframe/issues> titled **"Source
request"**, naming the release and the image. If you would rather not ask in
public, use the repository's private security report form instead
(SECURITY.md) and say it is a source request.

This offer is valid for anyone who received one of our images, in line with
section 3(b) of the GNU GPL version 2 and section 6(b) of version 3.

## License texts

The license of each package is in the image itself, in
`/usr/share/doc/<package>/copyright` (the images keep that folder for this
reason; in the Alpine-based updater image, each package's license is named in
its package database, `apk info -a <package>`), and THIRD_PARTY_NOTICES.md lists everything else Homeframe ships.
