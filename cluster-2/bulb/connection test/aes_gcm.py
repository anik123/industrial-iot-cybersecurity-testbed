import struct
from cryptolib import aes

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
            yield int.from_bytes(data[i:i+16], "big")

    y = 0
    for b in blocks(aad):
        y = mul(y ^ b, h)
    for b in blocks(ct):
        y = mul(y ^ b, h)
    len_block = ((len(aad) * 8) << 64) | (len(ct) * 8)
    y = mul(y ^ len_block, h)
    return y.to_bytes(16, "big")

def gcm_encrypt(key, iv, plaintext, aad=b""):
    cipher = aes(key, 1) # ECB mode
    h = int.from_bytes(cipher.encrypt(b"\x00" * 16), "big")
    
    # J0 = IV || 0x00000001 (for 12-byte IV)
    j0 = iv + b"\x00\x00\x00\x01"
    s0 = cipher.encrypt(j0)
    
    # CTR mode encryption starting at J0 + 1
    ct = bytearray()
    counter = 2
    for i in range(0, len(plaintext), 16):
        block = plaintext[i:i+16]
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
    cipher = aes(key, 1)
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
        block = ciphertext[i:i+16]
        ctr_block = iv + struct.pack(">I", counter)
        keystream = cipher.encrypt(ctr_block)
        for a, b in zip(block, keystream):
            pt.append(a ^ b)
        counter += 1
    return bytes(pt)