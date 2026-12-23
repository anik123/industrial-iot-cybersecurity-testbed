import asyncio
import csv
import json
import os
import threading
import time
from collections import deque
from datetime import date, datetime

import aiocoap
import aiocoap.resource as resource
import paho.mqtt.client as mqtt
import requests


# =====================================================
# CONFIGURATION
# =====================================================

DATA_DIR = "smartgrid_data_c2"
OVERFLOW_PATH = os.path.join(DATA_DIR, "overflow.jsonl")

AGGREGATOR_IP = "192.168.0.23"

MQTT_BROKER = "localhost"
MQTT_PORT = 1883
MQTT_TOPIC = "smartgrid/SG2/#"   # smart_ring_01 BLE bridge publishes here

COAP_BIND_HOST = "0.0.0.0"
COAP_BIND_PORT = 5683

# Jetson Nano Edge Server endpoint
SERVER_URL = "http://192.168.0.121:8000/ingest"

MAX_BATCH_SIZE = 500
MAX_QUEUE_SIZE = 5000
BASE_SEND_INTERVAL = 10
MAX_BACKOFF = 60

CSV_FLUSH_EVERY = 10
CSV_FLUSH_INTERVAL = 2.0

# Expected max silence (seconds) per device_type before warning
EXPECTED_MAX_INTERVAL = {
    "smart_bulb": 10.0,
    "two_temp": 25.0,
    "two_gas": 25.0,
    "smart_ring": 120.0,
}


# =====================================================
# GLOBALS
# =====================================================

os.makedirs(DATA_DIR, exist_ok=True)

lock = threading.Lock()
queue_lock = threading.Lock()

last_seen = {}          # device_id -> float epoch
device_types = {}       # device_id -> str device_type
stale_alerted = set()   # device_id currently flagged stale

send_queue = deque()
http_session = requests.Session()

csv_state = {
    "path": None,
    "file": None,
    "writer": None,
    "rows_since_flush": 0,
    "last_flush": time.time(),
}


CSV_HEADER = [
    "receive_timestamp",
    "device_id", "cluster_id", "device_ip", "mac",
    "seq", "send_time",
    "protocol", "device_type",

    "profile", "min_interval", "max_interval", "actual_interval",

    "gas1", "gas2",
    "temperature1", "humidity1", "temperature2", "humidity2",

    "bulb_state", "mode", "brightness", "raw_dps",

    "heart_rate", "systolic_bp", "diastolic_bp", "battery_pct",

    "event",
]


# =====================================================
# BUFFERED HOURLY CSV WRITER
# =====================================================

def today_dir():
    folder = os.path.join(DATA_DIR, date.today().isoformat())
    os.makedirs(folder, exist_ok=True)
    return folder


def _get_csv_writer():
    hour = datetime.now().strftime("%H")
    path = os.path.join(today_dir(), f"smartgrid_data_c2_{hour}.csv")

    if csv_state["path"] != path or csv_state["file"] is None:
        if csv_state["file"] is not None:
            try:
                csv_state["file"].flush()
                csv_state["file"].close()
            except Exception:
                pass

        is_new = not os.path.exists(path)
        f = open(path, "a", newline="")
        w = csv.writer(f)
        if is_new:
            w.writerow(CSV_HEADER)
            f.flush()

        csv_state["path"] = path
        csv_state["file"] = f
        csv_state["writer"] = w
        csv_state["rows_since_flush"] = 0
        csv_state["last_flush"] = time.time()

    return csv_state["writer"]


def write_csv_row(row):
    writer = _get_csv_writer()
    writer.writerow(row)
    csv_state["rows_since_flush"] += 1

    now = time.time()
    if (
        csv_state["rows_since_flush"] >= CSV_FLUSH_EVERY
        or (now - csv_state["last_flush"]) >= CSV_FLUSH_INTERVAL
    ):
        csv_state["file"].flush()
        csv_state["rows_since_flush"] = 0
        csv_state["last_flush"] = now


def close_csv():
    with lock:
        if csv_state["file"] is not None:
            try:
                csv_state["file"].flush()
                csv_state["file"].close()
            except Exception:
                pass
            csv_state["file"] = None
            csv_state["writer"] = None


# =====================================================
# BOUNDED, ORDER-PRESERVING BATCH FORWARDER
# =====================================================

def forward_to_edge(data):
    with queue_lock:
        if len(send_queue) >= MAX_QUEUE_SIZE:
            dropped = send_queue.popleft()
            try:
                with open(OVERFLOW_PATH, "a") as f:
                    f.write(json.dumps(dropped) + "\n")
            except Exception as e:
                print("[OVERFLOW] Write error:", e)
        send_queue.append(data)


def batch_sender():
    backoff = BASE_SEND_INTERVAL

    while True:
        time.sleep(backoff)

        batch = []
        with queue_lock:
            while send_queue and len(batch) < MAX_BATCH_SIZE:
                batch.append(send_queue.popleft())

        if not batch:
            backoff = BASE_SEND_INTERVAL
            continue

        try:
            response = http_session.post(SERVER_URL, json=batch, timeout=5)
            if response.status_code != 200:
                raise RuntimeError(f"Edge server returned status {response.status_code}")

            print(f"[EDGE] Sent: {len(batch)} records | Status: {response.status_code}")
            backoff = BASE_SEND_INTERVAL

        except Exception as e:
            print(f"[EDGE] Send failed ({e}) | Re-queuing {len(batch)} records | Backoff: {min(backoff * 2, MAX_BACKOFF)}s")
            with queue_lock:
                # Re-insert at front in original chronological order
                for item in reversed(batch):
                    if len(send_queue) < MAX_QUEUE_SIZE:
                        send_queue.appendleft(item)
            backoff = min(backoff * 2, MAX_BACKOFF)


# =====================================================
# PER-DEVICE STALENESS MONITOR
# =====================================================

def staleness_monitor():
    while True:
        time.sleep(15)
        now = time.time()
        with lock:
            for dev_id, ts in last_seen.items():
                dtype = device_types.get(dev_id, "UNKNOWN")
                max_gap = EXPECTED_MAX_INTERVAL.get(dtype)
                if not max_gap:
                    continue
                gap = now - ts
                if gap > max_gap and dev_id not in stale_alerted:
                    print(f"[STALE] {dev_id} ({dtype}) silent for {gap:.1f}s (limit {max_gap}s)")
                    stale_alerted.add(dev_id)


# =====================================================
# SHARED PROCESSING (CoAP + MQTT)
# =====================================================

def process_and_store(data):
    device = data.get("device_id", "UNKNOWN")
    device_type = data.get("device_type", "UNKNOWN")
    receive_time = time.time()

    raw_dps = data.get("raw_dps")
    raw_dps_str = json.dumps(raw_dps) if isinstance(raw_dps, (dict, list)) else raw_dps

    with lock:
        if device in last_seen:
            actual_interval = round(receive_time - last_seen[device], 3)
        else:
            actual_interval = 0.0

        last_seen[device] = receive_time
        device_types[device] = device_type
        stale_alerted.discard(device)

        row = [
            datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
            device,
            data.get("cluster_id"),
            data.get("device_ip"),
            data.get("mac"),
            data.get("seq"),
            data.get("send_time"),
            data.get("protocol"),
            device_type,

            data.get("profile"),
            data.get("min_interval"),
            data.get("max_interval"),
            actual_interval,

            data.get("gas1"),
            data.get("gas2"),

            data.get("temperature1"),
            data.get("humidity1"),
            data.get("temperature2"),
            data.get("humidity2"),

            data.get("bulb_state"),
            data.get("mode"),
            data.get("brightness"),
            raw_dps_str,

            data.get("heart_rate"),
            data.get("systolic_bp"),
            data.get("diastolic_bp"),
            data.get("battery_pct"),

            data.get("event"),
        ]

        write_csv_row(row)

    print(
        f"[STORED] Device: {device} | Type: {device_type} "
        f"| Proto: {data.get('protocol')} | Seq: {data.get('seq')} "
        f"| Interval: {actual_interval}s"
    )

    enriched = data.copy()
    enriched.update({
        "receive_time": receive_time,
        "actual_interval": actual_interval,
    })

    forward_to_edge(enriched)


# =====================================================
# COAP INGESTION (DHT11 / MQ2 / Tuya Smart-Bulb Picos)
# =====================================================

class TelemetryResource(resource.Resource):

    async def render_post(self, request):
        try:
            data = json.loads(request.payload.decode())
            process_and_store(data)
        except Exception as e:
            print("CoAP Processing Error:", e)

        return aiocoap.Message(code=aiocoap.CHANGED)


def start_coap_server():

    async def _run():
        root = resource.Site()
        root.add_resource(["telemetry"], TelemetryResource())

        await aiocoap.Context.create_server_context(
            root, bind=(COAP_BIND_HOST, COAP_BIND_PORT)
        )

        print(f"CoAP server listening on {COAP_BIND_HOST}:{COAP_BIND_PORT}")
        await asyncio.get_event_loop().create_future()

    asyncio.run(_run())


# =====================================================
# MQTT INGESTION (R11M Smart Ring BLE Bridge)
# =====================================================

def on_connect(client, userdata, flags, reason_code, properties=None):
    print("MQTT Connected | Code:", reason_code)
    client.subscribe(MQTT_TOPIC)
    print("Subscribed to:", MQTT_TOPIC)


def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode())
        print("[MQTT]", msg.topic)
        process_and_store(payload)
    except Exception as e:
        print("MQTT Processing Error:", e)


def start_mqtt():
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    else:
        client = mqtt.Client()

    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
        client.loop_forever()
    except Exception as e:
        print("MQTT Connection Error:", e)


# =====================================================
# MAIN
# =====================================================

if __name__ == "__main__":

    print("==========================================")
    print("SMART GRID CLUSTER-2 AGGREGATOR (PI 5)")
    print("==========================================")
    print("Aggregator IP   :", AGGREGATOR_IP)
    print(f"CoAP listening  : {COAP_BIND_HOST}:{COAP_BIND_PORT}")
    print(f"MQTT Broker     : {MQTT_BROKER}:{MQTT_PORT}")
    print("MQTT Topic      :", MQTT_TOPIC)
    print("Edge Server     :", SERVER_URL)
    print("Data Folder     :", os.path.abspath(DATA_DIR))
    print("==========================================")

    threading.Thread(target=start_mqtt, daemon=True).start()
    threading.Thread(target=batch_sender, daemon=True).start()
    threading.Thread(target=staleness_monitor, daemon=True).start()

    try:
        start_coap_server()
    except KeyboardInterrupt:
        print("\nShutting down aggregator...")
    finally:
        close_csv()
