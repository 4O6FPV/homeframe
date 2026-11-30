"""One-off: move the stored profiles and boards onto the design-language column
ladder (DESIGN-LANGUAGE.md, decided 2026-07-29).

Wall boards were authored on a 24-column grid; the ladder says 8. Widths, x
positions and minimum widths scale by new/old and round to nearest, floor 1 —
coarser is the point, every seam lands on an eighth. The desk's 12-column
profile is the recorded exception and only gains its band cap.

Runs inside the backend container against /data/store, with the backend about
to be restarted (the store is cached in memory). Backs up first.
"""

import json
import pathlib
import shutil

STORE = pathlib.Path("/data/store")
BACKUP = pathlib.Path("/data/store-pre-ladder.bak")

# profile id -> (new columns or None to keep, max_band)
LADDER = {
    "pi-15in-1080p": (8, 3),
    "small-5in": (3, 1),
    "tv-35in-4k": (8, 3),
    "iphone": (3, 2),
    "ipad": (5, 2),
    "desk-7in-1080p": (None, 3),  # the recorded exception: keeps 12
}

if not BACKUP.exists():
    shutil.copytree(STORE, BACKUP)
    print(f"backed up store -> {BACKUP}")

old_columns = {}
for f in (STORE / "profiles").glob("*.json"):
    p = json.loads(f.read_text())
    new_cols, band = LADDER.get(p.get("id"), (None, None))
    old_columns[p["id"]] = p["grid"]["columns"]
    changed = []
    if new_cols and p["grid"]["columns"] != new_cols:
        p["grid"]["columns"] = new_cols
        changed.append(f"columns {old_columns[p['id']]}->{new_cols}")
    if band and p.get("max_band") != band:
        p["max_band"] = band
        changed.append(f"max_band={band}")
    if changed:
        f.write_text(json.dumps(p, indent=2))
        print(p["id"], ", ".join(changed))


def scale_widget(w, factor, columns):
    for key, floor in (("w", 1), ("min_w", 1)):
        if isinstance(w.get(key), (int, float)):
            w[key] = max(floor, round(w[key] * factor))
    if isinstance(w.get("x"), (int, float)):
        w["x"] = min(max(0, round(w["x"] * factor)), columns - 1)
    # A width that no longer fits from its x is the packer's problem on auto
    # pages; on fixed pages clamp so nothing hangs off the right edge.
    if isinstance(w.get("w"), (int, float)) and isinstance(w.get("x"), (int, float)):
        w["w"] = min(w["w"], columns - w["x"])
    if isinstance(w.get("min_w"), (int, float)) and isinstance(w.get("w"), (int, float)):
        w["min_w"] = min(w["min_w"], w["w"])


for directory in ("dashboards", "dashboards_published"):
    for f in (STORE / directory).glob("*.json"):
        doc = json.loads(f.read_text())
        body = doc.get("dashboard") or doc
        profile_id = body.get("profile_id")
        new_cols, _ = LADDER.get(profile_id, (None, None))
        if not new_cols:
            continue
        old = old_columns.get(profile_id)
        if not old or old == new_cols:
            continue
        factor = new_cols / old
        count = 0
        for page in body.get("pages") or []:
            for widget in page.get("widgets") or []:
                scale_widget(widget, factor, new_cols)
                count += 1
        f.write_text(json.dumps(doc, indent=2))
        print(f"{directory}/{f.stem}: scaled {count} widgets x{factor:.3f}")

print("done")
