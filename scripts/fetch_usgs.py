#!/usr/bin/env python3
"""Download the global USGS earthquake catalog (M>=5.5, 1900 -> now).

The USGS FDSN event service caps a single response at 20,000 events, so the
query is split into time windows. Each window is cached as a raw CSV under
data/raw/. Re-running only fetches windows that are missing (or all with
--force). The merged, cleaned catalog is written to data/earthquakes.csv.
The USGS `type` column is preserved: natural earthquakes plus the few
non-earthquake events (nuclear explosions, other explosions, volcanic
eruptions) the frontend can optionally display.

Usage:
    python scripts/fetch_usgs.py                # fetch + merge
    python scripts/fetch_usgs.py --force        # ignore cache
    python scripts/fetch_usgs.py --min-mag 4.5  # different magnitude cutoff
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
CATALOG_CSV = ROOT / "data" / "earthquakes.csv"

API = "https://earthquake.usgs.gov/fdsnws/event/1/query"
PAGE_LIMIT = 20000  # USGS hard cap per request
CHUNK_YEARS = 5

# Columns kept from the USGS CSV response.
KEEP = ["time", "latitude", "longitude", "depth", "mag", "magType", "place", "id"]


def log(msg: str) -> None:
    print(msg, flush=True)


def fetch_window(start: str, end: str, min_mag: float, session: requests.Session,
                 dest: Path, force: bool) -> int:
    """Fetch one [start, end) window into dest. Returns number of data rows."""
    if dest.exists() and dest.stat().st_size > 0 and not force:
        # Cached: count the data rows.
        with dest.open("r", encoding="utf-8", newline="") as fh:
            return max(0, sum(1 for _ in csv.reader(fh)) - 1)

    params = {
        "format": "csv",
        "starttime": start,
        "endtime": end,
        "minmagnitude": f"{min_mag:g}",
        "orderby": "time-asc",
    }
    url = f"{API}?{urllib.parse.urlencode(params)}"

    last_err = None
    for attempt in range(1, 5):
        try:
            resp = session.get(url, timeout=180)
            resp.raise_for_status()
            text = resp.text
            rows = list(csv.reader(io.StringIO(text)))
            if not rows:
                raise RuntimeError("empty response")
            data_rows = rows[1:]
            if len(data_rows) >= PAGE_LIMIT:
                # Window too large for one response: split it in half and recurse.
                raise _TooMany(data_rows)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding="utf-8")
            return len(data_rows)
        except _TooMany as over:
            log(f"  {start}..{end}: {len(over.rows)} rows hit the {PAGE_LIMIT} cap, splitting")
            return _split_fetch(start, end, min_mag, session, dest, force)
        except Exception as exc:  # noqa: BLE001 - retry any transport/parsing failure
            last_err = exc
            wait = 3 * attempt
            log(f"  retry {attempt}/4 for {start}..{end} in {wait}s: {exc}")
            time.sleep(wait)
    raise RuntimeError(f"failed to fetch {start}..{end}: {last_err}")


class _TooMany(Exception):
    def __init__(self, rows):
        super().__init__("too many rows")
        self.rows = rows


def _split_fetch(start: str, end: str, min_mag: float, session: requests.Session,
                 dest: Path, force: bool) -> int:
    s = datetime.fromisoformat(start.replace("Z", "+00:00"))
    e = datetime.fromisoformat(end.replace("Z", "+00:00"))
    if (e - s).total_seconds() < 86400:
        raise RuntimeError(f"window {start}..{end} exceeds the API cap even for one day")
    mid = s + (e - s) / 2
    mid_s = mid.strftime("%Y-%m-%dT%H:%M:%S")
    base = dest.with_suffix("")
    n1 = fetch_window(start, mid_s, min_mag, session, Path(f"{base}_a.csv"), force)
    n2 = fetch_window(mid_s, end, min_mag, session, Path(f"{base}_b.csv"), force)
    # Merge the two halves into the original file so cache stays simple.
    with dest.open("w", encoding="utf-8", newline="") as out:
        header_written = False
        for part in (Path(f"{base}_a.csv"), Path(f"{base}_b.csv")):
            with part.open("r", encoding="utf-8", newline="") as fh:
                reader = csv.reader(fh)
                rows = list(reader)
            if not rows:
                continue
            if not header_written:
                out.write(",".join(rows[0]) + "\n")
                header_written = True
            for r in rows[1:]:
                # csv.writer handles quoting of fields such as place names.
                buf = io.StringIO()
                csv.writer(buf).writerow(r)
                out.write(buf.getvalue())
    return n1 + n2


def chunks(start_year: int, end: datetime, years: int):
    y = start_year
    while y < end.year:
        s = datetime(y, 1, 1, tzinfo=timezone.utc)
        e = min(datetime(y + years, 1, 1, tzinfo=timezone.utc), end)
        yield s, e
        y += years


def merge_and_clean(min_mag: float) -> list[dict]:
    """Read every cached raw chunk, dedupe, clean, return sorted records."""
    files = sorted(RAW_DIR.glob("usgs_*.csv"))
    seen: dict[str, dict] = {}
    bad = 0
    depth_missing = 0
    type_counts: dict[str, int] = {}

    for path in files:
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                eid = (row.get("id") or "").strip()
                if not eid:
                    bad += 1
                    continue
                try:
                    ts = row["time"].strip()
                    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                    lat = float(row["latitude"])
                    lon = float(row["longitude"])
                    mag = float(row["mag"])
                except (TypeError, ValueError, KeyError):
                    bad += 1
                    continue
                if not (-90 <= lat <= 90) or mag < min_mag:
                    bad += 1
                    continue
                depth_raw = (row.get("depth") or "").strip()
                depth = None
                if depth_raw != "":
                    try:
                        depth = float(depth_raw)
                        if depth < 0:
                            depth = 0.0
                    except ValueError:
                        depth = None
                if depth is None:
                    depth_missing += 1
                etype = (row.get("type") or "").strip() or "earthquake"
                type_counts[etype] = type_counts.get(etype, 0) + 1
                rec = {
                    "id": eid,
                    "time_ms": int(t.timestamp() * 1000),
                    "time": ts,
                    "lat": round(lat, 4),
                    "lon": round(lon, 4),
                    "depth_km": None if depth is None else round(depth, 2),
                    "mag": round(mag, 2),
                    "mag_type": (row.get("magType") or "").strip(),
                    "place": (row.get("place") or "").strip(),
                    "type": etype,
                }
                prev = seen.get(eid)
                # Keep the most recently updated version if the same event appears twice.
                if prev is None or (row.get("updated") or "") >= (prev.get("_updated") or ""):
                    rec["_updated"] = row.get("updated") or ""
                    seen[eid] = rec

    records = sorted(seen.values(), key=lambda r: (r["time_ms"], r["id"]))
    for r in records:
        r.pop("_updated", None)

    log(f"merged {len(files)} raw files -> {len(records)} unique events")
    log(f"  dropped invalid/under-threshold rows: {bad}")
    log("  by type: " + ", ".join(f"{t}={n}" for t, n in sorted(type_counts.items())))
    log(f"  events without depth: {depth_missing}")
    return records


def write_catalog(records: list[dict]) -> None:
    CATALOG_CSV.parent.mkdir(parents=True, exist_ok=True)
    fields = ["id", "time_ms", "time", "lat", "lon", "depth_km", "mag", "mag_type", "place", "type"]
    tmp = CATALOG_CSV.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow({**r, "depth_km": "" if r["depth_km"] is None else r["depth_km"]})
    tmp.replace(CATALOG_CSV)


def print_stats(records: list[dict]) -> None:
    if not records:
        log("no records")
        return
    mags = [r["mag"] for r in records]
    depths = [r["depth_km"] for r in records if r["depth_km"] is not None]
    log(f"time range : {records[0]['time']} -> {records[-1]['time']}")
    log(f"magnitude  : min {min(mags):.1f}  max {max(mags):.1f}")
    log(f"depth (km) : min {min(depths):.0f}  max {max(depths):.0f}  "
        f"(known for {len(depths)}/{len(records)})")
    counts: dict[str, int] = {}
    for r in records:
        counts[r["type"]] = counts.get(r["type"], 0) + 1
    log(f"type       : " + ", ".join(f"{t}={n}" for t, n in sorted(counts.items())))
    log(f"catalog    : {CATALOG_CSV}")


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--min-mag", type=float, default=5.5, help="minimum magnitude (default 5.5)")
    ap.add_argument("--start-year", type=int, default=1900)
    ap.add_argument("--force", action="store_true", help="ignore cached raw files")
    args = ap.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    end = datetime.now(timezone.utc).replace(microsecond=0)
    session = requests.Session()
    session.headers["User-Agent"] = "earthquake-globe/1.0 (local data fetch)"

    total = 0
    windows = list(chunks(args.start_year, end, CHUNK_YEARS))
    for i, (s, e) in enumerate(windows, 1):
        start_s = s.strftime("%Y-%m-%dT%H:%M:%S")
        end_s = e.strftime("%Y-%m-%dT%H:%M:%S")
        dest = RAW_DIR / f"usgs_M{args.min_mag:g}_{s.year}_{e.year}.csv"
        label = f"{s.year}..{e.year}"
        cached = dest.exists() and dest.stat().st_size > 0 and not args.force
        n = fetch_window(start_s, end_s, args.min_mag, session, dest, args.force)
        total += n
        status = "cached" if cached else "fetched"
        log(f"[{i:02d}/{len(windows)}] {label}: {n} events ({status})")

    log(f"raw total rows: {total}")
    records = merge_and_clean(args.min_mag)
    write_catalog(records)
    print_stats(records)

    meta = {
        "source": "USGS FDSN Event Web Service (ComCat)",
        "min_mag": args.min_mag,
        "from": records[0]["time"] if records else None,
        "to": records[-1]["time"] if records else None,
        "count": len(records),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (RAW_DIR / "fetch_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
