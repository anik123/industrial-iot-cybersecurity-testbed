# Smart Grid Cluster-2 Setup and Execution Guide

[![Watch the video](https://img.youtube.com/vi/3gX7nO9504w/maxresdefault.jpg)](https://www.youtube.com/watch?v=3gX7nO9504w)

## Overview & IP Assignment Table

Cluster-2 (`SG2`) runs on an isolated, offline subnet (`192.168.0.0/24`) with **9 active telemetry nodes** (plus the Tapo C100 RTSP camera for network-traffic capture): 6 Raspberry Pi Pico W sensor nodes (CoAP), 2 Pico W Tuya v3.5 smart-bulb bridges (CoAP), and 1 R11M smart ring (BLE → MQTT via Raspberry Pi 5).

| Device | `DEVICE_ID` | IP Address | Hardware / Type | Protocol | Target / Notes |
|---|---|---|---|---|---|
| **Pico #13** | `pico_c2_01` | `192.168.0.213` | `two_temp` (DHT11 × 2) | CoAP | Temperature & humidity |
| **Pico #22** | `pico_c2_02` | `192.168.0.222` | `two_gas` (MQ-series × 2) | CoAP | Analog gas sensors (`ADC0`/`ADC1`) |
| **Pico #16** | `pico_c2_03` | `192.168.0.216` | `two_gas` (MQ-series × 2) | CoAP | Analog gas sensors (`ADC0`/`ADC1`) |
| **Pico #24** | `pico_c2_04` | `192.168.0.224` | `two_temp` (DHT11 × 2) | CoAP | Temperature & humidity |
| **Pico #27** | `pico_c2_05` | `192.168.0.227` | `two_temp` (DHT11 × 2) | CoAP | Temperature & humidity |
| **Pico #17** | `pico_c2_06` | `192.168.0.217` | `two_gas` (MQ-series × 2) | CoAP | Analog gas sensors (`ADC0`/`ADC1`) |
| **Pico #25** | `pico_c2_bulb_01` | `192.168.0.225` | `smart_bulb` bridge | CoAP | Polls Tuya v3.5 bulb at `192.168.0.104` |
| **Pico #19** | `pico_c2_bulb_02` | `192.168.0.219` | `smart_bulb` bridge | CoAP | Polls Tuya v3.5 bulb at `192.168.0.100` |
| **R11M Ring** | `smart_ring_01` | *(BLE)* | `smart_ring` | BLE → MQTT | MAC `57:67:23:AA:DE:13`, bridged on Pi 5 |
| **Tapo C100** | *(camera)* | `192.168.0.101` | Indoor Wi-Fi Camera | RTSP | 1080p stream to Pi 5 (`192.168.0.23`), mirrored to Nano |

### Network Settings

| Setting | Value |
|---|---|
| **Router** | TP-Link AC1200 Gigabit WiFi Router (Archer A6) — Dual-Band MU-MIMO |
| **Managed Switch** | TP-Link Omada 8-Port Gigabit Easy Managed Switch (ES208G) |
| **Wi-Fi SSID** | `TP-Link_FC93` *(offline, no internet access)* |
| **Subnet Mask** | `255.255.255.0` (`/24`) |
| **Gateway / DNS** | `192.168.0.1` |
| **CoAP Endpoint** | `192.168.0.23:5683/telemetry` (UDP) |
| **MQTT Broker** | `192.168.0.23:1883` (`localhost:1883` on Pi 5) |

### Aggregator (`pi13` — Raspberry Pi 5 8GB)

| Interface | IP Address | Connection |
|---|---|---|
| **eth0** | `192.168.0.23` | Via Omada ES208G switch |
| **wlan0** | — | Local / BLE only |

### Edge Server (`nano17` — Seeed Studio NVIDIA Jetson Nano)

| Interface | IP Address | Connection |
|---|---|---|
| **eth0** | `192.168.0.121` | Via Omada ES208G switch (port-mirrored capture interface) |
| **wlan0** | — | Disconnected |

> [!NOTE]
> The Aggregator (`pi13`), Edge Server (`nano17`), and Archer A6 Router connect through the **TP-Link Omada ES208G** switch. See [`omada-switch-setup.md`](../docs/omada-switch-setup.md) for switch port-mirroring setup and [`device-list.md`](../docs/device-list.md) for the complete IP roster. See [`ntp-server-setup.md`](../docs/ntp-server-setup.md) for setup details.


---

## Hardware Inventory & Bill of Materials

### Core Compute & Networking
- **Router:** TP-Link AC1200 Gigabit WiFi Router (Archer A6) — Dual-Band MU-MIMO Wireless Router
- **Switch:** TP-Link Omada 8-Port Gigabit Easy Managed Switch (ES208G)
- **Aggregator (`pi13`):** Raspberry Pi 5 8GB (2023) — 2.4 GHz 64-bit Quad-Core ARM, Dual-Band 802.11ac Wi-Fi, Bluetooth 5.0
- **Edge Server (`nano17`):** Seeed Studio NVIDIA Jetson Nano Edge AI Device *(internal eMMC storage)*

### Edge IoT Devices & Sensors
- **Microcontrollers (8×):** DIGISHUO Raspberry Pi Pico W (RP2040, Dual-Core ARM Cortex-M0+ 133 MHz, pre-soldered headers, onboard Wi-Fi)
- **Temperature & Humidity Modules:** DHT11 Temperature and Humidity Sensor Module
- **Gas Sensor Modules:** MQ-Series Gas Sensor Module Kit (`MQ-2`, `MQ-3`, `MQ-4`, `MQ-5`, `MQ-6`, `MQ-7`, `MQ-8`, `MQ-9`, `MQ-135`)
- **Smart Bulbs (2×):** Tuya Wi-Fi RGB+CCT Smart LED Bulb (2700K–6500K tunable white + RGB)
- **Smart Ring:** R11M Smart Ring (IP68 Waterproof Fitness Ring — activity, step counter, calories, heart rate)
- **Smart Camera:** TP-Link Tapo C100 (1080p Indoor Wi-Fi Security Camera)

---

## Hardware Wiring & Configuration

### Temperature Sensors (`two_temp` — DHT11)

The DHT11 temperature and humidity modules connect to the Raspberry Pi Pico W digital GPIO pins.

| Sensor | Pico GPIO | Physical Pin |
|---|---|---:|
| **Temperature Sensor 1** | `GP16` | `21` |
| **Temperature Sensor 2** | `GP17` | `22` |

### Gas Sensors (`two_gas` — MQ-Series)

The MQ-series gas sensor modules (`MQ-2` through `MQ-9`, `MQ-135`) connect their analog output (`AO`) to the Pico W ADC inputs.

| Sensor | Output | Pico GPIO | ADC Channel | Physical Pin |
|---|---|---|---|---:|
| **Gas Sensor 1** | `AO` | `GP26` | `ADC0` | `31` |
| **Gas Sensor 2** | `AO` | `GP27` | `ADC1` | `32` |

### Smart Bulbs, Smart Ring & Smart Camera

- **Tuya RGB+CCT Smart Bulbs (`pico_c2_bulb_01`, `pico_c2_bulb_02`):** No GPIO wiring is needed on Pico #25 or Pico #19. Each Pico W polls its assigned bulb over local Wi-Fi on TCP port `6668` (encrypted AES-GCM session) and forwards normalized state telemetry over CoAP to `192.168.0.23:5683/telemetry`.
- **R11M Smart Ring (`smart_ring_01`):** Connects directly to the Raspberry Pi 5 (`pi13`) over Bluetooth Low Energy (BLE) using the YCBT control/data and standard heart-rate BLE UUIDs, then publishes JSON telemetry to `smartgrid/SG2/smart_ring_01` on the local Mosquitto broker.
- **TP-Link Tapo C100 (`192.168.0.101`):** Streams 1080p video over RTSP to the Raspberry Pi 5 (`192.168.0.23`), with mirrored traffic captured on `eth0` of the Jetson Nano (`192.168.0.121`).

---

## Required Code Configurations

### Required Files on Pico W Nodes

Transfer the required files to each Pico W root directory using Thonny, renaming the main script to `main.py` so MicroPython executes it automatically on boot:

- **Sensor Nodes (Pico #13, #16, #17, #22, #24, #27):**
  - `main.py` (sensor CoAP sender script)
  - `coap_lite.py` (lightweight MicroPython CoAP helper)

- **Smart Bulb Bridge Nodes (Pico #19, #25):**
  - `main.py` (renamed from `UoC_Cluster2_SmartBulb_Sender.py`)
  - `coap_lite.py` (lightweight MicroPython CoAP helper)
  - `aes_gcm.py` (AES-GCM implementation for Tuya v3.5 session encryption)

> [!TIP]
> On Tuya v3.5 bulbs, the first poll after session establishment uses `0x12 UPDATEDPS` (without the 15-byte `3.5` prefix) to wake up DP reporting; subsequent polls succeed using `0x10 DP_QUERY_NEW` with `{"data": {"dps": {}}}` (also without the `3.5` prefix).

### Variable Classifications

**Global Settings (Same across all Cluster-2 Pico nodes):**
- `SSID`: `"TP-Link_FC93"`
- `PASSWORD`: Wi-Fi password
- `GATEWAY`: `"192.168.0.1"`
- `SUBNET_MASK`: `"255.255.255.0"`
- `DNS_SERVER`: `"192.168.0.1"`
- `AGGREGATOR_IP`: `"192.168.0.23"`
- `COAP_PORT`: `5683`
- `COAP_PATH`: `"telemetry"`
- `CLUSTER_ID`: `"SG2"`

**Node-Specific Settings:**
- `DEVICE_ID`: Unique node identifier (e.g., `"pico_c2_01"`, `"pico_c2_bulb_01"`)
- `STATIC_IP`: Static IPv4 address assigned to the Pico W
- `SENSOR_MODE` / `DEVICE_TYPE`: `"two_temp"`, `"two_gas"`, or `"smart_bulb"`
- `BULB_IP`, `TUYA_DEV_ID`, `TUYA_LOCAL_KEY`: Bulb-specific credentials on Pico #19 and Pico #25

### Node Configuration Summary Table

| Device | `STATIC_IP` | `DEVICE_ID` | `SENSOR_MODE` / `DEVICE_TYPE` | `BULB_IP` |
|---|---|---|---|---|
| **Pico #13** | `192.168.0.213` | `"pico_c2_01"` | `"two_temp"` | — |
| **Pico #22** | `192.168.0.222` | `"pico_c2_02"` | `"two_gas"` | — |
| **Pico #16** | `192.168.0.216` | `"pico_c2_03"` | `"two_gas"` | — |
| **Pico #24** | `192.168.0.224` | `"pico_c2_04"` | `"two_temp"` | — |
| **Pico #27** | `192.168.0.227` | `"pico_c2_05"` | `"two_temp"` | — |
| **Pico #17** | `192.168.0.217` | `"pico_c2_06"` | `"two_gas"` | — |
| **Pico #25** | `192.168.0.225` | `"pico_c2_bulb_01"` | `"smart_bulb"` | `192.168.0.104` |
| **Pico #19** | `192.168.0.219` | `"pico_c2_bulb_02"` | `"smart_bulb"` | `192.168.0.100` |

---

## NTP & MQTT Broker Setup on Aggregator (`pi13`)

### Local NTP

The Aggregator (`192.168.0.23`) acts as the local NTP server for the offline Cluster-2 subnet. Pico W nodes synchronize their RTC via MicroPython's `ntptime` module targeting `192.168.0.23` (with a fallback epoch if unreachable).

### Mosquitto MQTT Broker

Install and enable Mosquitto on the Aggregator (`pi13`) to receive telemetry from `UoC_Cluster2_Ring_Bridge.py`:

```bash
sudo apt update
sudo apt install -y mosquitto mosquitto-clients
sudo systemctl enable mosquitto
sudo systemctl start mosquitto
```

Configure `/etc/mosquitto/conf.d/local.conf` to accept local connections:

```text
listener 1883
allow_anonymous true
```

Restart Mosquitto to apply:

```bash
sudo systemctl restart mosquitto
```

---

## Startup Procedure (Order Matters)

### 1. Jetson Nano (`192.168.0.121`, `nano17`) — Edge Server & Capture

Open three terminals on the Jetson Nano:

- **Terminal 1 — FastAPI Edge Server**
  ```bash
  # Ensure port 8000 is free
  sudo fuser -k 8000/tcp 2>/dev/null || true

  cd ~/Desktop/code
  python3 UoC_Cluster2_EdgeServer.py
  ```
  Wait until Uvicorn is listening on `0.0.0.0:8000`. Data is stored in SQLite WAL format at `~/Desktop/code/edge_data_c2/smartgrid_edge_c2.db`.

- **Terminal 2 — Zeek**
  ```bash
  zeek
  ```
  *(Interface `eth0`, checksum ignore `-C`, and logging to `~/zeek-logs` are already configured.)*

- **Terminal 3 — `dumpcap` (Optional Raw Packet Capture)**
  ```bash
  mkdir -p ~/Desktop/captures/$(date +%F)
  dumpcap -i eth0 -b duration:3600 -w ~/Desktop/captures/$(date +%F)/sg2_capture.pcapng
  ```

### 2. Raspberry Pi 5 (`192.168.0.23`, `pi13`) — Broker, Aggregator & Ring Bridge

1. **Verify Mosquitto is running:**
   ```bash
   sudo systemctl status mosquitto --no-pager
   ```
   *(If stopped: `sudo systemctl start mosquitto`)*

2. **Terminal 1 — Aggregator:**
   ```bash
   cd ~/Desktop/Aggregator
   python3 UoC_Cluster2_Aggregator.py
   ```
   Collects CoAP (`5683/udp`) and MQTT (`1883/tcp`) telemetry, writes hourly CSV logs, and batch-POSTs records to `http://192.168.0.121:8000/ingest`.

3. **Terminal 2 — R11M Smart Ring Bridge:**
   ```bash
   cd ~/Desktop/Aggregator
   python3 UoC_Cluster2_Ring_Bridge.py
   ```
   Wait until `Published: {'device_id': 'smart_ring_01', ...}` begins streaming.

### 3. Power On the 8 Pico W Nodes (Headless)

Power on Pico #13, #16, #17, #19, #22, #24, #25, and #27. Each node automatically runs `main.py`, connects to `TP-Link_FC93`, syncs its clock from `192.168.0.23`, and begins transmitting CoAP telemetry. Allow 5–10 seconds for the two Tuya v3.5 bulbs to complete their initial `0x12 UPDATEDPS` handshake.

---

## Health Check & Zeek Log Verification

### Verify All 9 Active Devices

From the Jetson Nano or Pi 5:

```bash
curl -s http://192.168.0.121:8000/status
```

Confirm `active_devices` includes all 9 IDs: `pico_c2_01`–`pico_c2_06`, `pico_c2_bulb_01`, `pico_c2_bulb_02`, and `smart_ring_01`.

### Inspect Zeek Logs (`~/zeek-logs`)

```bash
cd ~/zeek-logs
ls -lt conn.* | head -n 5

# Preview the last 20 connections (ts, src_ip, dst_ip, dst_port, proto) without zeek-cut
awk '!/^#/ {print $1, $3, $5, $6, $7}' $(ls -t conn.* | head -n 1) | tail -n 20
```

> [!NOTE]
> `analyzer.*.log` entries showing `Truncated Teredo or invalid inner IP version` on UDP port `29810` (`192.168.0.103 → 255.255.255.255`) are harmless TP-Link Omada discovery broadcasts.

---

## Safe Shutdown Sequence (Reverse Order)

Shut down in reverse order so all in-flight batches, hourly CSV files, SQLite WAL pages, and packet buffers flush cleanly:

1. **Stop Edge Producers (Raspberry Pi 5 — `192.168.0.23`):**
   - Press **`Ctrl + C`** in the `UoC_Cluster2_Ring_Bridge.py` terminal.
   - Press **`Ctrl + C`** in the `UoC_Cluster2_Aggregator.py` terminal and wait for exit.
   - *(Optional)* Unplug the 8 Pico W boards.

2. **Stop Captures (Jetson Nano — `192.168.0.121`):**
   - Press **`Ctrl + C`** in the `dumpcap` terminal and wait for the prompt to return.
   - Press **`Ctrl + C`** in the `zeek` terminal *(never use `kill -9` on Zeek so logs flush and close cleanly)*.

3. **Stop Edge Server & Checkpoint SQLite (Jetson Nano):**
   - Press **`Ctrl + C`** in the `UoC_Cluster2_EdgeServer.py` terminal.
   - If port `8000` remains bound:
     ```bash
     sudo ss -lptn 'sport = :8000'
     sudo kill -15 <PID>
     ```
   - Checkpoint the SQLite WAL file before copying or archiving the database:
     ```bash
     sqlite3 ~/Desktop/code/edge_data_c2/smartgrid_edge_c2.db "PRAGMA wal_checkpoint(TRUNCATE);"
     ```

4. **Power Down Both Hosts:**
   ```bash
   sudo shutdown -h now
   ```
