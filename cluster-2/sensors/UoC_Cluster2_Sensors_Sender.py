from machine import ADC, Pin
import network
import socket
import time
import json
import random
import ubinascii
import ntptime
import dht

import coap_lite


SSID = "TP-Link_FC93"
PASSWORD = "21745638"

GATEWAY = "192.168.0.1"

# Cluster-2 Aggregator (also acts as local NTP source)
AGGREGATOR_IP = "192.168.0.23"
COAP_PORT = 5683
COAP_PATH = "telemetry"


# =====================================================
# DEVICE CONFIGURATION
# CHANGE THESE FOR EACH PICO
# =====================================================

DEVICE_ID = "pico_c2_01"
CLUSTER_ID = "SG2"

# OPTIONS: "two_temp" / "two_gas"
SENSOR_MODE = "two_temp"

STATIC_IP = "192.168.0.213"
SUBNET_MASK = "255.255.255.0"
DNS_SERVER = "192.168.0.1"   # no real DNS on this isolated network; harmless placeholder



PROFILE = "steady"

PROFILE_INTERVALS = {
    "steady": (8, 12),
}


# =====================================================
# WIFI + STATIC IP  (no internet gateway reachable)
# =====================================================

wlan = network.WLAN(network.STA_IF)
wlan.active(True)

wlan.ifconfig((
    STATIC_IP,
    SUBNET_MASK,
    GATEWAY,
    DNS_SERVER
))

print("Connecting to Cluster-2 WiFi...")

wlan.connect(SSID, PASSWORD)

while not wlan.isconnected():
    time.sleep(1)

print("WiFi Connected")
print("Network Configuration:", wlan.ifconfig())



try:
    ntptime.host = AGGREGATOR_IP
    ntptime.settime()
    print("RTC synchronized using local Aggregator NTP")

except Exception as e:
    print("NTP unavailable (expected if aggregator NTP not yet running). Continuing:", e)


# =====================================================
# DEVICE MAC ADDRESS
# =====================================================

DEVICE_MAC = ubinascii.hexlify(wlan.config("mac"), ":").decode()

print("Device ID:", DEVICE_ID)
print("Device IP:", STATIC_IP)
print("Device MAC:", DEVICE_MAC)
print("Sensor Mode:", SENSOR_MODE)

time.sleep(2)


# =====================================================
# UDP SOCKET FOR COAP
# =====================================================

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
aggregator_addr = (AGGREGATOR_IP, COAP_PORT)


# =====================================================
# SENSOR INITIALIZATION
# =====================================================

if SENSOR_MODE == "two_temp":
    temp_sensor1 = dht.DHT11(Pin(16))
    temp_sensor2 = dht.DHT11(Pin(17))
    print("Two temperature sensors initialized")

elif SENSOR_MODE == "two_gas":
    gas_sensor1 = ADC(Pin(28))
    gas_sensor2 = ADC(Pin(27))
    print("Two gas sensors initialized")

else:
    raise ValueError("Invalid SENSOR_MODE")


# =====================================================
# SEQUENCE COUNTER
# =====================================================

seq = 0


# =====================================================
# MAIN SENSOR LOOP
# =====================================================

while True:

    try:

        min_t, max_t = PROFILE_INTERVALS[PROFILE]
        sleep_time = random.randint(min_t, max_t)

        seq += 1

        data = {
            "device_id": DEVICE_ID,
            "cluster_id": CLUSTER_ID,
            "device_ip": STATIC_IP,
            "mac": DEVICE_MAC,
            "seq": seq,
            "send_time": time.time(),
            "device_type": SENSOR_MODE,
            "protocol": "CoAP",
            "profile": PROFILE,
            "min_interval": min_t,
            "max_interval": max_t,
        }

        if SENSOR_MODE == "two_temp":

            try:
                temp_sensor1.measure()
                data["temperature1"] = temp_sensor1.temperature()
                data["humidity1"] = temp_sensor1.humidity()

                time.sleep(1)

                temp_sensor2.measure()
                data["temperature2"] = temp_sensor2.temperature()
                data["humidity2"] = temp_sensor2.humidity()

            except Exception as e:
                print("Temperature Sensor Error:", e)

        elif SENSOR_MODE == "two_gas":

            gas1 = gas_sensor1.read_u16() * 3.3 / 65535
            gas2 = gas_sensor2.read_u16() * 3.3 / 65535

            data["gas1"] = round(gas1, 4)
            data["gas2"] = round(gas2, 4)

        # =================================================
        # COAP SEND -- non-confirmable, fire-and-forget.
        # No broker, no session, no ack. One UDP datagram.
        # =================================================

        payload = json.dumps(data).encode()
        coap_lite.send_non(sock, aggregator_addr, COAP_PATH, payload)

        print("--------------------------------")
        print("Sent (CoAP NON):", data)
        print("--------------------------------")

    except Exception as e:
        print("Sender Error:", e)

    print("Sleeping:", sleep_time, "seconds")
    time.sleep(sleep_time)
