# R11M Smart Ring BLE Reader (Raspberry Pi 5)

Python scripts using [`bleak`](https://github.com/hbldh/bleak) to discover, inspect, and stream health telemetry from an **R11M Smart Ring** (Zhuhai Jieli / YCBT BLE protocol) on a **Raspberry Pi 5**.

## Overview

This repository contains two scripts:

1. **`UoC_Cluster2_Ring_BLE_Scan.py`** — Scans nearby Bluetooth Low Energy (BLE) devices sorted by signal strength (RSSI) and inspects all GATT services and characteristics of a selected device.
2. **`read_ring.py`** — Connects to the R11M smart ring, performs the required YCBT initialization handshake, and outputs live **Heart Rate**, **Blood Pressure (SBP/DBP)**, and **Battery %** on a single line every second.

## Supported Metrics (R11M / Zhuhai Jieli Firmware)

| Metric | Supported | Source / Protocol |
| :--- | :---: | :--- |
| **Heart Rate (Live)** | Yes | Standard BLE `00002a37` (activated via YCBT `0x01 0x00` + `0x03 0x09`) |
| **Battery Level (%)** | Yes | YCBT `0x02 0x00` (`GC` payload) on `be940001` |
| **Blood Pressure (SBP/DBP)** | Yes | YCBT `0x05 0x08` history sync decoded from `0x05 0x17` on `be940003` |
| **Temperature** | No | Firmware returns `0xFC` (unsupported); standard `0x1809` service is inactive |
| **SpO2** | No | Firmware returns `0xFC` (unsupported) for live measurement |

## Requirements

* **Hardware:** Raspberry Pi 5 (with onboard Bluetooth / BlueZ) and an R11M Smart Ring
* **OS:** Raspberry Pi OS (Debian Bookworm or newer)
* **Python:** Python 3.11+
* **Dependencies:** `bleak`

## Installation

1. Clone this repository:
   ```bash
   git clone <your-repo-url>
   cd <your-repo-folder>
   ```

2. Install `bleak`:
   ```bash
   pip install bleak
   ```
   *(If using a system-managed Python environment on Raspberry Pi OS, create a virtual environment first or pass `--break-system-packages`.)*

## Usage

### 1. Find Your Ring's MAC Address & Inspect Services

Make sure the ring is awake and **Bluetooth is turned off on your phone** (so the companion app doesn't hold the connection), then run:

```bash
python3 UoC_Cluster2_Ring_BLE_Scan.py
```

* Devices are listed closest-first by RSSI.
* Look for a device named `R11M XXXX` (e.g., `R11M DE13`) and enter its index number to inspect its GATT services.

### 2. Stream Live Readings

Update `RING_MAC` at the top of `read_ring.py` with your ring's MAC address:

```python
RING_MAC = "57:67:23:AA:DE:13"
```

Wear the ring with the optical sensor pressed snugly against the underside (palm side) of your finger, then run:

```bash
python3 read_ring.py
```

#### Example Output

```text
Scanning for 57:67:23:AA:DE:13...
Found R11M DE13. Connecting...
Connected: True

Streaming HR, Blood Pressure & Battery (Ctrl+C to stop):

Line 1 | 12:42:33 | HR: 71 BPM | BP: 110/71 mmHg | Battery: 100%
Line 2 | 12:42:34 | HR: 71 BPM | BP: 110/71 mmHg | Battery: 100%
Line 3 | 12:42:35 | HR: 71 BPM | BP: 110/71 mmHg | Battery: 100%
```

Press `Ctrl+C` to stop streaming cleanly (this also sends the stop-stream command to the ring to conserve battery).

## How It Works

Although the R11M advertises standard Bluetooth SIG services (`0x180D` Heart Rate and `0x180F` Battery), its Jieli firmware keeps the optical sensor asleep and returns empty battery bytes until initialized over the proprietary **YCBT** service (`be940000-7333-be46-b7ae-689e71722bd5`):

1. **Get Device Info (`0x02 0x00`, payload `b"GC"`)** — Retrieves the current battery percentage.
2. **Sync Time (`0x01 0x00`)** — Sets the ring's internal clock.
3. **Sync BP/HR History (`0x05 0x08`)** — Pulls the latest stored Systolic/Diastolic Blood Pressure reading (`0x05 0x17` on `be940003`).
4. **Enable Real-Time HR (`0x03 0x09`, payload `01 01`)** — Wakes the green optical LED and starts live BPM notifications on `00002a37`.

> **Note:** Writes to `be940001` use `response=False` (`write-without-response`) to avoid BlueZ `BleakGATTProtocolError: Unlikely Error (14)` on Jieli BLE chips.

## Troubleshooting

* **`Ring not found` / `BleakDeviceNotFoundError`:**
  * Turn off Bluetooth on any paired phone so the ring can advertise.
  * Briefly touch the ring to its charger for 1–2 seconds to wake it up, then re-run `read_ring.py`.
  * Clear any stale BlueZ connection:
    ```bash
    bluetoothctl disconnect 57:67:23:AA:DE:13
    ```
* **Heart Rate stays `--`:** Ensure the optical sensor bump inside the ring is seated firmly against the underside of your finger and wait 5–10 seconds for the sensor to lock on.