# One ring to track them all

Pull sleep, heart rate, SpO2 and steps off my Colmi R02 smart ring over Bluetooth, keep it in a local SQLite file, and show it on a local dashboard. No vendor app, no cloud. Feeds the weekly reviews in my Obsidian vault (`Life 2.0/Health and fitness/Project - Ring data to vault.md`).

Built on the community client [colmi_r02_client](https://github.com/tahnok/colmi_r02_client), pinned to commit `19e70aa` (newer than the PyPI release: it adds steps and SQLite sync).

## Daily use

```sh
ring          # sync the ring, then rebuild and open the dashboard
ring sync     # only pull new data
ring dash     # only rebuild and open the dashboard (no Bluetooth)
ring probe    # read-only check: device info, battery, HR settings
```

`ring` is symlinked into `~/.local/bin`. A sync takes about a minute: most of it is finding and connecting to the ring.

Rules:

- **Sync at least every 2–3 days.** The ring's memory is limited; older data is overwritten. The dashboard turns the "last sync" text orange after 3 days.
- **Only one thing can be connected to the ring at a time.** If QRing on the phone is connected, the laptop can't see the ring.
- **Laptop not paired, BlueZ told not to force pairing.** The ring also presents a HID (input) service. BlueZ then tries to upgrade the connection to a paired one; a ring paired to the phone (QRing) refuses and hangs up during service discovery (`failed to discover services, device disconnected`; journal shows `hog-lib` read errors). Fix: `LEAutoSecurity=false` in `/etc/bluetooth/input.conf`, then `sudo systemctl restart bluetooth`. Already-paired keyboards and mice are unaffected. The laptop doesn't need to be paired with the ring, so QRing keeps its pairing.
- **Don't let the OS auto-connect.** The ring is untrusted in BlueZ (`bluetoothctl untrust <address>`) so the client can make its own connection.

## What's measured

| Metric | Source | Notes |
|---|---|---|
| Sleep | Ring's sleep history: session + stages (deep, light, REM, awake) | Via the ring's second ("big data") service; see `ring_data/bigdata.py` |
| Overnight SpO2 | Ring's hourly SpO2 history (low/high) | Needs automatic SpO2 on the ring (`RingClient.spo2_auto(True)`, set 2026-12-07) |
| Heart rate | Ring's log, every 15 min | Interval set in QRing to save battery (2026-12-07). `set_heart_rate_log_settings` can change it from the laptop |
| Resting HR | Derived | Lowest 60-min average between 00:00 and 08:00 local time, from ≥ 3 readings |
| Steps, distance | Ring's log, 15-min buckets | |
| Battery | Read at each sync | Our own `battery_log` table |

The ring's clock runs on Stockholm time (each sync sets it), the same as Gadgetbridge and QRing do, so switching between phone and laptop doesn't shift it. The upstream client assumes UTC; `ring_data/ringtime.py` handles the difference.

## Files

- `ring_data/connect.py`: `PatientClient`. Finds the ring by its advertised name (set `RING_ADDRESS` to pin one). The stock client fails with `BleakDeviceNotFoundError` on this ring: it skips the scan and its connect timeout is too short. This scans first and allows 45 s.
- `ring_data/bigdata.py`: `RingClient`. Sleep and SpO2 history over the ring's second BLE service (`DE5BF728-…`), which `colmi_r02_client` doesn't use. Protocol and parsing ported from [Gadgetbridge](https://codeberg.org/Freeyourgadget/Gadgetbridge)'s Yawell/Colmi ring support. Also reads/sets automatic SpO2.
- `tests/`: parser tests (`.venv/bin/python -m unittest`).
- `ring_data/sync.py`: pulls data since the last sync (or 7 days back the first time) into `data/ring.sqlite`.
- `ring_data/dashboard.py` + `dashboard_template.html`: builds `data/dashboard.html`, one static file with the data embedded. No server, no network. `RING_DB` / `RING_OUT` override the paths (handy for testing).
- `tools/sample_data.py`: writes `data/sample.sqlite`, 30 days of made-up data, to try the dashboard without a ring: `.venv/bin/python -m tools.sample_data && RING_DB=data/sample.sqlite RING_SAMPLE=1 .venv/bin/python -m ring_data.dashboard`. `RING_SAMPLE=1` labels the page and every card "Sample data".
- `data/`: git-ignored. Health data never goes in git or the vault.

## Setup (fresh machine)

Requires Python 3.11–3.13 (`mise.toml` pins 3.12).

```sh
mise install
$(mise which python) -m venv .venv
.venv/bin/pip install -r requirements.txt
ln -s "$PWD/ring" ~/.local/bin/ring
```

## About this ring

It advertises as `COLMI Ring 2` (hardware `RT12CR2_V1.0`, firmware `RT12CR2_1.00.02_260929`). `colmi_r02_util scan` doesn't list it, but it speaks the R02 protocol (UART service `6E40FFF0-…`).
