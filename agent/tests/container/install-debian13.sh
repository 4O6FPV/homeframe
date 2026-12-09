#!/usr/bin/env bash
# install.sh on Debian 13 amd64, in a container (no real hardware, no systemd
# running): the image mode the PC installer and pi-gen use. Checks the file
# layout, the units it enables and the root-owned config and trust.
#
#   agent/tests/container/install-debian13.sh            # from the repo root
#
# Needs docker; downloads chromium and friends (~400 MB, kept in a volume).
set -euo pipefail
cd "$(dirname "$0")/../../.."
IMAGE="${DEBIAN_IMAGE:-debian:trixie}"
CPUS="${CI_CPUS:-3}"
docker volume create homeframe-ci-apt-trixie >/dev/null
exec docker run --rm --cpus="$CPUS" --cpu-shares=512 --platform linux/amd64 \
  -v "$PWD/agent:/src/agent:ro" -v homeframe-ci-apt-trixie:/var/cache/apt/archives \
  "$IMAGE" bash -euo pipefail -c '
    rm -f /etc/apt/apt.conf.d/docker-clean
    apt-get -o Acquire::ForceIPv4=true update -qq
    apt-get -o Acquire::ForceIPv4=true install -y -qq --no-install-recommends systemd udev python3 >/dev/null
    cp -a /src/agent /tmp/agent
    nice -n 10 bash /tmp/agent/install.sh --image --pair > /tmp/install.log 2>&1 || { tail -40 /tmp/install.log; exit 1; }
    fail=0
    check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
    st() { stat -c "%U:%G %a" "$1"; }
    W=/etc/systemd/system/multi-user.target.wants
    check "image mode said so"            "grep -q \"image ready\" /tmp/install.log"
    check "no live step ran"              "! grep -qiE \"Restarting in|Failed to connect to bus\" /tmp/install.log"
    check "agent venv and version"        "test -x /opt/hadash-agent/venv/bin/python && test -s /opt/hadash-agent/venv/VERSION"
    check "setup page shipped"            "ls /opt/hadash-agent/venv/lib/python3*/site-packages/hadash_agent/setup.html >/dev/null"
    check "config root:hadash 0640"       "[[ \"\$(st /etc/hadash-agent.toml)\" == \"root:hadash 640\" ]]"
    check "config discovers its server"   "grep -qx \"url = \\\"\\\"\" /etc/hadash-agent.toml && grep -qx \"pair = true\" /etc/hadash-agent.toml"
    check "trust dir root 0755"           "[[ \"\$(st /etc/hadash-agent)\" == \"root:root 755\" ]]"
    check "no key, no server baked in"    "test ! -e /etc/hadash-agent/update-key.pem && test ! -e /etc/hadash-agent/update.json"
    check "pin marker root 0644"          "[[ \"\$(st /etc/hadash-agent/discover)\" == \"root:root 644\" ]]"
    check "helper root 0755"              "[[ \"\$(st /usr/lib/hadash-agent/hadash-helper)\" == \"root:root 755\" ]]"
    check "update state root"             "[[ \"\$(st /var/lib/hadash-update)\" == \"root:root 755\" ]]"
    check "kiosk env hadash 0600"         "[[ \"\$(st /etc/hadash-kiosk.env)\" == \"hadash:hadash 600\" ]]"
    for u in hadash-agent.service hadash-kiosk.service hadash-update.path hadash-pin.path hadash-locate.path hadash-timezone.path \
             hadash-os-update.timer hadash-kiosk-restart.path hadash-screen-cycle.path seatd.service; do
      check "enabled $u" "test -L $W/$u || test -L /etc/systemd/system/timers.target.wants/$u"
    done
    check "update-recover enabled"        "find /etc/systemd/system -name hadash-update-recover.service -type l | grep -q ."
    check "kiosk under labwc"             "test -f /etc/systemd/system/hadash-kiosk.service.d/20-hadash-kiosk-labwc.conf"
    check "chromium cage labwc wlopm"     "dpkg -s chromium cage labwc wlopm seatd avahi-utils >/dev/null 2>&1"
    check "pc graphics (VA-API)"          "dpkg -s mesa-va-drivers intel-media-va-driver >/dev/null 2>&1"
    check "no Pi-only steps"              "! grep -qE \"Mesa .* -> |raspi-config|vcgencmd\" /tmp/install.log"
    check "every apt call over IPv4"      "! grep -nE \"(^|[^-])apt-get (install|update)\" /tmp/agent/install.sh /tmp/agent/lib/pc.sh | grep -v ForceIPv4 | grep -v APT= | grep -q ."
    check "kiosk uid rendered"            "grep -q \"RuntimeDirectory=user/\$(id -u hadash)\" /etc/systemd/system/hadash-kiosk.service"
    check "rotation tools"                "dpkg -s kanshi wlr-randr >/dev/null 2>&1"
    check "display dir hadash"            "[[ \"\$(st /var/lib/hadash-agent/display)\" == hadash:hadash* ]]"
    check "labwc copy for touch"          "cmp -s /etc/hadash-kiosk/labwc/rc.xml /var/lib/hadash-agent/display/labwc/rc.xml"
    check "kanshi drop-in"                "test -f /etc/systemd/system/hadash-kiosk.service.d/32-rotate-screen.conf"
    check "doctor installed and runs"     "hadash-doctor > /tmp/doctor.log 2>&1 && grep -q \"== What stands out ==\" /tmp/doctor.log"
    check "no desktop here: none replaced" "test ! -e /var/backups/hadash-desktop && test ! -e /usr/local/sbin/hadash-restore-desktop"
    check "no turn unless asked"          "test ! -e /var/lib/hadash-agent/display/kanshi"
    exit $fail
  '
