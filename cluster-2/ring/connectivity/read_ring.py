import asyncio
import datetime
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError

RING_MAC = "57:67:23:AA:DE:13"

YCBT_CTRL_UUID = "be940001-7333-be46-b7ae-689e71722bd5"
YCBT_DATA_UUID = "be940003-7333-be46-b7ae-689e71722bd5"
HR_STD_UUID    = "00002a37-0000-1000-8000-00805f9b34fb"

state = {
    "hr": None,
    "sbp": None,
    "dbp": None,
    "battery": None,
}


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


def handle_ycbt(_, data: bytearray):
    if len(data) < 6:
        return
    group, key = data[0], data[1]
    payload = data[4:-2]

    # Battery from Get Info (0x02 0x00)
    if group == 0x02 and key == 0x00 and len(payload) >= 6:
        state["battery"] = payload[5]

    # Blood Pressure + HR history records (0x05 0x17, 8 bytes per record)
    elif group == 0x05 and key == 0x17 and len(payload) >= 8:
        for i in range(0, len(payload) - 7, 8):
            rec = payload[i:i + 8]
            sbp, dbp = rec[5], rec[6]
            if sbp > 0 and dbp > 0:
                state["sbp"] = sbp
                state["dbp"] = dbp


def handle_hr(_, data: bytearray):
    if len(data) < 2:
        return
    flags = data[0]
    bpm = int.from_bytes(data[1:3], "little") if (flags & 0x01) else data[1]
    if bpm > 0:
        state["hr"] = bpm


async def send_cmd(client, group, key, payload=b""):
    try:
        await client.write_gatt_char(
            YCBT_CTRL_UUID, build_ycbt_packet(group, key, payload), response=False
        )
        await asyncio.sleep(0.4)
    except BleakError as e:
        print(f"[Warn] Write failed: {e}")


async def main():
    print(f"Scanning for {RING_MAC}...")
    device = await BleakScanner.find_device_by_address(RING_MAC, timeout=15.0)
    if device is None:
        print("Ring not found. Wake it briefly on the charger and retry.")
        return

    print(f"Found {device.name or RING_MAC}. Connecting...")
    async with BleakClient(device, timeout=20.0) as client:
        print("Connected:", client.is_connected)

        await client.start_notify(YCBT_CTRL_UUID, handle_ycbt)
        await client.start_notify(YCBT_DATA_UUID, handle_ycbt)
        await client.start_notify(HR_STD_UUID, handle_hr)

        # Initialize: Battery -> Time Sync -> Blood Pressure History -> Live HR
        await send_cmd(client, 0x02, 0x00, b"GC")
        await send_cmd(client, 0x01, 0x00, build_time_payload())
        await send_cmd(client, 0x05, 0x08)
        await send_cmd(client, 0x03, 0x09, bytes([0x01, 0x01]))

        print("\nStreaming HR, Blood Pressure & Battery (Ctrl+C to stop):\n")
        line_num = 1
        try:
            while client.is_connected:
                # Refresh Battery and Blood Pressure every 60 seconds
                if line_num % 60 == 0:
                    await send_cmd(client, 0x02, 0x00, b"GC")
                    await send_cmd(client, 0x05, 0x08)

                ts  = datetime.datetime.now().strftime("%H:%M:%S")
                hr  = f"{state['hr']} BPM" if state["hr"] is not None else "--"
                bp  = f"{state['sbp']}/{state['dbp']} mmHg" if state["sbp"] is not None else "--"
                bat = f"{state['battery']}%" if state["battery"] is not None else "--"

                print(f"Line {line_num} | {ts} | HR: {hr} | BP: {bp} | Battery: {bat}")
                line_num += 1
                await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            pass
        finally:
            if client.is_connected:
                await send_cmd(client, 0x03, 0x09, bytes([0x00, 0x01]))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped.")
