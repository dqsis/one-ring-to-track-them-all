"""The ring's clock runs on Stockholm wall time.

Gadgetbridge and QRing both set the ring to the phone's local time, so we do
the same: otherwise every switch between phone and laptop would shift the
ring's clock by an hour.

The ring has no notion of time zones: it stores wall-clock times. The upstream
colmi_r02_client assumes that wall clock is UTC and labels everything UTC. We
keep its code as is and give it a clock that returns Stockholm wall time
labelled UTC ("ring time"). Everything coming off the ring is therefore
Stockholm wall time with a UTC label (or naive in the upstream DB tables);
wall_to_real() turns it into a real aware datetime.

DST: around the autumn change, one hour of ring data is ambiguous. Accepted.
"""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Stockholm")


def ring_now() -> datetime:
    """Now, as the ring's clock should read it: Stockholm wall time labelled UTC."""
    return datetime.now(TZ).replace(tzinfo=timezone.utc)


def real_to_ring(dt: datetime) -> datetime:
    return dt.astimezone(TZ).replace(tzinfo=timezone.utc)


def wall_to_real(dt: datetime) -> datetime:
    """A ring timestamp (naive or UTC-labelled Stockholm wall time) → real aware datetime."""
    return dt.replace(tzinfo=TZ)


class _RingClock(datetime):
    @classmethod
    def now(cls, tz=None):
        wall = datetime.now(TZ)
        return wall.replace(tzinfo=timezone.utc) if tz is not None else wall.replace(tzinfo=None)


def install() -> None:
    """Make colmi_r02_client's idea of 'now' (used for 'today') follow the ring's clock."""
    from colmi_r02_client import client, date_utils, hr

    for module in (client, date_utils, hr):
        module.datetime = _RingClock
