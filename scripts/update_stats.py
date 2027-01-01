#!/usr/bin/env python3
"""Collect repository statistics and render an SVG trend card for the README.

Tracked daily in `stats/history.csv`:

    date, stars, forks, watchers, open_issues, views, unique_views, clones, unique_clones

* stars / forks / watchers / open_issues come from the public repository API;
* views / clones come from the GitHub Traffic API (which only exposes the last
  14 days per call), so every run merges those days into the history.  The
  traffic endpoints need push/admin access: in GitHub Actions add a repository
  secret named TRAFFIC_TOKEN (classic PAT with `repo`, or fine-grained PAT with
  "Administration: read" on this repository).  Without it the traffic columns
  simply stay empty and the rest of the card still works.  When run locally
  without any token env var, the script falls back to the token already stored
  in the git credential helper (`git credential fill`, e.g. Git Credential
  Manager after `git credential-manager github login`).

README visitor counts are tracked separately by the third-party visitor badge
in README.md and are not part of this script.

Outputs (written to $STATS_DIR, default ./stats):

    history.csv   one row per day, accumulated over time
    latest.json   newest numbers (for badges / tooling)
    trends.svg    dark-themed summary + trend chart, embedded in README.md

Standard library only.
"""
from __future__ import annotations

import csv
import json
import math
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATS_DIR = Path(os.environ.get("STATS_DIR", str(ROOT / "stats")))
HISTORY_CSV = STATS_DIR / "history.csv"
LATEST_JSON = STATS_DIR / "latest.json"
TRENDS_SVG = STATS_DIR / "trends.svg"

DEFAULT_REPO = "DavidShiang/earthquake-globe"
API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")

FIELDS = ["date", "stars", "forks", "watchers", "open_issues",
          "views", "unique_views", "clones", "unique_clones"]
INT_FIELDS = ["stars", "forks", "watchers", "open_issues",
              "views", "unique_views", "clones", "unique_clones"]


def log(msg: str) -> None:
    print(msg, flush=True)


def github_get(path: str, token: str):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "earthquake-globe-stats",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(API + path, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def git_credential_token() -> str:
    """Return the GitHub token already stored in the local git credential helper.

    Only used for local runs (never in GitHub Actions, where GITHUB_ACTIONS is
    set and TRAFFIC_TOKEN / GITHUB_TOKEN should be provided explicitly).
    """
    if os.environ.get("GITHUB_ACTIONS"):
        return ""
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            capture_output=True, text=True, timeout=20,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except Exception:  # noqa: BLE001  (git missing, timeout, ...)
        return ""
    if proc.returncode != 0:
        return ""
    for line in proc.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1].strip()
    return ""


# --------------------------------------------------------------------------- #
#  Data collection
# --------------------------------------------------------------------------- #
def load_history() -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    if not HISTORY_CSV.exists():
        return rows
    with HISTORY_CSV.open("r", encoding="utf-8", newline="") as fh:
        for raw in csv.DictReader(fh):
            d = (raw.get("date") or "").strip()
            if not d:
                continue
            row = {k: "" for k in FIELDS}
            for k in FIELDS:
                row[k] = (raw.get(k) or "").strip()
            row["date"] = d
            rows[d] = row
    return rows


def save_history(rows: dict[str, dict[str, str]]) -> None:
    STATS_DIR.mkdir(parents=True, exist_ok=True)
    with HISTORY_CSV.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for d in sorted(rows):
            writer.writerow({k: rows[d].get(k, "") for k in FIELDS})


def to_int(v) -> int | None:
    s = str(v).strip()
    if s == "":
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def collect() -> tuple[dict[str, dict[str, str]], dict, str, bool]:
    repo = os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    traffic_token = os.environ.get("TRAFFIC_TOKEN") or token
    token_source = "env"
    if not traffic_token:
        traffic_token = git_credential_token()
        if traffic_token:
            token_source = "git credential helper"
    today = datetime.now(timezone.utc).date().isoformat()

    rows = load_history()
    today_row = rows.setdefault(today, {k: "" for k in FIELDS})
    today_row["date"] = today

    # --- public repository numbers (no special permissions required)
    info = github_get(f"/repos/{repo}", token)
    today_row["stars"] = str(int(info.get("stargazers_count", 0)))
    today_row["forks"] = str(int(info.get("forks_count", 0)))
    today_row["watchers"] = str(int(info.get("subscribers_count", 0)))
    today_row["open_issues"] = str(int(info.get("open_issues_count", 0)))
    log(f"repo {repo}: stars={today_row['stars']} forks={today_row['forks']} "
        f"watchers={today_row['watchers']} open_issues={today_row['open_issues']}")

    # --- traffic (views / clones), accumulated per day across runs
    traffic_ok = False
    note = ""
    if not traffic_token:
        note = "no token (set TRAFFIC_TOKEN to enable views/clones)"
    else:
        try:
            for endpoint, count_key, uniq_key in (
                ("views", "views", "unique_views"),
                ("clones", "clones", "unique_clones"),
            ):
                data = github_get(f"/repos/{repo}/traffic/{endpoint}?per=day", traffic_token)
                for item in data.get(endpoint) or []:
                    d = str(item.get("timestamp", ""))[:10]
                    if not d:
                        continue
                    row = rows.setdefault(d, {k: "" for k in FIELDS})
                    row["date"] = d
                    row[count_key] = str(int(item.get("count", 0)))
                    row[uniq_key] = str(int(item.get("uniques", 0)))
            traffic_ok = True
            log(f"traffic API: ok via {token_source} (views/clones merged for the last 14 days)")
        except urllib.error.HTTPError as exc:
            note = f"traffic API HTTP {exc.code} (needs push/admin access; set TRAFFIC_TOKEN)"
            log(f"traffic API unavailable: HTTP {exc.code} — existing views/clones kept")
        except Exception as exc:  # noqa: BLE001
            note = f"traffic API error: {exc}"
            log(f"traffic API error: {exc} — existing views/clones kept")
    if not traffic_ok and note:
        log(f"note: {note}")

    save_history(rows)

    # --- summarise
    series = []
    for d in sorted(rows):
        row = rows[d]
        item = {"date": d}
        for k in INT_FIELDS:
            item[k] = to_int(row.get(k))
        series.append(item)

    def total(key: str) -> int | None:
        vals = [s[key] for s in series if s[key] is not None]
        return sum(vals) if vals else None

    latest = {
        "updatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "date": today,
        "repo": repo,
        "daysTracked": len(series),
        "stars": int(today_row["stars"]),
        "forks": int(today_row["forks"]),
        "watchers": int(today_row["watchers"]),
        "openIssues": int(today_row["open_issues"]),
        "traffic": {
            "available": traffic_ok,
            "viewsTotal": total("views"),
            "uniqueViewsTotal": total("unique_views"),
            "clonesTotal": total("clones"),
            "uniqueClonesTotal": total("unique_clones"),
            "note": note,
        },
    }
    STATS_DIR.mkdir(parents=True, exist_ok=True)
    LATEST_JSON.write_text(json.dumps(latest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    TRENDS_SVG.write_text(render_svg(series, latest), encoding="utf-8")
    log(f"wrote {HISTORY_CSV.relative_to(ROOT) if HISTORY_CSV.is_relative_to(ROOT) else HISTORY_CSV} "
        f"({len(series)} day(s)), {LATEST_JSON.name}, {TRENDS_SVG.name}")
    return rows, latest, today, traffic_ok


# --------------------------------------------------------------------------- #
#  SVG trend card
# --------------------------------------------------------------------------- #
def esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def nice_max(v: float) -> float:
    if v <= 5:
        return float(max(1, v))
    mag = 10 ** int(math.floor(math.log10(v)))
    for m in (1, 2, 2.5, 5, 10):
        if v <= m * mag:
            return float(m * mag)
    return float(10 * mag)


def fmt_tick(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.1f}"


def render_svg(series: list[dict], latest: dict) -> str:
    W, H = 880, 262
    BG, BORDER, PANEL, GRID = "#0d1117", "#30363d", "#161b22", "#21262d"
    TEXT, DIM, FAINT = "#e6edf3", "#8b949e", "#6e7681"
    C_STAR, C_FORK, C_WATCH, C_VIEW = "#f5c542", "#58a6ff", "#3fb950", "#388bfd"
    FONT = ("ui-sans-serif, system-ui, -apple-system, 'Segoe UI', 'Microsoft YaHei', "
            "'PingFang SC', sans-serif")
    out: list[str] = []
    a = out.append

    a(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
      f'role="img" aria-label="Repository statistics trends">')
    a(f'  <style>text {{ font-family: {FONT}; }}</style>')
    a(f'  <rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="14" fill="{BG}" stroke="{BORDER}"/>')

    name = latest["repo"].split("/")[-1]
    a(f'  <text x="24" y="30" font-size="15" font-weight="600" fill="{TEXT}">{esc(name)} · 统计趋势</text>')
    a(f'  <text x="{W - 24}" y="30" font-size="11" fill="{DIM}" text-anchor="end">'
      f'更新于 {latest["date"]} · 已记录 {latest["daysTracked"]} 天</text>')

    # ---- summary tiles
    tile_y, tile_h, gap = 46, 58, 10
    tile_w = (W - 48 - gap * 3) / 4
    traffic = latest["traffic"]
    views_total = traffic.get("viewsTotal")
    tiles = [
        ("Stars", str(latest["stars"]), "", C_STAR),
        ("Forks", str(latest["forks"]), "", C_FORK),
        ("Watchers", str(latest["watchers"]), "", C_WATCH),
        ("累计访问 (Views)", str(views_total) if views_total is not None else "—",
         "" if views_total is not None else "需配置 TRAFFIC_TOKEN", C_VIEW),
    ]
    for i, (label, value, note, color) in enumerate(tiles):
        x = 24 + i * (tile_w + gap)
        a(f'  <rect x="{x:.1f}" y="{tile_y}" width="{tile_w:.1f}" height="{tile_h}" rx="9" '
          f'fill="{PANEL}" stroke="{GRID}"/>')
        a(f'  <rect x="{x:.1f}" y="{tile_y + 10}" width="3" height="{tile_h - 20}" rx="1.5" fill="{color}"/>')
        a(f'  <text x="{x + 16:.1f}" y="{tile_y + 20}" font-size="11" fill="{DIM}">{esc(label)}</text>')
        a(f'  <text x="{x + 16:.1f}" y="{tile_y + 46}" font-size="23" font-weight="700" fill="{TEXT}">{esc(value)}</text>')
        if note:
            a(f'  <text x="{x + tile_w - 12:.1f}" y="{tile_y + 46}" font-size="10" fill="{FAINT}" '
              f'text-anchor="end">{esc(note)}</text>')

    # ---- shared axis helpers
    ords = [date.fromisoformat(s["date"]).toordinal() for s in series]
    o0, o1 = min(ords), max(ords)

    def xmap(o: int, left: float, width: float) -> float:
        if o1 == o0:
            return left + width * 0.5
        return left + (o - o0) / (o1 - o0) * width

    T, B = 138.0, 220.0
    PH = B - T

    # ---- left: stars / forks / watchers history
    L, LW = 60.0, 500.0
    a(f'  <text x="24" y="122" font-size="11" fill="{DIM}">Star / Fork / Watcher 历史</text>')
    a(f'  <text x="564" y="122" font-size="10.5" fill="{DIM}" text-anchor="end">'
      f'<tspan fill="{C_STAR}">●</tspan><tspan dx="2"> Star</tspan>'
      f'<tspan dx="9" fill="{C_FORK}">●</tspan><tspan dx="2"> Fork</tspan>'
      f'<tspan dx="9" fill="{C_WATCH}">●</tspan><tspan dx="2"> Watcher</tspan></text>')

    vmax = max((s[k] or 0) for s in series for k in ("stars", "forks", "watchers"))
    top_line = nice_max(vmax)
    for k in range(3):
        val = top_line * k / 2
        y = B - (val / top_line) * PH
        a(f'  <line x1="{L:.1f}" y1="{y:.1f}" x2="{L + LW:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
        a(f'  <text x="{L - 8:.1f}" y="{y + 3:.1f}" font-size="9" fill="{FAINT}" '
          f'text-anchor="end">{fmt_tick(val)}</text>')

    for key, color in (("stars", C_STAR), ("forks", C_FORK), ("watchers", C_WATCH)):
        pts = []
        for s, o in zip(series, ords):
            v = s.get(key)
            if v is None:
                continue
            pts.append((xmap(o, L, LW), B - (v / top_line) * PH))
        if len(pts) >= 2:
            d = " ".join(f'{"M" if i == 0 else "L"}{x:.1f},{y:.1f}' for i, (x, y) in enumerate(pts))
            a(f'  <path d="{d}" fill="none" stroke="{color}" stroke-width="2" '
              f'stroke-linejoin="round" stroke-linecap="round"/>')
        for x, y in pts:
            a(f'  <circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="{color}" stroke="{BG}" stroke-width="1.2"/>')
    if len(series) < 2:
        a(f'  <text x="{L + LW / 2:.1f}" y="{T + 4:.1f}" font-size="10" fill="{FAINT}" '
          f'text-anchor="middle">从 {esc(series[0]["date"])} 开始逐日累积</text>')

    # x labels (left chart)
    if o0 == o1:
        a(f'  <text x="{xmap(o0, L, LW):.1f}" y="{B + 16:.1f}" font-size="9.5" fill="{FAINT}" '
          f'text-anchor="middle">{series[0]["date"]}</text>')
    else:
        a(f'  <text x="{L:.1f}" y="{B + 16:.1f}" font-size="9.5" fill="{FAINT}">{series[0]["date"]}</text>')
        a(f'  <text x="{L + LW:.1f}" y="{B + 16:.1f}" font-size="9.5" fill="{FAINT}" '
          f'text-anchor="end">{series[-1]["date"]}</text>')

    # ---- divider + right: daily views
    a(f'  <line x1="588" y1="114" x2="588" y2="240" stroke="{GRID}"/>')
    RL, RW = 644.0, 212.0
    a(f'  <text x="604" y="122" font-size="11" fill="{DIM}">每日访问 (Views)</text>')
    traffic_pairs = []
    for s, o in zip(series, ords):
        v = s.get("views")
        if v is not None:
            traffic_pairs.append((o, v, s["date"]))

    if not traffic_pairs:
        cx = RL + RW / 2
        a(f'  <rect x="{RL:.1f}" y="{T:.1f}" width="{RW:.1f}" height="{PH:.1f}" rx="6" '
          f'fill="{PANEL}" stroke="{GRID}" stroke-dasharray="3 3"/>')
        a(f'  <text x="{cx:.1f}" y="{T + PH / 2 - 4:.1f}" font-size="11" fill="{DIM}" '
          f'text-anchor="middle">暂无访问数据</text>')
        a(f'  <text x="{cx:.1f}" y="{T + PH / 2 + 14:.1f}" font-size="9.5" fill="{FAINT}" '
          f'text-anchor="middle">配置 TRAFFIC_TOKEN 后开始累积</text>')
    else:
        vmax_bar = max(v for _, v, _ in traffic_pairs)
        top_bar = nice_max(vmax_bar)
        for k in range(3):
            val = top_bar * k / 2
            y = B - (val / top_bar) * PH
            a(f'  <line x1="{RL:.1f}" y1="{y:.1f}" x2="{RL + RW:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
            a(f'  <text x="{RL - 7:.1f}" y="{y + 3:.1f}" font-size="9" fill="{FAINT}" '
              f'text-anchor="end">{fmt_tick(val)}</text>')
        bar_w = max(3.0, min(18.0, RW / max(1, len(series)) * 0.6))
        bar_w = min(bar_w, 28.0) if len(traffic_pairs) == 1 else bar_w
        for o, v, _ in traffic_pairs:
            x = xmap(o, RL, RW)
            h = (v / top_bar) * PH if top_bar else 0.0
            h = max(h, 0.8)
            a(f'  <rect x="{x - bar_w / 2:.1f}" y="{B - h:.1f}" width="{bar_w:.1f}" '
              f'height="{h:.1f}" rx="1.5" fill="{C_VIEW}" opacity="0.88"/>')
        if o0 == o1:
            a(f'  <text x="{xmap(o0, RL, RW):.1f}" y="{B + 16:.1f}" font-size="9.5" fill="{FAINT}" '
              f'text-anchor="middle">{traffic_pairs[0][2]}</text>')
        else:
            a(f'  <text x="{RL:.1f}" y="{B + 16:.1f}" font-size="9.5" fill="{FAINT}">{traffic_pairs[0][2]}</text>')
            a(f'  <text x="{RL + RW:.1f}" y="{B + 16:.1f}" font-size="9.5" fill="{FAINT}" '
              f'text-anchor="end">{traffic_pairs[-1][2]}</text>')

    a('</svg>')
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    try:
        collect()
    except urllib.error.HTTPError as exc:
        print(f"failed to query GitHub API: HTTP {exc.code} {exc.reason}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"failed to reach GitHub API: {exc.reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
