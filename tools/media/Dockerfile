# The media recorder's image (tools/media/record.py, promo.py): Playwright's
# Chromium, ffmpeg with libx264, libwebp and AAC, and numpy for the music's beat.
# Built by scripts/media-record.sh.
FROM mcr.microsoft.com/playwright/python:v1.49.1-jammy
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir playwright==1.49.1 numpy==2.2.1
