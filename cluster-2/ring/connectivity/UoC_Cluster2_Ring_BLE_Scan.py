import asyncio
from bleak import BleakScanner, BleakClient


async def scan_devices(timeout=10.0):
    print("Scanning for BLE devices for {} seconds...".format(timeout))
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)

    if not found:
        print("No BLE devices found. Make sure the ring is worn/awake and nearby.")
        return []

    # Sort by RSSI descending (closest/strongest signal first)
    sorted_items = sorted(
        found.values(),
        key=lambda x: x[1].rssi if x[1].rssi is not None else -999,
        reverse=True,
    )

    print("\nFound {} device(s) (sorted closest first):".format(len(sorted_items)))
    devices = []
    for i, (d, adv) in enumerate(sorted_items):
        print("  [{}] {}  MAC={}  RSSI={}".format(i, d.name or "(unnamed)", d.address, adv.rssi))
        devices.append(d)

    return devices

async def inspect_device(address):
    print("\nConnecting to", address, "...")

    async with BleakClient(address) as client:
        print("Connected:", client.is_connected)
        print("\nGATT services/characteristics:")

        for service in client.services:
            print("\n  Service:", service.uuid, "-", service.description)
            for char in service.characteristics:
                props = ",".join(char.properties)
                print("    Characteristic:", char.uuid, "-", char.description, "| properties:", props)

                if "read" in char.properties:
                    try:
                        value = await client.read_gatt_char(char.uuid)
                        print("      Current value (raw bytes):", value)
                    except Exception as e:
                        print("      (could not read:", e, ")")


async def main():
    devices = await scan_devices()

    if not devices:
        return

    print("\nEnter the index of your ring from the list above (or Ctrl+C to quit):")
    idx = int(input("> "))

    await inspect_device(devices[idx].address)

    print("\n--------------------------------------------------")
    print("Look for:")
    print("  Heart Rate Service     0000180d-0000-1000-8000-00805f9b34fb")
    print("  Heart Rate Measurement 00002a37-0000-1000-8000-00805f9b34fb")
    print("  Battery Service        0000180f-0000-1000-8000-00805f9b34fb")
    print("  Battery Level          00002a19-0000-1000-8000-00805f9b34fb")
    print("If you see these, UoC_Cluster2_Ring_Bridge.py will work as-is.")
    print("If instead you see only vendor-specific UUIDs (not matching the")
    print("Bluetooth SIG standard ones above), tell me what you found and")
    print("I'll adapt the bridge to those UUIDs instead.")
    print("--------------------------------------------------")


if __name__ == "__main__":
    asyncio.run(main())
