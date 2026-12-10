
import urandom



VERSION = 1

TYPE_CON = 0
TYPE_NON = 1
TYPE_ACK = 2
TYPE_RST = 3

CODE_POST = 0x02   # 0.02
CODE_PUT = 0x03    # 0.03

OPT_URI_PATH = 11

_msg_id = 0


def _next_msg_id():
    global _msg_id
    _msg_id = (_msg_id + 1) & 0xFFFF
    return _msg_id


def _random_token(n=2):
    return bytes(urandom.getrandbits(8) for _ in range(n))


def _encode_uri_path_options(path):
    

    segments = [seg for seg in path.split("/") if seg]

    out = bytearray()
    prev_opt_num = 0

    for seg in segments:
        delta = OPT_URI_PATH - prev_opt_num
        length = len(seg)

        
        if delta > 12 or length > 12:
            raise ValueError("coap_lite: option delta/length too large for this minimal encoder")

        out.append((delta << 4) | length)
        out.extend(seg.encode())

        prev_opt_num = OPT_URI_PATH

    return bytes(out)


def _build_message(msg_type, code, path, payload, token):
    tkl = len(token)
    msg_id = _next_msg_id()

    header = bytearray(4)
    header[0] = (VERSION << 6) | (msg_type << 4) | tkl
    header[1] = code
    header[2] = (msg_id >> 8) & 0xFF
    header[3] = msg_id & 0xFF

    options = _encode_uri_path_options(path)

    packet = bytearray()
    packet.extend(header)
    packet.extend(token)
    packet.extend(options)

    if payload:
        packet.append(0xFF)  # payload marker
        packet.extend(payload)

    return bytes(packet), msg_id


def send_non(sock, addr, path, payload, code=CODE_POST):
    
    token = _random_token()
    packet, _ = _build_message(TYPE_NON, code, path, payload, token)
    sock.sendto(packet, addr)


def send_con(sock, addr, path, payload, code=CODE_POST, timeout_ms=2000, retries=1):
    


    token = _random_token()
    packet, msg_id = _build_message(TYPE_CON, code, path, payload, token)

    attempt = 0
    while attempt <= retries:
        sock.sendto(packet, addr)
        sock.settimeout(timeout_ms / 1000.0)

        try:
            resp, _ = sock.recvfrom(64)
        except OSError:
            attempt += 1
            continue

        if len(resp) >= 4:
            resp_mid = (resp[2] << 8) | resp[3]
            resp_type = (resp[0] >> 4) & 0x3
            if resp_mid == msg_id and resp_type == TYPE_ACK:
                return True

        attempt += 1

    return False
