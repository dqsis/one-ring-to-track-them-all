"""Pull new data off the ring into data/ring.sqlite.

Heart rate (5-min log) and steps/calories/distance (15-min buckets) use the
upstream colmi_r02_client schema. Battery goes into our own table. After the
pull, the ring's clock is set to UTC (the ring stores everything in UTC).

The ring keeps a limited history, so sync at least every few days.
"""

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from colmi_r02_client import db
from sqlalchemy import func, select

from ring_data.connect import PatientClient

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "ring.sqlite"
FIRST_SYNC_DAYS = 7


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
    end = datetime.now(timezone.utc)
    with db.get_db_session(DB_PATH) as session:
        client = PatientClient()
        last = session.scalars(select(func.max(db.Sync.timestamp))).one_or_none()  # one ring per database
        # Re-read the day of the last sync too: it was only partly filled then.
        start = (last - timedelta(days=1)) if last else end - timedelta(days=FIRST_SYNC_DAYS)
        print(f"Connecting to the ring… (syncing {start:%Y-%m-%d} → {end:%Y-%m-%d})")
        async with client:
            battery = await client.get_battery()
            data = await client.get_full_data(start, end)
            db.full_sync(session, data)
            await client.set_time(datetime.now(timezone.utc))
    log_battery(battery.battery_level, battery.charging)
    hr_days = sum(1 for d in data.heart_rates if hasattr(d, "heart_rates"))
    print(f"Done. Battery {battery.battery_level}%{' (charging)' if battery.charging else ''}. "
          f"Heart rate data for {hr_days} day(s). Database: {DB_PATH}")


def main() -> None:
    asyncio.run(sync())


if __name__ == "__main__":
    main()
