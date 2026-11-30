import network
import socket
import struct
import json
import time
import os
import hashlib
from aes_gcm import gcm_encrypt, gcm_decrypt
#time.sleep(4)

# --- CONFIGURATION ---
WIFI_SSID = "TP-Link_FC93"
WIFI_PASS = "21745638"

BULB_IP = "192.168.0.100"
DEVICE_ID = "eb2631dc1ac1882bce6yrz"
LOCAL_KEY = b"!.>gfTMfp<^/1c^^"

# Base Unix timestamp (Nov 26, 2026) so offline Pico W sends valid 't' values
BASE_EPOCH = 1795704240
BOOT_MS = time.ticks_ms()

def current_epoch():
    return BASE_EPOCH + (time.ticks_diff(time.ticks_ms(), BOOT_MS) // 1000)

# 1. Connect to Wi-Fi
wlan = network.WLAN(network.STA_IF)
wlan.active(True)
wlan.connect(WIFI_SSID, WIFI_PASS)
while not wlan.isconnected():
    time.sleep(0.5)
print("Connected! Pico IP:", wlan.ifconfig()[0])

# 2. HMAC-SHA256 Helper
def hmac_sha256(key, msg):
    block_size = 64
    if len(key) > block_size:
        key = hashlib.sha256(key).digest()
    key = key + b"\x00" * (block_size - len(key))
    o_key = bytes(x ^ 0x5C for x in key)
    i_key = bytes(x ^ 0x36 for x in key)
    return hashlib.sha256(o_key + hashlib.sha256(i_key + msg).digest()).digest()

# 3. Tuya v3.5 Session Class
class TuyaV35Bulb:
    def __init__(self, ip, dev_id, local_key):
        self.ip = ip
        self.dev_id = dev_id
        self.local_key = local_key
        self.sock = None
        self.seq = 1
        self.session_key = None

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
        header = raw[start+4:start+18]
        _, _, _, _, enc_len = struct.unpack(">BBIII", header)
        frame_end = start + 18 + enc_len
        iv = raw[start+18:start+30]
        ct = raw[start+30:frame_end-16]
        tag = raw[frame_end-16:frame_end]
        return gcm_decrypt(key, iv, ct, tag, aad=header)

    def connect(self):
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
        self.sock = socket.socket()
        self.sock.settimeout(5.0)
        self.sock.connect((self.ip, 6668))
        self.seq = 1

        # Step A: Client Nonce (Cmd 0x03)
        client_nonce = os.urandom(16)
        self.sock.send(self._pack_frame(0x03, client_nonce, self.local_key))

        # Step B: Receive Device Nonce + HMAC (Cmd 0x04)
        resp = self.sock.recv(1024)
        dec = self._unpack_frame(resp, self.local_key)
        body = dec[4:] if len(dec) >= 52 else dec
        dev_nonce = body[:16]
        dev_hmac = body[16:48]

        if hmac_sha256(self.local_key, client_nonce) != dev_hmac:
            raise ValueError("Device HMAC verification failed")

        # Step C: Send Device Nonce HMAC (Cmd 0x05)
        client_hmac = hmac_sha256(self.local_key, dev_nonce)
        self.sock.send(self._pack_frame(0x05, client_hmac, self.local_key))

        # Step D: Derive Session Key
        xor_nonce = bytes(a ^ b for a, b in zip(client_nonce, dev_nonce))
        ct_key, _ = gcm_encrypt(self.local_key, client_nonce[:12], xor_nonce)
        self.session_key = ct_key[:16]
        time.sleep(0.1) # Give bulb a moment to switch to the new session key
        print("Tuya v3.5 Session Established!")

    def set_dps(self, dps_dict):
        if not self.session_key:
            self.connect()
        payload_obj = {
            "protocol": 5,
            "t": current_epoch(),
            "data": {"dps": dps_dict}
        }
        raw_json = json.dumps(payload_obj).encode("utf-8")
        
        # Prepend required 15-byte Tuya v3.5 header before encrypting
        v35_payload = b"3.5" + (b"\x00" * 12) + raw_json
        
        frame = self._pack_frame(0x0D, v35_payload, self.session_key)
        self.sock.send(frame)
        try:
            ack = self.sock.recv(1024)
            print("ACK received:", len(ack), "bytes")
        except Exception as e:
            print("Sent (no ack):", e)

# --- TEST DIRECT CONTROL (STANDALONE PICO W) ---
bulb = TuyaV35Bulb(BULB_IP, DEVICE_ID, LOCAL_KEY)
bulb.connect()

bulb.set_dps({"20": True})                           # Turn ON
time.sleep(2)
bulb.set_dps({"21": "colour", "24": "000003e803e8"}) # Pure Red
time.sleep(2)
bulb.set_dps({"21": "white", "22": 800, "23": 0})    # Warm White 80%
time.sleep(2)
bulb.set_dps({"20": False})                          # Turn OFF