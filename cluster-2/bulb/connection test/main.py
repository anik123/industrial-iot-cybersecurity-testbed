import gc
import hashlib
import json
import network
import os
import socket
import struct
import time
from cryptolib import aes

# --- CONFIGURATION ---
WIFI_SSID = "YOUR__WIFI_SSID"
WIFI_PASS = "YOUR_WIFI_PASSWORD"

BULB_IP = "192.168.0.100"
DEVICE_ID = "YOUR_DEVICE_ID"
LOCAL_KEY = b"YOUR__KEY"

# Base Unix timestamp so offline Pico W sends valid 't' values without NTP
BASE_EPOCH = 1796900000
BOOT_MS = time.ticks_ms()


def current_epoch():
    return BASE_EPOCH + (time.ticks_diff(time.ticks_ms(), BOOT_MS) // 1000)


# --- PURE-PYTHON AES-128-GCM ---
def _ghash(h, aad, ct):
    def mul(x, y):
        z = 0
        for i in range(127, -1, -1):
            if (y >> i) & 1:
                z ^= x
            x = (x >> 1) ^ (0xE1000000000000000000000000000000 if x & 1 else 0)
        return z

    def blocks(data):
        rem = len(data) % 16
        if rem:
            data += b"\x00" * (16 - rem)
        for i in range(0, len(data), 16):
            yield int.from_bytes(data[i:i + 16], "big")

    y = 0
    for b in blocks(aad):
        y = mul(y ^ b, h)
    for b in blocks(ct):
        y = mul(y ^ b, h)
    len_block = ((len(aad) * 8) << 64) | (len(ct) * 8)
    y = mul(y ^ len_block, h)
    return y.to_bytes(16, "big")


def gcm_encrypt(key, iv, plaintext, aad=b""):
    cipher = aes(key, 1)  # AES-128-ECB
    h = int.from_bytes(cipher.encrypt(b"\x00" * 16), "big")
    j0 = iv + b"\x00\x00\x00\x01"
    s0 = cipher.encrypt(j0)

    ct = bytearray()
    counter = 2
    for i in range(0, len(plaintext), 16):
        block = plaintext[i:i + 16]
        ctr_block = iv + struct.pack(">I", counter)
        keystream = cipher.encrypt(ctr_block)
        for a, b in zip(block, keystream):
            ct.append(a ^ b)
        counter += 1

    ct_bytes = bytes(ct)
    ghash_val = _ghash(h, aad, ct_bytes)
    tag = bytes(a ^ b for a, b in zip(ghash_val, s0))
    return ct_bytes, tag


def gcm_decrypt(key, iv, ciphertext, tag, aad=b""):
    cipher = aes(key, 1)  # AES-128-ECB
    h = int.from_bytes(cipher.encrypt(b"\x00" * 16), "big")
    j0 = iv + b"\x00\x00\x00\x01"
    s0 = cipher.encrypt(j0)

    ghash_val = _ghash(h, aad, ciphertext)
    expected_tag = bytes(a ^ b for a, b in zip(ghash_val, s0))
    if tag != expected_tag:
        raise ValueError("GCM authentication tag mismatch")

    pt = bytearray()
    counter = 2
    for i in range(0, len(ciphertext), 16):
        block = ciphertext[i:i + 16]
        ctr_block = iv + struct.pack(">I", counter)
        keystream = cipher.encrypt(ctr_block)
        for a, b in zip(block, keystream):
            pt.append(a ^ b)
        counter += 1
    return bytes(pt)


# --- NETWORK & CRYPTO HELPERS ---
def connect_wifi(ssid, password):
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print("Connecting to Wi-Fi...")
        wlan.connect(ssid, password)
        while not wlan.isconnected():
            time.sleep(0.5)
    print("Connected! Pico IP:", wlan.ifconfig()[0])
    return wlan


def hmac_sha256(key, msg):
    block_size = 64
    if len(key) > block_size:
        key = hashlib.sha256(key).digest()
    key = key + b"\x00" * (block_size - len(key))
    o_key = bytes(x ^ 0x5C for x in key)
    i_key = bytes(x ^ 0x36 for x in key)
    return hashlib.sha256(o_key + hashlib.sha256(i_key + msg).digest()).digest()


# --- TUYA v3.5 CONTROLLER ---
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
        header = raw[start + 4:start + 18]
        _, _, _, _, enc_len = struct.unpack(">BBIII", header)
        frame_end = start + 18 + enc_len
        iv = raw[start + 18:start + 30]
        ct = raw[start + 30:frame_end - 16]
        tag = raw[frame_end - 16:frame_end]
        return gcm_decrypt(key, iv, ct, tag, aad=header)

    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
        self.session_key = None

    def connect(self, retries=5, retry_delay=3):
        for attempt in range(1, retries + 1):
            try:
                self.close()
                self.sock = socket.socket()
                self.sock.settimeout(5.0)
                self.sock.connect((self.ip, 6668))
                self.seq = 1

                # Step A: Send Client Nonce (Cmd 0x03)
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
                time.sleep(0.1)
                gc.collect()
                print("Tuya v3.5 Session Established!")
                return
            except Exception as e:
                print("Connect attempt", attempt, "failed:", e)
                self.close()
                time.sleep(retry_delay)
        raise RuntimeError("Could not connect to bulb after retries")

    def set_dps(self, dps_dict):
        if not self.session_key:
            self.connect()

        payload_obj = {
            "protocol": 5,
            "t": current_epoch(),
            "data": {"dps": dps_dict},
        }
        raw_json = json.dumps(payload_obj).encode("utf-8")

        # Prepend required 15-byte Tuya v3.5 version header
        v35_payload = b"3.5" + (b"\x00" * 12) + raw_json
        frame = self._pack_frame(0x0D, v35_payload, self.session_key)

        try:
            self.sock.send(frame)
            ack = self.sock.recv(1024)
            print("ACK received:", len(ack), "bytes")
        except OSError as e:
            print("Socket error, reconnecting:", e)
            self.connect()
            frame = self._pack_frame(0x0D, v35_payload, self.session_key)
            self.sock.send(frame)
            ack = self.sock.recv(1024)
            print("ACK received after reconnect:", len(ack), "bytes")
        finally:
            gc.collect()


# --- MAIN DEMO ---
if __name__ == "__main__":
    connect_wifi(WIFI_SSID, WIFI_PASS)

    bulb = TuyaV35Bulb(BULB_IP, DEVICE_ID, LOCAL_KEY)
    bulb.connect()

    bulb.set_dps({"20": True})                               # Turn ON
    time.sleep(2)
    bulb.set_dps({"21": "colour", "24": "000003e803e8"})