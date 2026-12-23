import network
import socket
import struct
import time
import json
import os
import hashlib
import random
import ubinascii
import ntptime

import coap_lite
from aes_gcm import gcm_encrypt, gcm_decrypt


# =====================================================
# NETWORK & AGGREGATOR CONFIGURATION
# =====================================================

SSID = "TP-Link_FC93"
PASSWORD = "21745638"

# Cluster-2 subnet
STATIC_IP = "192.168.0.225"
SUBNET_MASK = "255.255.255.0"
GATEWAY = "192.168.0.1"
DNS_SERVER = "192.168.0.1"

AGGREGATOR_IP = "192.168.0.23"
COAP_PORT = 5683
COAP_PATH = "telemetry"


# =====================================================
# DEVICE & TUYA BULB CONFIGURATION
# =====================================================

DEVICE_ID = "pico_c2_bulb_01"
CLUSTER_ID = "SG2"
DEVICE_TYPE = "smart_bulb"

BULB_IP = "192.168.0.104"
TUYA_DEV_ID = "ebb2cc162e0c36064be3je"
TUYA_LOCAL_KEY = b"9|{ZnKFOLa1!lV{:"

HEARTBEAT_MIN = 2
HEARTBEAT_MAX = 4

# Fallback epoch if local Aggregator NTP is unreachable
BASE_EPOCH = 1795704240
BOOT_MS = time.ticks_ms()


def current_epoch():
    now = time.time()
    if now > 1700000000:
        return now
    return BASE_EPOCH + (time.ticks_diff(time.ticks_ms(), BOOT_MS) // 1000)


# =====================================================
# WIFI + STATIC IP
# =====================================================

wlan = network.WLAN(network.STA_IF)
wlan.active(True)


def ensure_wifi():
    if wlan.isconnected():
        return
    wlan.ifconfig((STATIC_IP, SUBNET_MASK, GATEWAY, DNS_SERVER))
    print("Connecting to Cluster-2 WiFi...")
    wlan.connect(SSID, PASSWORD)
    while not wlan.isconnected():
        time.sleep(0.5)
    print("WiFi Connected:", wlan.ifconfig())


ensure_wifi()


# =====================================================
# NTP (local aggregator only, no internet available)
# =====================================================

try:
    ntptime.host = AGGREGATOR_IP
    ntptime.settime()
    print("RTC synchronized using local Aggregator NTP")
except Exception as e:
    print("NTP unavailable, using fallback epoch:", e)


DEVICE_MAC = ubinascii.hexlify(wlan.config("mac"), ":").decode()
print("Device ID:", DEVICE_ID, "| IP:", STATIC_IP, "| MAC:", DEVICE_MAC)


# =====================================================
# TUYA v3.5 CLIENT (READ-ONLY TELEMETRY POLLING)
# =====================================================

def hmac_sha256(key, msg):
    block_size = 64
    if len(key) > block_size:
        key = hashlib.sha256(key).digest()
    key = key + b"\x00" * (block_size - len(key))
    o_key = bytes(x ^ 0x5C for x in key)
    i_key = bytes(x ^ 0x36 for x in key)
    return hashlib.sha256(o_key + hashlib.sha256(i_key + msg).digest()).digest()


class TuyaV35Bulb:
    def __init__(self, ip, dev_id, local_key):
        self.ip = ip
        self.dev_id = dev_id
        self.local_key = local_key
        self.sock = None
        self.seq = 1
        self.session_key = None

    def close(self):
        self.session_key = None
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def _pack_frame(self, cmd, payload, key):
        iv = os.urandom(12)
        enc_len = 12 + len(payload) + 16
        header = struct.pack(">BBIII", 0x00, 0x00, self.seq, cmd, enc_len)
        self.seq += 1
        ct, tag = gcm_encrypt(key, iv, payload, aad=header)
        return b"\x00\x00\x66\x99" + header + iv + ct + tag + b"\x00\x00\x99\x66"

    def _unpack_frame(self, raw, key):
        start = raw.find(b"\x00\x00\x66\x99")
        if start == -1 or len(raw) < start + 46:
            raise ValueError("Invalid v3.5 frame")
        header = raw[start + 4 : start + 18]
        _, _, _, _, enc_len = struct.unpack(">BBIII", header)
        frame_end = start + 18 + enc_len
        if len(raw) < frame_end:
            raise ValueError("Truncated v3.5 frame")
        iv = raw[start + 18 : start + 30]
        ct = raw[start + 30 : frame_end - 16]
        tag = raw[frame_end - 16 : frame_end]
        return gcm_decrypt(key, iv, ct, tag, aad=header)

    def connect(self):
        self.close()
        self.sock = socket.socket()
        self.sock.settimeout(3.0)
        self.sock.connect((self.ip, 6668))
        self.seq = 1

        # Step A: Client Nonce (Cmd 0x03)
        client_nonce = os.urandom(16)
        self.sock.send(self._pack_frame(0x03, client_nonce, self.local_key))

        # Step B: Device Nonce + HMAC (Cmd 0x04)
        resp = self.sock.recv(1024)
        dec = self._unpack_frame(resp, self.local_key)
        body = dec[4:] if len(dec) >= 52 else dec
        dev_nonce = body[:16]
        dev_hmac = body[16:48]

        if hmac_sha256(self.local_key, client_nonce) != dev_hmac:
            raise ValueError("Device HMAC verification failed")

        # Step C: Client HMAC (Cmd 0x05)
        client_hmac = hmac_sha256(self.local_key, dev_nonce)
        self.sock.send(self._pack_frame(0x05, client_hmac, self.local_key))

        # Step D: Derive Session Key
        xor_nonce = bytes(a ^ b for a, b in zip(client_nonce, dev_nonce))
        ct_key, _ = gcm_encrypt(self.local_key, client_nonce[:12], xor_nonce)
        self.session_key = ct_key[:16]
        time.sleep(0.1)
        print("Tuya v3.5 Session Established with", self.ip)

    def _query_cmd(self, cmd, payload_dict, add_header=True):
        raw_json = json.dumps(payload_dict).encode("utf-8")
        payload = (b"3.5" + (b"\x00" * 12) + raw_json) if add_header else raw_json
        self.sock.send(self._pack_frame(cmd, payload, self.session_key))

        raw = self.sock.recv(1024)
        dec = self._unpack_frame(raw, self.session_key)
        json_start = dec.find(b"{")
        if json_start == -1:
            #print("RAW DEC (cmd", hex(cmd), "):", repr(dec))
            return {}

        parsed = json.loads(dec[json_start:].decode("utf-8"))
        return parsed.get("dps", parsed.get("data", {}).get("dps", {}))

    def get_dps(self):
        if not self.session_key:
            self.connect()

        # 1. Tuya v3.5 DP_QUERY_NEW (0x10) with {"data": {"dps": {}}} (no 3.5 header)
        dps = self._query_cmd(0x10, {"data": {"dps": {}}}, add_header=False)
        if dps:
            print("SUCCESS via 0x10 {\"data\":{\"dps\":{}}}")
            return dps

        # 2. Tuya v3.5 DP_QUERY_NEW (0x10) with protocol 5 wrapper (no 3.5 header)
        q5 = {"protocol": 5, "t": current_epoch(), "data": {"dps": {}}}
        dps = self._query_cmd(0x10, q5, add_header=False)
        if dps:
            print("SUCCESS via 0x10 protocol:5")
            return dps

        # 3. UPDATEDPS (0x12) asking the bulb to report DPs 20-24 (no 3.5 header)
        dps = self._query_cmd(0x12, {"dpId": [20, 21, 22, 23, 24]}, add_header=False)
        if dps:
            print("SUCCESS via 0x12 UPDATEDPS")
            return dps

        # 4. device22-style query via CONTROL_NEW (0x0D) with null DPs (with 3.5 header)
        q_null = {
            "protocol": 5,
            "t": current_epoch(),
            "data": {"dps": {"20": None, "21": None, "22": None, "23": None, "24": None}},
        }
        dps = self._query_cmd(0x0D, q_null, add_header=True)
        if dps:
            print("SUCCESS via 0x0D null DPs")
            return dps

        return {}


# =====================================================
# MAIN TELEMETRY LOOP (BULB -> PICO -> PI AGGREGATOR)
# =====================================================

coap_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
aggregator_addr = (AGGREGATOR_IP, COAP_PORT)
bulb = TuyaV35Bulb(BULB_IP, TUYA_DEV_ID, TUYA_LOCAL_KEY)

# Retain last known state; default brightness to 100% when bulb is on if DP 22 is omitted
last_bulb_on = False
last_brightness = 100
last_mode = "white"
seq = 0

while True:
    try:
        ensure_wifi()
        seq += 1

        dps = bulb.get_dps()

        # DP "20": Power (bool), DP "21": Mode ("white"/"colour"), DP "22": Brightness (10..1000)
        if "20" in dps:
            last_bulb_on = bool(dps["20"])
        if "21" in dps:
            last_mode = dps["21"]
        if "22" in dps:
            # Scale Tuya 10-1000 brightness down to 1-100%
            last_brightness = max(1, min(100, round(int(dps["22"]) / 10)))

        effective_brightness = last_brightness if last_bulb_on else 0

        data = {
            "device_id": DEVICE_ID,
            "cluster_id": CLUSTER_ID,
            "device_ip": STATIC_IP,
            "mac": DEVICE_MAC,
            "seq": seq,
            "send_time": current_epoch(),
            "device_type": DEVICE_TYPE,
            "protocol": "CoAP",
            "bulb_state": "on" if last_bulb_on else "off",
            "mode": last_mode,
            "brightness": effective_brightness,
            "raw_dps": dps,
        }

        payload = json.dumps(data).encode()
        coap_lite.send_non(coap_sock, aggregator_addr, COAP_PATH, payload)
        print("Heartbeat (CoAP NON):", data)

    except Exception as e:
        print("Bulb Poll / CoAP Error:", e)
        # Force fresh Tuya TCP handshake on next iteration
        bulb.close()

    time.sleep(random.randint(HEARTBEAT_MIN, HEARTBEAT_MAX))
