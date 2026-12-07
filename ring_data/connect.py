"""Connect to a Colmi ring more patiently than colmi_r02_client does.

The stock client builds BleakClient from a bare address, which fails with
BleakDeviceNotFoundError on BlueZ unless the ring was seen in a scan moments
before, and its 10 s default timeout is too short for the ring's service
discovery. Here we scan for the ring first and give the connection 45 s.

The ring is found by its advertised name, so no address is stored in the repo.
Set RING_ADDRESS to pin one ring if several are around.
"""

import os

from bleak import BleakClient, BleakScanner
from colmi_r02_client.client import Client

from ring_data import ringtime

ringtime.install()

NAME_PREFIXES = ("COLMI", "R02", "R03", "R06", "R09", "R10")


class RingNotFound(RuntimeError):
    pass


class PatientClient(Client):
    def __init__(self, address: str | None = None, scan_timeout: float = 30, connect_timeout: float = 45, **kw):
        super().__init__(address or os.environ.get("RING_ADDRESS", ""), **kw)
        self.scan_timeout = scan_timeout
        self.connect_timeout = connect_timeout

    async def connect(self):
        if self.address:
            device = await BleakScanner.find_device_by_address(self.address, timeout=self.scan_timeout)
        else:
            device = await BleakScanner.find_device_by_filter(
                lambda d, _adv: (d.name or "").upper().startswith(NAME_PREFIXES), timeout=self.scan_timeout
            )
        if device is None:
            raise RingNotFound(
                "Ring not advertising. Is it connected to the phone (QRing) or the OS? "
                "Turn off phone Bluetooth; `bluetoothctl disconnect` it."
            )
        self.address = device.address
        self.bleak_client = BleakClient(device, timeout=self.connect_timeout)
        await super().connect()
