#!/usr/bin/env python3
"""Build the labeled-map base texture for the globe (offline, one-off tool).

Downloads the Esri "World Physical Map" raster tiles (public ArcGIS Online
basemap; source: Natural Earth physical map / US National Park Service),
stitches them into a Web-Mercator mosaic, reprojects that to an equirectangular
4096x2048 image and applies a light colour grade closer to a printed physical
map.  The result is written to web/vendor/textures/earth-physical.jpg and is
loaded by the frontend as the plain globe base texture -- no place-name labels
are drawn on top.

Usage:
    python -m pip install Pillow
    python scripts/build_basemap.py            # uses cached tiles in data/raw/basemap/
    python scripts/build_basemap.py --force    # re-download tiles

Only needed when you want to regenerate the texture; normal development and
deployment just use the committed JPG.
"""
from __future__ import annotations

import argparse
import io
import math
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from PIL import Image, ImageEnhance

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data" / "raw" / "basemap" / "esri_world_physical_z4"
OUT_PATH = ROOT / "web" / "vendor" / "textures" / "earth-physical.jpg"

TILE_URL = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/"
    "World_Physical_Map/MapServer/tile/{z}/{y}/{x}"
)
ZOOM = 4                      # 16 x 16 tiles -> 4096 x 4096 Mercator mosaic
MOSAIC = 256 * (2 ** ZOOM)    # 4096
OUT_W, OUT_H = 4096, 2048     # equirectangular output
USER_AGENT = "Mozilla/5.0 (earthquake-globe basemap builder)"


def tile_path(x: int, y: int) -> Path:
    return CACHE_DIR / f"{x}_{y}.jpg"


def fetch_tile(x: int, y: int, retries: int = 5) -> tuple[int, int, int]:
    path = tile_path(x, y)
    if path.exists() and path.stat().st_size > 1000:
        return x, y, 0
    url = TILE_URL.format(z=ZOOM, y=y, x=x)
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = resp.read()
            if len(data) < 1000 or not data.startswith(b"\xff\xd8"):
                raise ValueError(f"unexpected payload ({len(data)} bytes)")
            path.write_bytes(data)
            return x, y, len(data)
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(min(8, 1.2 * attempt))
    raise RuntimeError(f"tile z{ZOOM}/{y}/{x} failed after {retries} tries: {last_err}")


def download_tiles(force: bool) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    n = 2 ** ZOOM
    jobs = [(x, y) for y in range(n) for x in range(n)]
    if force:
        for x, y in jobs:
            tile_path(x, y).unlink(missing_ok=True)
    pending = [(x, y) for x, y in jobs if not tile_path(x, y).exists()]
    print(f"tiles: {len(jobs) - len(pending)} cached, {len(pending)} to download", flush=True)
    if not pending:
        return
    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(fetch_tile, x, y): (x, y) for x, y in pending}
        for fut in as_completed(futures):
            x, y = futures[fut]
            fut.result()
            done += 1
            if done % 16 == 0 or done == len(pending):
                print(f"  downloaded {done}/{len(pending)}", flush=True)


def stitch_mosaic() -> Image.Image:
    mosaic = Image.new("RGB", (MOSAIC, MOSAIC), (70, 110, 150))
    n = 2 ** ZOOM
    for y in range(n):
        for x in range(n):
            with Image.open(tile_path(x, y)) as tile:
                tile = tile.convert("RGB")
                if tile.size != (256, 256):
                    tile = tile.resize((256, 256), Image.Resampling.BILINEAR)
                mosaic.paste(tile, (x * 256, y * 256))
    return mosaic


def _row_at_lat(mosaic: Image.Image, lat: float) -> Image.Image:
    """Sample one 1-pixel-high equirectangular row at the given latitude."""
    W = mosaic.size[0]
    max_lat = 85.0
    lat_c = max(-max_lat, min(max_lat, lat))
    merc = math.log(math.tan(math.pi / 4 + math.radians(lat_c) / 2))
    v = 0.5 - merc / (2 * math.pi)
    sy = max(0.0, min(W - 1.0, v * W - 0.5))
    y0 = int(math.floor(sy))
    y1 = min(W - 1, y0 + 1)
    f = sy - y0
    row0 = mosaic.crop((0, y0, W, y0 + 1))
    if f < 0.002:
        return row0
    row1 = mosaic.crop((0, y1, W, y1 + 1))
    return Image.blend(row0, row1, f)


def _row_mean(row: Image.Image) -> tuple[int, int, int]:
    data = row.convert("RGB").tobytes()
    n = len(data) // 3
    # sample every 17th pixel (still ~240 samples per row)
    r = g = b = cnt = 0
    for i in range(0, len(data) - 2, 51):
        r += data[i]; g += data[i + 1]; b += data[i + 2]; cnt += 1
    return (r // cnt, g // cnt, b // cnt)


def to_equirect(mosaic: Image.Image) -> Image.Image:
    """Web Mercator (square) -> equirectangular (2:1) by per-row sampling.

    Web Mercator stops at +/-85.05 deg; the last few degrees towards each
    pole are filled with the average colour of the adjacent valid row so the
    polar caps stay smooth instead of showing stretched 1-pixel streaks.
    """
    W, H = OUT_W, OUT_H
    if mosaic.size != (W, W):
        mosaic = mosaic.resize((W, W), Image.Resampling.LANCZOS)
    out = Image.new("RGB", (W, H))
    north_row = _row_at_lat(mosaic, 84.7)
    south_row = _row_at_lat(mosaic, -84.7)
    north_color = _row_mean(north_row)
    south_color = _row_mean(south_row)
    for y in range(H):
        lat = 90.0 - (y + 0.5) * 180.0 / H
        if lat > 85.0:
            out.paste(north_color, (0, y, W, y + 1))
            continue
        if lat < -85.0:
            out.paste(south_color, (0, y, W, y + 1))
            continue
        row = _row_at_lat(mosaic, lat)
        if lat > 84.4:
            row = Image.blend(row, Image.new("RGB", row.size, north_color), (lat - 84.4) / 0.6)
        elif lat < -84.4:
            row = Image.blend(row, Image.new("RGB", row.size, south_color), (-lat - 84.4) / 0.6)
        out.paste(row, (0, y))
    return out


def grade(img: Image.Image) -> Image.Image:
    """Slightly richer colours, closer to a printed physical wall map."""
    img = ImageEnhance.Color(img).enhance(1.40)
    img = ImageEnhance.Contrast(img).enhance(1.08)
    img = ImageEnhance.Brightness(img).enhance(1.00)
    return img


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="re-download cached tiles")
    args = ap.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    download_tiles(args.force)
    print("stitching mosaic ...", flush=True)
    mosaic = stitch_mosaic()
    print("reprojecting to equirectangular ...", flush=True)
    eq = to_equirect(mosaic)
    print("colour grading ...", flush=True)
    eq = grade(eq)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    eq.save(OUT_PATH, "JPEG", quality=86, optimize=True, progressive=True, subsampling=2)
    print(f"wrote {OUT_PATH.relative_to(ROOT)} ({OUT_PATH.stat().st_size / 1024:.0f} KB, {eq.size[0]}x{eq.size[1]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
