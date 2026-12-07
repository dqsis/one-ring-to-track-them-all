"""Parser tests with packets built to Gadgetbridge's documented layout.

Run: .venv/bin/python -m unittest
"""

import unittest
from datetime import datetime, timezone

from ring_data.bigdata import RingClient, parse_sleep, parse_spo2

TODAY = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


def le16(n):
    return [n & 0xFF, n >> 8]


def big(kind, payload):
    return bytes([0xBC, kind, *le16(len(payload)), 0, 0, *payload])


class SleepTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(parse_sleep(bytes.fromhex("bc270100bf4000"), TODAY), [])

    def test_night_across_midnight(self):
        # 1 day; 0 days ago; started 23:00 (1380), ended 06:30 (390);
        # stages: light 200 min (>127, checks unsigned), deep 90, rem 60, awake 5, light 95
        stages = [2, 200, 3, 90, 4, 60, 5, 5, 2, 95]
        day = [0, 4 + len(stages), *le16(1380), *le16(390), *stages]
        (s,) = parse_sleep(big(0x27, [1, *day]), TODAY)
        self.assertEqual(s.start, datetime(2026, 12, 7, 23, 0, tzinfo=timezone.utc))
        self.assertEqual(s.end, datetime(2026, 12, 8, 6, 30, tzinfo=timezone.utc))
        self.assertEqual([(x.stage, x.minutes) for x in s.stages],
                         [("light", 200), ("deep", 90), ("rem", 60), ("awake", 5), ("light", 95)])
        self.assertEqual(sum(x.minutes for x in s.stages), 450)  # = 23:00 → 06:30

    def test_two_days(self):
        d1 = [1, 6, *le16(60), *le16(400), 3, 30]
        d0 = [0, 6, *le16(30), *le16(420), 2, 50]
        s1, s0 = parse_sleep(big(0x27, [2, *d1, *d0]), TODAY)
        self.assertEqual(s1.start, datetime(2026, 12, 7, 1, 0, tzinfo=timezone.utc))
        self.assertEqual(s0.stages[0].stage, "light")


class Spo2Test(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(parse_spo2(bytes.fromhex("bc2a0000ffff"), TODAY), [])

    def test_one_day(self):
        hours = [0, 0] * 24
        hours[2:4] = [94, 98]  # 01:00
        (h,) = parse_spo2(big(0x2A, [0, *hours]), TODAY)
        self.assertEqual((h.hour.hour, h.low, h.high), (1, 94, 98))


class ReassemblyTest(unittest.TestCase):
    def test_split_packet(self):
        c = RingClient.__new__(RingClient)
        import asyncio
        c._partial, c._big = None, asyncio.Queue()
        pkt = big(0x27, list(range(40)))
        c._handle_v2(None, bytearray(pkt[:20]))
        self.assertTrue(c._big.empty())
        c._handle_v2(None, bytearray(pkt[20:]))
        self.assertEqual(c._big.get_nowait(), pkt)


if __name__ == "__main__":
    unittest.main()
