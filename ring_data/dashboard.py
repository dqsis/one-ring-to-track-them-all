"""Build data/dashboard.html from data/ring.sqlite and open it.

The page is a single static file with the data embedded: no server, no
network, nothing leaves the laptop. Rebuild it after every sync.

Resting HR (our definition): the lowest 60-minute average heart rate between
00:00 and 08:00 local time, from at least 3 readings in that window. Sized for
the ring's 15-minute interval (set in QRing to save battery).

A night belongs to the day you wake up. Asleep = light + deep + REM (not awake).
Overnight SpO2 = mean of the hourly (low+high)/2 values inside the sleep session.
"""

import json
import os
import sqlite3
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = Path(os.environ.get("RING_DB", DATA_DIR / "ring.sqlite"))
OUT_PATH = Path(os.environ.get("RING_OUT", DATA_DIR / "dashboard.html"))
TEMPLATE = Path(__file__).resolve().parent / "dashboard_template.html"
from ring_data.ringtime import TZ
DAYS_SHOWN = 30
HR_DAYS_SHOWN = 7


def parse_ts(value: str, ring_wall: bool = False) -> datetime:
    """ring_wall: naive values from the upstream tables are the ring's Stockholm wall time.
    Otherwise naive means real UTC (the syncs table); aware values are taken as they are."""
    ts = datetime.fromisoformat(value)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=TZ if ring_wall else ZoneInfo("UTC"))
    return ts.astimezone(TZ)


def resting_hr(readings: list[tuple[datetime, int]]) -> float | None:
    """Lowest 60-min mean in the 00:00-08:00 window of one local day."""
    night = [(t, v) for t, v in readings if t.hour < 8]
    best = None
    for i, (t0, _) in enumerate(night):
        window = [v for t, v in night[i:] if t - t0 < timedelta(minutes=60)]
        if len(window) >= 3:
            mean = sum(window) / len(window)
            best = mean if best is None else min(best, mean)
    return round(best, 1) if best is not None else None


def load() -> dict:
    con = sqlite3.connect(DB_PATH)
    hr = [(parse_ts(t, ring_wall=True), v) for t, v in con.execute("SELECT timestamp, reading FROM heart_rates ORDER BY timestamp")]
    sport = [(parse_ts(t, ring_wall=True), s, d) for t, s, d in con.execute("SELECT timestamp, steps, distance FROM sport_details")]
    try:
        battery = con.execute("SELECT timestamp, level, charging FROM battery_log ORDER BY timestamp DESC LIMIT 1").fetchone()
    except sqlite3.OperationalError:
        battery = None
    last_sync = con.execute("SELECT max(timestamp) FROM syncs").fetchone()[0]
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    sessions = [(parse_ts(s), parse_ts(e)) for s, e in con.execute(
        "SELECT start, end FROM sleep_sessions ORDER BY start")] if "sleep_sessions" in tables else []
    stages = [(parse_ts(s), m, st, parse_ts(ss)) for s, m, st, ss in con.execute(
        "SELECT start, minutes, stage, session_start FROM sleep_stages ORDER BY start")] if "sleep_stages" in tables else []
    spo2 = [(parse_ts(h), (lo + hi) / 2, lo) for h, lo, hi in con.execute(
        "SELECT hour, low, high FROM spo2_hourly")] if "spo2_hourly" in tables else []
    con.close()

    today = datetime.now(TZ).date()
    first_day = today - timedelta(days=DAYS_SHOWN - 1)

    hr_by_day: dict[date, list] = defaultdict(list)
    for t, v in hr:
        hr_by_day[t.date()].append((t, v))
    steps_by_day: dict[date, int] = defaultdict(int)
    dist_by_day: dict[date, int] = defaultdict(int)
    for t, s, d in sport:
        steps_by_day[t.date()] += s
        dist_by_day[t.date()] += d

    nights: dict[date, dict] = {}
    for start, end in sessions:
        own = [(s, m, st) for s, m, st, ss in stages if ss == start]
        mins = defaultdict(int)
        for _, m, st in own:
            mins[st] += m
        ox = [(v, lo) for h, v, lo in spo2 if start - timedelta(minutes=59) <= h < end]
        night = nights.setdefault(end.date(), {"asleep": 0, "deep": 0, "light": 0, "rem": 0, "awake": 0,
                                               "bed": start.isoformat(timespec="minutes"), "stages": []})
        for k in ("deep", "light", "rem", "awake"):
            night[k] += mins[k]
        night["asleep"] += mins["deep"] + mins["light"] + mins["rem"]
        night["wake"] = end.isoformat(timespec="minutes")
        night["stages"] += [[s.isoformat(timespec="minutes"), m, st] for s, m, st in own]
        if ox:
            night["spo2"] = round(sum(v for v, _ in ox) / len(ox), 1)
            night["spo2Low"] = min(lo for _, lo in ox)

    days = []
    for i in range(DAYS_SHOWN):
        d = first_day + timedelta(days=i)
        vals = [v for _, v in hr_by_day.get(d, [])]
        days.append({
            "date": d.isoformat(),
            "resting": resting_hr(hr_by_day.get(d, [])),
            "min": min(vals) if vals else None,
            "max": max(vals) if vals else None,
            "avg": round(sum(vals) / len(vals)) if vals else None,
            "readings": len(vals),
            "steps": steps_by_day.get(d, 0) if d in steps_by_day else None,
            "km": round(dist_by_day[d] / 1000, 2) if d in dist_by_day else None,
            "sleep": {k: v for k, v in nights[d].items() if k != "stages"} if d in nights else None,
        })

    hr_since = datetime.now(TZ) - timedelta(days=HR_DAYS_SHOWN)
    hr_points = [[int(t.timestamp() * 1000), v] for t, v in hr if t >= hr_since]

    return {
        "generated": datetime.now(TZ).isoformat(timespec="minutes"),
        "sample": os.environ.get("RING_SAMPLE") == "1",
        "lastSync": parse_ts(last_sync).isoformat(timespec="minutes") if last_sync else None,
        "battery": {"level": battery[1], "charging": bool(battery[2]),
                    "at": parse_ts(battery[0]).isoformat(timespec="minutes")} if battery else None,
        "latestHr": {"bpm": hr[-1][1], "at": hr[-1][0].isoformat(timespec="minutes")} if hr else None,
        "days": days,
        "lastNight": ({"date": max(nights).isoformat(), **nights[max(nights)]} if nights else None),
        "hr": hr_points,
    }


def build(open_browser: bool = True) -> Path:
    if not DB_PATH.exists():
        sys.exit(f"No database at {DB_PATH}. Run a sync first.")
    payload = json.dumps(load()).replace("</", "<\\/")
    OUT_PATH.write_text(TEMPLATE.read_text().replace("/*__DATA__*/null", payload))
    print(f"Dashboard: {OUT_PATH}")
    if open_browser:
        subprocess.Popen(["xdg-open", str(OUT_PATH)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return OUT_PATH


if __name__ == "__main__":
    build(open_browser="--no-open" not in sys.argv)
