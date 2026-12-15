"""Make the MeteoAlarm warning regions Homeframe finds the house's region in.

    python3 scripts/make_meteoalarm_regions.py MeteoAlarm_Geocodes_<date>.json [OUT]

MeteoAlarm's feeds name most warning areas by an EMMA_ID code with no shape
(standalone/eu_alerts.py). MeteoAlarm publishes the shapes of those codes,
one GeoJSON file per release, at
https://gitlab.com/meteoalarm-pm-group/documents (about 30 MB). This keeps
only what finding a point needs: each region's code, name and outer rings,
simplified to about a kilometer (0.01 degree) and rounded to 0.001 degree,
written as gzip-compressed JSON (about 250 KB). Holes are left out: a city
inside its county is found as the smaller of the two.

Deterministic: the same input makes the same file. Standard library only.
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

TOLERANCE = 0.01
SCALE = 1000
OUT = Path(__file__).resolve().parent.parent / (
    "backend/homeframe/standalone/meteoalarm_regions.json.gz"
)


def _simplify(points: list[list[float]], tolerance: float) -> list[list[float]]:
    """Douglas-Peucker, without recursion (a coastline has many thousand points)."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        ax, ay = points[first]
        bx, by = points[last]
        dx, dy = bx - ax, by - ay
        length = (dx * dx + dy * dy) ** 0.5
        best, index = -1.0, first
        for i in range(first + 1, last):
            px, py = points[i]
            if length:
                distance = abs(dy * px - dx * py + bx * ay - by * ax) / length
            else:
                distance = ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
            if distance > best:
                best, index = distance, i
        if best > tolerance:
            keep[index] = True
            stack += [(first, index), (index, last)]
    return [point for point, kept in zip(points, keep, strict=True) if kept]


def _area(ring: list[list[float]]) -> float:
    return abs(sum(
        ring[i][0] * ring[i - 1][1] - ring[i - 1][0] * ring[i][1] for i in range(len(ring))
    )) / 2


def regions(source: dict) -> list[list]:
    out = []
    for feature in source["features"]:
        about, shape = feature["properties"], feature["geometry"]
        polygons = (
            shape["coordinates"] if shape["type"] == "MultiPolygon" else [shape["coordinates"]]
        )
        rings = []
        for polygon in polygons:
            outer = _simplify(polygon[0], TOLERANCE)
            if len(outer) >= 4 and _area(outer) > TOLERANCE * TOLERANCE:
                rings.append([round(c * SCALE) for point in outer[:-1] for c in point[:2]])
        if not rings:
            # Too small to keep its shape: a box of about a kilometer around it.
            points = [point for polygon in polygons for point in polygon[0]]
            x = round(sum(p[0] for p in points) / len(points) * SCALE)
            y = round(sum(p[1] for p in points) / len(points) * SCALE)
            rings = [[x - 5, y - 5, x + 5, y - 5, x + 5, y + 5, x - 5, y + 5]]
        out.append([about["code"], about["name"], rings])
    return sorted(out)


def main() -> None:
    source = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else OUT
    made = {
        "source": f"MeteoAlarm, {source.name} (CC BY 4.0), simplified",
        "scale": SCALE,
        "regions": regions(json.loads(source.read_text(encoding="utf-8"))),
    }
    data = json.dumps(made, ensure_ascii=False, separators=(",", ":")).encode()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(gzip.compress(data, compresslevel=9, mtime=0))
    print(f"{out}: {len(made['regions'])} regions, {out.stat().st_size} bytes")


if __name__ == "__main__":
    main()
