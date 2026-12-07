"""Write data/sample.sqlite: 30 days of made-up but plausible ring data.

For screenshots and for trying the dashboard without a ring:
    .venv/bin/python -m tools.sample_data
    RING_DB=data/sample.sqlite RING_SAMPLE=1 .venv/bin/python -m ring_data.dashboard
"""

import math
import random
import sqlite3
from datetime import datetime, timedelta, timezone

from colmi_r02_client import db

from ring_data import sync
from ring_data.bigdata import SleepSession, SleepStage, Spo2Hour
from ring_data.ringtime import TZ

DAYS = 30
OUT = sync.DATA_DIR / "sample.sqlite"


def night(wake_day, rnd):
    """A night of 90-minute cycles: deep early, more REM towards morning, a few brief wakings."""
    bed = datetime(wake_day.year, wake_day.month, wake_day.day, 23, tzinfo=TZ) - timedelta(days=1)
    bed += timedelta(minutes=rnd.randint(-40, 50))
    t, stages = bed, []
    cycles = rnd.choice([4, 5, 5, 5])
    for c in range(cycles):
        plan = [("light", rnd.randint(15, 30)), ("deep", max(5, int(45 - 10 * c + rnd.randint(-8, 8)))),
                ("light", rnd.randint(10, 25)), ("rem", int(10 + 7 * c + rnd.randint(-4, 6)))]
        if rnd.random() < 0.35:
            plan.append(("awake", rnd.randint(2, 8)))
        for stage, minutes in plan:
            stages.append(SleepStage(t.replace(tzinfo=timezone.utc), minutes, stage))  # ring time
            t += timedelta(minutes=minutes)
    return SleepSession(bed.replace(tzinfo=timezone.utc), t.replace(tzinfo=timezone.utc), stages), bed, t


def main():
    rnd = random.Random(7)
    OUT.unlink(missing_ok=True)
    sync.DB_PATH = OUT
    today = datetime.now(TZ).date()
    with db.get_db_session(OUT) as session:
        ring = db.create_or_find_ring(session, "00:00:00:00:00:00")
        s = db.Sync(ring=ring, timestamp=datetime.now(timezone.utc) - timedelta(hours=1))
        session.add(s)
        nights, spo2 = [], []
        for d in range(DAYS - 1, -1, -1):
            day = today - timedelta(days=d)
            sess, bed, wake = night(day, rnd)
            nights.append(sess)
            h = bed.replace(minute=0)
            while h < wake:
                lo = rnd.randint(91, 95)
                spo2.append(Spo2Hour(h.replace(tzinfo=timezone.utc), lo, min(99, lo + rnd.randint(2, 5))))
                h += timedelta(hours=1)
            rest = 50 + 3 * math.sin(d / 4) + rnd.uniform(-1.5, 1.5)
            t = datetime(day.year, day.month, day.day, tzinfo=TZ)
            for _ in range(96):  # every 15 min
                if t > datetime.now(TZ):
                    break
                asleep = t.hour < 7
                bpm = rest + rnd.uniform(0, 4) if asleep else 62 + 14 * math.sin((t.hour - 7) / 5) + rnd.uniform(-6, 10)
                if not asleep and t.hour == 17 and day.weekday() in (0, 2, 4):
                    bpm += 45  # training
                session.add(db.HeartRate(reading=int(bpm), timestamp=t.replace(tzinfo=timezone.utc), ring=ring, sync=s))
                t += timedelta(minutes=15)
            for hour in range(7, 22):
                when = datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc)
                if when > datetime.now(TZ).replace(tzinfo=timezone.utc):
                    break
                st = rnd.randint(100, 1200) if hour not in (8, 12, 17) else rnd.randint(1200, 2600)
                session.add(db.SportDetail(calories=st * 40, steps=st, distance=int(st * 0.75),
                                           timestamp=when, ring=ring, sync=s))
        session.commit()
    # the last "night" must have ended before now
    nights = [n for n in nights if n.end.replace(tzinfo=TZ) < datetime.now(TZ)]
    sync.store_sleep(nights)
    sync.store_spo2(spo2)
    sync.log_battery(71, False)
    print(f"Sample database: {OUT}")


if __name__ == "__main__":
    main()
