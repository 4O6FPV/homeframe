"""Frame decoding and contact sheets, through the ffmpeg binary (no Python imaging
library needed). Frames come back as raw RGB24 bytes at a small fixed size."""
import os
import shutil
import struct
import subprocess
import tempfile

FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/lato/Lato-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)


def ffmpeg():
    exe = shutil.which("ffmpeg")
    if not exe:
        raise SystemExit("uiqa: ffmpeg is required (apt install ffmpeg)")
    return exe


def _run(args, data=None):
    p = subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0 and b"Unrecognized option 'fps_mode'" in p.stderr:
        # ffmpeg before 5.1 (the Playwright image's): the same thing, by its old name.
        old = list(args)
        i = old.index("-fps_mode")
        old[i:i + 2] = ["-vsync", "0"]
        p = subprocess.run(old, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        raise RuntimeError(f"{os.path.basename(args[0])} failed: {p.stderr.decode(errors='replace')[-600:]}")
    return p.stdout


def _split(raw, w, h):
    n = w * h * 3
    return [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]


def _fit(w, h):
    return f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=area,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"


def _select(indices):
    return "select='" + "+".join(f"eq(n\\,{i})" for i in indices) + "'"


def _image_seq(paths, tmp):
    """image2 wants a contiguous numbered pattern: link the files into one."""
    ext = os.path.splitext(paths[0])[1].lower() or ".jpg"
    for k, p in enumerate(paths):
        dst = os.path.join(tmp, f"{k:06d}{ext}")
        try:
            os.symlink(os.path.abspath(p), dst)
        except OSError:
            shutil.copyfile(p, dst)
    return ["-f", "image2", "-start_number", "0", "-i", os.path.join(tmp, f"%06d{ext}")]


def decode(source, w, h, indices=None, letterbox=False):
    """source: a video path, or a list of image paths. Returns one RGB24 bytes object
    per frame (all frames, or only `indices`, in order)."""
    vf = [_select(indices)] if indices is not None else []
    vf.append(_fit(w, h) if letterbox else f"scale={w}:{h}:flags=area")
    with tempfile.TemporaryDirectory(prefix="uiqa-") as tmp:
        inp = _image_seq(source, tmp) if isinstance(source, (list, tuple)) else ["-i", source]
        script = os.path.join(tmp, "vf.txt")
        with open(script, "w") as f:
            f.write(",".join(vf))
        raw = _run([ffmpeg(), "-v", "error", "-nostdin", *inp, "-filter_script:v", script,
                    "-fps_mode", "passthrough", "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"])
    return _split(raw, w, h)


def video_pts(path):
    """Presentation time (s) of every video frame."""
    exe = shutil.which("ffprobe") or "ffprobe"
    out = _run([exe, "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=pts_time",
                "-of", "csv=p=0", path]).decode()
    return [float(x.split(",")[0]) for x in out.split() if x.strip() and x.strip() != "N/A"]


def android_frame_times(path):
    """Wall-clock times (ms since the epoch) of each frame of an Android `screenrecord`
    mp4, from the Winscope metadata track it writes (Android 12+): per frame the
    elapsed-realtime timestamp, plus the realtime-minus-elapsed offset. None when
    the track is missing (older Android) and the caller falls back to pts."""
    with tempfile.TemporaryDirectory(prefix="uiqa-") as tmp:
        for k in range(4):
            out = os.path.join(tmp, f"d{k}.bin")
            p = subprocess.run([ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", path, "-map", f"0:d:{k}",
                                "-c", "copy", "-f", "data", out], capture_output=True)
            if p.returncode != 0 or not os.path.exists(out):
                break
            blob = open(out, "rb").read()
            if blob.startswith(b"#VV1NSC0PET1ME2#"):
                _ver, offset, count = struct.unpack_from("<IqI", blob, 16)
                ts = struct.unpack_from(f"<{count}q", blob, 32)
                return [(t + offset) / 1e6 for t in ts]
    return None


def write_rgb_jpeg(rgb, w, h, path, vf=None, quality=4):
    with tempfile.TemporaryDirectory(prefix="uiqa-") as tmp:
        args = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                "-s", f"{w}x{h}", "-i", "-"]
        if vf:
            script = os.path.join(tmp, "vf.txt")
            with open(script, "w") as f:
                f.write(vf)
            args += ["-filter_script:v", script]
        args += ["-frames:v", "1", "-q:v", str(quality), path]
        _run(args, bytes(rgb))


def _font():
    for f in FONTS:
        if os.path.exists(f):
            return f
    return None


def _esc(text):
    keep = "".join(c if c.isalnum() or c in " +-#.=_/%()<>[]" else " " for c in str(text))
    return keep.replace("%", "\\%")


def contact_sheet(rows, path, tw=320, th=180):
    """rows: [{"title": str, "flagged": bool, "tiles": [{"rgb": bytes (tw*th*3),
    "caption": str, "flag": bool}]}]. Writes one JPEG: per row a title line, then
    the frames left to right, each captioned; flagged frames get a red border."""
    pad, title_h, cap_h = 6, 26, 22
    cols = max(4, max((len(r["tiles"]) for r in rows), default=1))  # room for the titles
    W = pad + cols * (tw + pad)
    row_h = title_h + th + cap_h + pad
    H = pad + len(rows) * row_h
    sheet = bytearray(b"\x1c\x1c\x20" * (W * H))
    texts = []
    red = b"\xe0\x30\x30"
    for r_i, row in enumerate(rows):
        y0 = pad + r_i * row_h
        texts.append((pad, y0 + 4, row["title"], "0xff6060" if row.get("flagged") else "white", 17))
        for c_i, tile in enumerate(row["tiles"]):
            x0 = pad + c_i * (tw + pad)
            ty = y0 + title_h
            src = tile["rgb"]
            for yy in range(th):
                o = ((ty + yy) * W + x0) * 3
                sheet[o:o + tw * 3] = src[yy * tw * 3:(yy + 1) * tw * 3]
            if tile.get("flag"):
                for b in range(3):
                    for xx in range(tw):
                        for yy in (b, th - 1 - b):
                            o = ((ty + yy) * W + x0 + xx) * 3
                            sheet[o:o + 3] = red
                    for yy in range(th):
                        for xx in (b, tw - 1 - b):
                            o = ((ty + yy) * W + x0 + xx) * 3
                            sheet[o:o + 3] = red
            texts.append((x0 + 2, ty + th + 3, tile["caption"], "0xff7070" if tile.get("flag") else "0xd0d0d0", 15))
    font = _font()
    vf = None
    if font and texts:
        vf = ",".join(f"drawtext=fontfile={font}:text='{_esc(t)}':x={x}:y={y}:fontsize={s}:fontcolor={c}"
                      for x, y, t, c, s in texts)
    write_rgb_jpeg(sheet, W, H, path, vf=vf)
    return path
