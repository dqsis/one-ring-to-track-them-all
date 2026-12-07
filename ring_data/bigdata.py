"""Sleep and SpO2 history: the ring's "big data" channel.

colmi_r02_client only talks over the first UART service (6E40FFF0-...). Sleep
and SpO2 history come over a second service (DE5BF728-...) as "big data"
packets that can span several notifications. The protocol and the parsing
below are ported from Gadgetbridge's Yawell/Colmi ring support
(codeberg.org/Freeyourgadget/Gadgetbridge, YawellRingDeviceSupport and
YawellRingPacketHandler), with bytes read unsigned.

Times from the ring are ring time: Stockholm wall time labelled UTC (see ringtime.py).
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from colmi_r02_client.packet import make_packet

from ring_data.connect import PatientClient
from ring_data.ringtime import ring_now

logger = logging.getLogger(__name__)

V2_COMMAND_UUID = "de5bf72a-d711-4e47-af26-65e3012a5dc7"
V2_NOTIFY_UUID = "de5bf729-d711-4e47-af26-65e3012a5dc7"

CMD_BIG_DATA_V2 = 0xBC
BIG_DATA_SLEEP = 0x27
BIG_DATA_SPO2 = 0x2A

CMD_AUTO_SPO2_PREF = 0x2C
PREF_READ = 0x01
PREF_WRITE = 0x02

SLEEP_STAGES = {2: "light", 3: "deep", 4: "rem", 5: "awake"}


@dataclass
class SleepStage:
    start: datetime
    minutes: int
    stage: str


@dataclass
class SleepSession:
    start: datetime
    end: datetime
    stages: list[SleepStage]


@dataclass
class Spo2Hour:
    hour: datetime
    low: int
    high: int


def u16(b: bytes, i: int) -> int:
    return b[i] | (b[i + 1] << 8)


def ring_midnight(days_ago: int, today: datetime) -> datetime:
    day = (today - timedelta(days=days_ago)).date()
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


def parse_sleep(v: bytes, today: datetime) -> list[SleepSession]:
    if u16(v, 2) < 2:
        return []
    sessions = []
    days = v[6]
    i = 7
    for _ in range(days):
        days_ago, day_bytes = v[i], v[i + 1]
        start_min, end_min = u16(v, i + 2), u16(v, i + 4)
        i += 6
        midnight = ring_midnight(days_ago, today)
        # Start is minutes after midnight; a start later than the end means it began the evening before.
        start = midnight + timedelta(minutes=start_min - (1440 if start_min > end_min else 0))
        end = midnight + timedelta(minutes=end_min)
        stages, t = [], start
        for _ in range(4, day_bytes, 2):
            code, minutes = v[i], v[i + 1]
            i += 2
            if minutes > 0:
                stages.append(SleepStage(t, minutes, SLEEP_STAGES.get(code, f"unknown-{code}")))
                t += timedelta(minutes=minutes)
        sessions.append(SleepSession(start, end, stages))
    return sessions


def parse_spo2(v: bytes, today: datetime) -> list[Spo2Hour]:
    length = u16(v, 2)
    out = []
    i = 6
    days_ago = -1
    while days_ago != 0 and i - 6 < length:
        days_ago = v[i]
        i += 1
        midnight = ring_midnight(days_ago, today)
        for hour in range(24):
            low, high = v[i], v[i + 1]
            i += 2
            if low > 0 and high > 0:
                out.append(Spo2Hour(midnight + timedelta(hours=hour), low, high))
            if i - 6 >= length:
                break
    return out


class RingClient(PatientClient):
    """PatientClient plus the big-data channel and raw access to a few commands."""

    async def connect(self):
        await super().connect()
        self._partial: bytearray | None = None
        self._big: asyncio.Queue[bytes] = asyncio.Queue()
        self._raw: dict[int, asyncio.Queue[bytearray]] = {CMD_AUTO_SPO2_PREF: asyncio.Queue()}
        await self.bleak_client.start_notify(V2_NOTIFY_UUID, self._handle_v2)

    def _handle_tx(self, char, packet: bytearray) -> None:
        raw = getattr(self, "_raw", {})
        if packet and packet[0] in raw:
            raw[packet[0]].put_nowait(packet)
            return
        super()._handle_tx(char, packet)

    def _handle_v2(self, _char, data: bytearray) -> None:
        if self._partial is None:
            if not data or data[0] != CMD_BIG_DATA_V2:
                logger.info("Unexpected v2 packet: %s", data.hex())
                return
            self._partial = bytearray(data)
        else:
            self._partial += data
        if len(self._partial) >= 6 and len(self._partial) >= u16(self._partial, 2) + 6:
            self._big.put_nowait(bytes(self._partial))
            self._partial = None

    async def _big_data(self, kind: int, timeout: float = 20) -> bytes:
        request = bytes([CMD_BIG_DATA_V2, kind, 0x01, 0x00, 0xFF, 0x00, 0xFF])
        await self.bleak_client.write_gatt_char(V2_COMMAND_UUID, request, response=False)
        while True:
            packet = await asyncio.wait_for(self._big.get(), timeout)
            if packet[1] == kind:
                return packet
            logger.info("Skipping big-data packet of type %#x", packet[1])

    async def get_sleep(self) -> list[SleepSession]:
        return parse_sleep(await self._big_data(BIG_DATA_SLEEP), ring_now())

    async def get_spo2(self) -> list[Spo2Hour]:
        return parse_spo2(await self._big_data(BIG_DATA_SPO2), ring_now())

    async def spo2_auto(self, enable: bool | None = None, timeout: float = 10) -> bool:
        """Read (enable=None) or set automatic SpO2 measurement. Returns the ring's answer."""
        sub = bytearray([PREF_READ]) if enable is None else bytearray([PREF_WRITE, int(enable)])
        await self.send_packet(make_packet(CMD_AUTO_SPO2_PREF, sub))
        reply = await asyncio.wait_for(self._raw[CMD_AUTO_SPO2_PREF].get(), timeout)
        logger.info("SpO2 pref reply: %s", reply.hex())
        return bool(reply[2])
