# The sound half of a mini PC wall screen, without one (#265, phase B): the
# audio packages the Homeframe PC image ships (image/pc/live/packages.txt:
# pipewire, pipewire-pulse, wireplumber, pulseaudio-utils, ffmpeg) and Debian's
# Chromium, on Debian 13. No sound card: a null sink stands in for the speaker.
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      pipewire pipewire-pulse wireplumber pulseaudio-utils ffmpeg \
      chromium xvfb xauth dbus dbus-user-session python3 procps ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 kiosk
USER kiosk
WORKDIR /lab
