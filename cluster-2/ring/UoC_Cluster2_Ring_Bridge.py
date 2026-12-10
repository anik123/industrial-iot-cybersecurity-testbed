import asyncio
import datetime
import json
import time

from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError
import paho.mqtt.client as mqtt


# =====================================================
# CONFIGURATION
# =====================================================

RING_MAC_ADDRESS = "57:67:23:AA:DE:13"

DEVICE_ID = "smart_ring_01"
CLUSTER_ID = "SG2"
DEVICE_TYPE = "smart_ring"

MQTT_BROKER = "localhost"
MQTT_PORT = 1883
MQTT_TOPIC = f"smartgrid/{CLUSTER_ID}/{DEVICE_ID}"

# YCBT & Standard Bluetooth SIG UUIDs
YCBT_CTRL_UUID = "be940001-7333-be46-b7ae-689e71722bd5"
YCBT_DATA_UUID = "be940003-7333-be46-b7ae-689e71722bd5"
HR_STD_UUID    = "00002a37-0000-1000-8000-00805f9b34fb"

RECONNECT_DELAY_SEC = 5
POLL_INTERVAL_SEC = 60


# =====================================================
# MQTT CLIENT
# =====================================================

if hasattr(mqtt, "CallbackAPIVersion"):
    mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
else:
    mqtt_client = mqtt.Client()

mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)
mqtt_client.loop_start()

seq = 0
ready_to_publish = False
state = {
    "heart_rate": None,
    "systolic_bp": None,
    "diastolic_bp": None,
    "battery_pct": None,
}


def publish_reading(event="reading"):
    global seq
    if not ready_to_publish:
        return

    seq += 1
    data = {
        "device_id": DEVICE_ID,
        "cluster_id": CLUSTER_ID,
        "device_ip": f"BLE:{RING_MAC_ADDRESS}",
        "mac": RING_MAC_ADDRESS,
        "seq": seq,
        "send_time": time.time(),
        "device_type": DEVICE_TYPE,
        "protocol": "BLE->MQTT",
        "heart_rate": state["heart_rate"],
        "systolic_bp": state["systolic_bp"],
        "diastolic_bp": state["diastolic_bp"],
        "battery_pct": state["battery_pct"],
        "event": event,
    }

    mqtt_client.publish(MQTT_TOPIC, json.dumps(data))
    print("Published:", data)


# =====================================================
# YCBT PROTOCOL HELPERS
# =====================================================

def ycbt_crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc = ((crc >> 8) | (crc << 8)) & 0xFFFF
        crc ^= b
        crc ^= (crc & 0xFF) >> 4
        crc ^= (crc << 12) & 0xFFFF
        crc ^= ((crc & 0xFF) << 5) & 0xFFFF
    return crc


def build_ycbt_packet(group: int, key: int, payload: bytes = b"") -> bytes:
    total_len = 4 + len(payload) + 2
    header = bytes([group, key, total_len & 0xFF, (total_len >> 8) & 0xFF])
    body = header + payload
    crc = ycbt_crc16(body)
    return body + bytes([crc & 0xFF, (crc >> 8) & 0xFF])


def build_time_payload() -> bytes:
    now = datetime.datetime.now()
    return bytes([
        now.year & 0xFF, (now.year >> 8) & 0xFF,
        now.month, now.day, now.hour, now.minute, now.second, now.weekday(),
    ])


async def send_cmd(client: BleakClient, group: int, key: int, payload: bytes = b""):
    try:
        await client.write_gatt_char(
            YCBT_CTRL_UUID, build_ycbt_packet(group, key, payload), response=False
        )
        await asyncio.sleep(0.4)
    except BleakError as e:
        print(f"[Warn] Write failed ({hex(group)} {hex(key)}): {e}")


# =====================================================
# BLE NOTIFICATION HANDLERS
# =====================================================

def handle_ycbt(_, data: bytearray):
    if len(data) < 6:
        return
    group, key = data[0], data[1]
    payload = data[4:-2]

    # Battery from Get Info (0x02 0x00)
    if group == 0x02 and key == 0x00 and len(payload) >= 6:
        state["battery_pct"] = payload[5]
        publish_reading(event="battery_read")

    # Blood Pressure + HR history records (0x05 0x17: [ts:4][flag:1][sbp:1][dbp:1][hr:1])
    elif group == 0x05 and key == 0x17 and len(payload) >= 8:
        updated = False
        for i in range(0, len(payload) - 7, 8):
            rec = payload[i:i + 8]
            sbp, dbp, hr_rec = rec[5], rec[6], rec[7]
            if sbp > 0 and dbp > 0:
                state["systolic_bp"] = sbp
                state["diastolic_bp"] = dbp
                updated = True
            if hr_rec > 0:
                state["heart_rate"] = hr_rec
                updated = True
        if updated:
            publish_reading(event="bp_hr_history_read")


def handle_hr(_, data: bytearray):
    if len(data) < 2:
        return
    flags = data[0]
    bpm = int.from_bytes(data[1:3], "little") if (flags & 0x01) else data[1]
    if bpm > 0:
        state["heart_rate"] = bpm
        publish_reading(event="heart_rate_notify")


# =====================================================
# MAIN BLE LOOP (auto-reconnect)
# =====================================================

async def run_bridge():
    global ready_to_publish

    while True:
        ready_to_publish = False
        try:
            print(f"Scanning for {RING_MAC_ADDRESS}...")
            device = await BleakScanner.find_device_by_address(RING_MAC_ADDRESS, timeout=15.0)
            if device is None:
                print(f"Ring not found. Retrying in {RECONNECT_DELAY_SEC} seconds...")
                await asyncio.sleep(RECONNECT_DELAY_SEC)
                continue

            print(f"Found {device.name or RING_MAC_ADDRESS}. Connecting...")
            async with BleakClient(device, timeout=20.0) as client:
                print("Connected:", client.is_connected)

                await client.start_notify(YCBT_CTRL_UUID, handle_ycbt)
                await client.start_notify(YCBT_DATA_UUID, handle_ycbt)
                await client.start_notify(HR_STD_UUID, handle_hr)

                # Match exact read_ring.py initialization sequence
                await send_cmd(client, 0x02, 0x00, b"GC")
                await send_cmd(client, 0x01, 0x00, build_time_payload())
                await send_cmd(client, 0x05, 0x08)
                await send_cmd(client, 0x03, 0x09, bytes([0x01, 0x01]))

                # Publish initial populated state once battery, BP, and HR have settled
                ready_to_publish = True
                publish_reading(event="initial_sync")
                print("Streaming HR, Blood Pressure & Battery to MQTT...")

                elapsed = 0
                try:
                    while client.is_connected:
                        await asyncio.sleep(1.0)
                        elapsed += 1
                        if elapsed >= POLL_INTERVAL_SEC:
                            await send_cmd(client, 0x02, 0x00, b"GC")
                            await send_cmd(client, 0x05, 0x08)
                            elapsed = 0
                finally:
                    if client.is_connected:
                        await send_cmd(client, 0x03, 0x09, bytes([0x00, 0x01]))

        except Exception as e:
            print("BLE connection error:", e)

        print(f"Reconnecting in {RECONNECT_DELAY_SEC} seconds...")
        await asyncio.sleep(RECONNECT_DELAY_SEC)


if __name__ == "__main__":
    print("==========================================")
    print("CLUSTER-2 SMART RING BLE BRIDGE")
    print("==========================================")
    print("Ring MAC   :", RING_MAC_ADDRESS)
    print("MQTT Topic :", MQTT_TOPIC)
    print("==========================================")

    try:
        asyncio.run(run_bridge())
    except KeyboardInterrupt:
        print("\nStopping bridge...")
    finally:
        mqtt_client.loop_stop()
        mqtt_client.disconnect()