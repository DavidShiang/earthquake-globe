#!/usr/bin/env python3
"""Convert data/earthquakes.csv into the compact gzipped payload the web GUI loads.

Output: web/data/earthquakes.json.gz

Layout (compact, arrays to keep the file small):
    meta: catalog statistics used by the UI
    rows: [timeMs, lat, lon, depthKm|null, mag, place, typeCode]

typeCode: 0 earthquake, 1 nuclear explosion, 2 other explosion,
          3 volcanic eruption (USGS `type`; anything else non-earthquake -> 2)
"""
from __future__ import annotations

import csv
import gzip
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG_CSV = ROOT / "data" / "earthquakes.csv"
OUT_GZ = ROOT / "web" / "data" / "earthquakes.json.gz"

TYPE_CODES = {
    "earthquake": 0,
    "nuclear explosion": 1,
    "explosion": 2,
    "volcanic eruption": 3,
}


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    if not CATALOG_CSV.exists():
        print(f"missing {CATALOG_CSV}; run scripts/fetch_usgs.py first", file=sys.stderr)
        return 1

    rows = []
    mags = []
    depths = []
    missing_depth = 0
    bad = 0
    type_counts: dict[str, int] = {}
    with CATALOG_CSV.open("r", encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            try:
                t_ms = int(r["time_ms"])
                lat = float(r["lat"])
                lon = float(r["lon"])
                mag = float(r["mag"])
            except (KeyError, TypeError, ValueError):
                bad += 1
                continue
            d_raw = (r.get("depth_km") or "").strip()
            if d_raw == "":
                depth = None
                missing_depth += 1
            else:
                try:
                    depth = round(float(d_raw), 1)
                except ValueError:
                    depth = None
                    missing_depth += 1
            place = (r.get("place") or "").replace('"', "'")
            raw_type = (r.get("type") or "").strip() or "earthquake"
            type_counts[raw_type] = type_counts.get(raw_type, 0) + 1
            if raw_type == "earthquake":
                code = 0
            else:
                code = TYPE_CODES.get(raw_type, 2)
            rows.append([t_ms, round(lat, 4), round(lon, 4), depth, round(mag, 2), place, code])
            mags.append(mag)
            if depth is not None:
                depths.append(depth)

    rows.sort(key=lambda x: x[0])
    meta = {
        "title": "USGS 全球地震目录",
        "source": "USGS FDSN Event Web Service (ComCat)",
        "minMag": 5.5,
        "fromMs": rows[0][0] if rows else None,
        "toMs": rows[-1][0] if rows else None,
        "count": len(rows),
        "withDepth": len(rows) - missing_depth,
        "maxMag": max(mags) if mags else None,
        "maxDepthKm": max(depths) if depths else None,
        "types": dict(sorted(type_counts.items())),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    payload = {"meta": meta, "rows": rows}

    OUT_GZ.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # Write to a temp file first so a crash never leaves a truncated payload behind.
    tmp_gz = OUT_GZ.with_name(OUT_GZ.name + ".tmp")
    with gzip.open(tmp_gz, "wb", compresslevel=9) as fh:
        fh.write(raw)
    tmp_gz.replace(OUT_GZ)

    print(f"rows written : {len(rows)} (skipped {bad})")
    print(f"by type      : " + ", ".join(f"{t}={n}" for t, n in sorted(type_counts.items())))
    print(f"no depth     : {missing_depth}")
    print(f"json         : {len(raw) / 1024 / 1024:.2f} MB raw")
    print(f"gzipped      : {OUT_GZ}  ({OUT_GZ.stat().st_size / 1024:.0f} KB)")
    print(f"meta         : {json.dumps(meta, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
