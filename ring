#!/usr/bin/env bash
# ring           sync the ring, then rebuild and open the dashboard
# ring sync      only pull new data off the ring
# ring dash      only rebuild and open the dashboard (no Bluetooth)
# ring probe     read-only check: device info, battery, HR settings
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
PY=.venv/bin/python
case "${1:-all}" in
  sync)  $PY -m ring_data.sync ;;
  dash)  $PY -m ring_data.dashboard ;;
  probe) $PY probe.py ;;
  all)   $PY -m ring_data.sync && $PY -m ring_data.dashboard ;;
  *)     sed -n '2,5p' "$0"; exit 1 ;;
esac
