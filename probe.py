"""Read-only probe: device info, battery, HR log settings, today's HR log."""

import asyncio
from datetime import datetime, timezone

from ring_data.connect import PatientClient


async def main():
    async with PatientClient() as ring:
        print("info:", await ring.get_device_info())
        print("battery:", await ring.get_battery())
        print("hr log settings:", await ring.get_heart_rate_log_settings())
        log = await ring.get_heart_rate_log(datetime.now(timezone.utc))
        print("hr log today:", log)


asyncio.run(main())
