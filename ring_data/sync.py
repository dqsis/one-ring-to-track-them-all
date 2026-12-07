"""Pull new data off the ring into data/ring.sqlite.

Heart rate (5-min log) and steps/calories/distance (15-min buckets) use the
upstream colmi_r02_client schema. Sleep, SpO2 and battery go into our own
tables (see bigdata.py for sleep and SpO2). After the
pull, the ring's clock is set to Stockholm time (see ringtime.py).

The ring keeps a limited history, so sync at least every few days.
"""

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from colmi_r02_client import db
from sqlalchemy import func, select

from ring_data.bigdata import RingClient, SleepSession, Spo2Hour
from ring_data.ringtime import real_to_ring, ring_now, wall_to_real

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "ring.sqlite"
FIRST_SYNC_DAYS = 7


def iso(ring_ts: datetime) -> str:
    """Ring time → real UTC ISO string."""
    return wall_to_real(ring_ts).astimezone(timezone.utc).isoformat(timespec="seconds")


def store_sleep(sessions: list[SleepSession]) -> None:
    """The ring sends its whole sleep history each time; replace what we have for those nights."""
    con = sqlite3.connect(DB_PATH)
    con.executescript("""
        CREATE TABLE IF NOT EXISTS sleep_sessions (start TEXT PRIMARY KEY, end TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sleep_stages (
            start TEXT PRIMARY KEY, minutes INTEGER NOT NULL, stage TEXT NOT NULL,
            session_start TEXT NOT NULL REFERENCES sleep_sessions(start));
    """)
    for s in sessions:
        # A session's start can move as the ring refines it: drop any overlapping one first.
        old = [r[0] for r in con.execute(
            "SELECT start FROM sleep_sessions WHERE start < ? AND end > ?", (iso(s.end), iso(s.start)))]
        for o in old:
            con.execute("DELETE FROM sleep_stages WHERE session_start = ?", (o,))
            con.execute("DELETE FROM sleep_sessions WHERE start = ?", (o,))
        con.execute("INSERT INTO sleep_sessions VALUES (?, ?)", (iso(s.start), iso(s.end)))
        con.executemany("INSERT OR REPLACE INTO sleep_stages VALUES (?, ?, ?, ?)",
                        [(iso(st.start), st.minutes, st.stage, iso(s.start)) for st in s.stages])
    con.commit()
    con.close()


def store_spo2(hours: list[Spo2Hour]) -> None:
    con = sqlite3.connect(DB_PATH)
    con.execute("CREATE TABLE IF NOT EXISTS spo2_hourly (hour TEXT PRIMARY KEY, low INTEGER, high INTEGER)")
    con.executemany("INSERT OR REPLACE INTO spo2_hourly VALUES (?, ?, ?)", [(iso(h.hour), h.low, h.high) for h in hours])
    con.commit()
    con.close()


def log_battery(level: int, charging: bool) -> None:
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "CREATE TABLE IF NOT EXISTS battery_log (timestamp TEXT PRIMARY KEY, level INTEGER, charging INTEGER)"
    )
    con.execute(
        "INSERT OR REPLACE INTO battery_log VALUES (?, ?, ?)",
        (datetime.now(timezone.utc).isoformat(timespec="seconds"), level, int(charging)),
    )
    con.commit()
    con.close()


async def sync() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    end = ring_now()
    with db.get_db_session(DB_PATH) as session:
        client = RingClient()
        last = session.scalars(select(func.max(db.Sync.timestamp))).one_or_none()  # one ring per database
        # Re-read the day of the last sync too: it was only partly filled then.
        start = (real_to_ring(last.replace(tzinfo=last.tzinfo or timezone.utc)) - timedelta(days=1)) if last else end - timedelta(days=FIRST_SYNC_DAYS)
        print(f"Connecting to the ring… (syncing {start:%Y-%m-%d} → {end:%Y-%m-%d})")
        async with client:
            battery = await client.get_battery()
            data = await client.get_full_data(start, end)
            db.full_sync(session, data)
            sleep = await client.get_sleep()
            spo2 = await client.get_spo2()
            await client.set_time(ring_now())
    log_battery(battery.battery_level, battery.charging)
    store_sleep(sleep)
    store_spo2(spo2)
    hr_days = sum(1 for d in data.heart_rates if hasattr(d, "heart_rates"))
    print(f"Done. Battery {battery.battery_level}%{' (charging)' if battery.charging else ''}. "
          f"Heart rate data for {hr_days} day(s), {len(sleep)} sleep session(s), "
          f"{len(spo2)} hour(s) of SpO2. Database: {DB_PATH}")


def main() -> None:
    asyncio.run(sync())


if __name__ == "__main__":
    main()
