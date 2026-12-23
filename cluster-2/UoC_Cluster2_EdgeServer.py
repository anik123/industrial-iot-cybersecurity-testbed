"""
Install:
    pip3 install fastapi "uvicorn[standard]"
"""

import csv
import json
import os
import sqlite3
import threading
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import FastAPI, HTTPException, Request


# =====================================================
# CONFIGURATION
# =====================================================

DATA_DIR = "edge_data_c2"
DB_PATH = os.path.join(DATA_DIR, "smartgrid_edge_c2.db")

EDGE_IP = "192.168.0.121"
HOST = "0.0.0.0"
PORT = 8000

API_KEY: Optional[str] = None


CSV_HEADER = [
    "receive_timestamp_edge",

    "device_id",
    "cluster_id",
    "device_ip",
    "mac",

    "seq",
    "send_time",
    "receive_time_aggregator",
    "actual_interval",

    "protocol",
    "device_type",

    "profile",
    "min_interval",
    "max_interval",

    "gas1",
    "gas2",

    "temperature1",
    "humidity1",
    "temperature2",
    "humidity2",

    "bulb_state",
    "mode",
    "brightness",
    "raw_dps",

    "heart_rate",
    "systolic_bp",
    "diastolic_bp",
    "battery_pct",

    "event",
]


# =====================================================
# GLOBALS
# =====================================================

lock = threading.Lock()
total_received = 0
latest_by_device: Dict[str, Dict[str, Any]] = {}

os.makedirs(DATA_DIR, exist_ok=True)

app = FastAPI(title="Smart Grid Cluster-2 Edge Server")


# =====================================================
# PERSISTENT SQLITE SETUP (WAL MODE + INDEX)
# =====================================================

db_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
db_conn.execute("PRAGMA journal_mode=WAL;")
db_conn.execute("PRAGMA synchronous=NORMAL;")


def init_db():
    db_conn.execute("""
        CREATE TABLE IF NOT EXISTS readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            receive_timestamp_edge TEXT,
            device_id TEXT,
            cluster_id TEXT,
            device_ip TEXT,
            mac TEXT,
            seq INTEGER,
            send_time REAL,
            receive_time_aggregator REAL,
            actual_interval REAL,
            protocol TEXT,
            device_type TEXT,
            profile TEXT,
            min_interval REAL,
            max_interval REAL,
            gas1 REAL,
            gas2 REAL,
            temperature1 REAL,
            humidity1 REAL,
            temperature2 REAL,
            humidity2 REAL,
            bulb_state TEXT,
            mode TEXT,
            brightness INTEGER,
            raw_dps TEXT,
            heart_rate INTEGER,
            systolic_bp INTEGER,
            diastolic_bp INTEGER,
            battery_pct INTEGER,
            event TEXT,
            raw_json TEXT
        )
    """)
    db_conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_readings_device_time
        ON readings (device_id, send_time)
    """)
    db_conn.commit()


def insert_rows(rows):
    db_conn.executemany("""
        INSERT INTO readings (
            receive_timestamp_edge, device_id, cluster_id, device_ip, mac,
            seq, send_time, receive_time_aggregator, actual_interval,
            protocol, device_type, profile, min_interval, max_interval,
            gas1, gas2, temperature1, humidity1, temperature2, humidity2,
            bulb_state, mode, brightness, raw_dps,
            heart_rate, systolic_bp, diastolic_bp, battery_pct,
            event, raw_json
        ) VALUES (
            ?,?,?,?,?,
            ?,?,?,?,
            ?,?,
            ?,?,?,
            ?,?,
            ?,?,?,?,
            ?,?,?,?,
            ?,?,?,?,
            ?,?
        )
    """, rows)
    db_conn.commit()


init_db()


# =====================================================
# BATCHED CSV STORAGE (hourly files)
# =====================================================

def today_dir():
    folder = os.path.join(DATA_DIR, date.today().isoformat())
    os.makedirs(folder, exist_ok=True)
    return folder


def current_csv_path():
    hour = datetime.now().strftime("%H")
    return os.path.join(today_dir(), f"edge_data_c2_{hour}.csv")


def write_csv_batch(csv_rows: List[List[Any]]):
    path = current_csv_path()
    is_new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(CSV_HEADER)
        writer.writerows(csv_rows)


def build_record(data: Dict[str, Any], receive_ts_edge: str):
    raw_dps = data.get("raw_dps")
    raw_dps_str = json.dumps(raw_dps) if isinstance(raw_dps, (dict, list)) else raw_dps

    row = [
        receive_ts_edge,

        data.get("device_id"),
        data.get("cluster_id"),
        data.get("device_ip"),
        data.get("mac"),

        data.get("seq"),
        data.get("send_time"),
        data.get("receive_time"),
        data.get("actual_interval"),

        data.get("protocol"),
        data.get("device_type"),

        data.get("profile"),
        data.get("min_interval"),
        data.get("max_interval"),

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

    sqlite_row = tuple(row) + (json.dumps(data),)
    return row, sqlite_row


# =====================================================
# INGEST ENDPOINT
# =====================================================

@app.post("/ingest")
async def ingest(request: Request):
    global total_received

    if API_KEY is not None:
        if request.headers.get("X-API-Key") != API_KEY:
            raise HTTPException(status_code=401, detail="Invalid API key")

    try:
        batch: List[Dict[str, Any]] = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Body must be a JSON array of records")

    if not isinstance(batch, list):
        raise HTTPException(status_code=400, detail="Expected a JSON array of records")

    receive_ts_edge = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
    csv_rows = []
    sqlite_rows = []

    for data in batch:
        if not isinstance(data, dict):
            continue
        csv_row, sqlite_row = build_record(data, receive_ts_edge)
        csv_rows.append(csv_row)
        sqlite_rows.append(sqlite_row)

    if sqlite_rows:
        with lock:
            write_csv_batch(csv_rows)
            insert_rows(sqlite_rows)
            for data in batch:
                if isinstance(data, dict):
                    dev_id = data.get("device_id")
                    if dev_id:
                        latest_by_device[dev_id] = data
            total_received += len(sqlite_rows)

    print(f"[INGEST] Received {len(sqlite_rows)} records | Total so far: {total_received}")

    return {"status": "ok", "received": len(sqlite_rows)}


# =====================================================
# HEALTH / STATUS / LATEST SNAPSHOT ENDPOINTS
# =====================================================

@app.get("/health")
async def health():
    return {"status": "up", "time": time.time()}


@app.get("/status")
async def status():
    with lock:
        return {
            "total_received": total_received,
            "active_devices": list(latest_by_device.keys()),
            "db_path": os.path.abspath(DB_PATH),
            "data_dir": os.path.abspath(DATA_DIR),
        }


@app.get("/latest")
async def latest():
    """Returns the most recent reading per device_id (handles mixed cadences)."""
    with lock:
        return {"devices": latest_by_device}


# =====================================================
# MAIN
# =====================================================

if __name__ == "__main__":

    print("==========================================")
    print("SMART GRID CLUSTER-2 EDGE SERVER (JETSON NANO)")
    print("==========================================")
    print(f"Edge IP      : {EDGE_IP}")
    print(f"Listening on : {HOST}:{PORT}")
    print("Data folder  :", os.path.abspath(DATA_DIR))
    print("SQLite DB    :", os.path.abspath(DB_PATH))
    print("API key auth :", "ENABLED" if API_KEY else "disabled")
    print("==========================================")
    import asyncio
    config = uvicorn.Config(app, host=HOST, port=PORT, loop="asyncio")
    server = uvicorn.Server(config)
    loop = asyncio.get_event_loop()

    try:
        loop.run_until_complete(server.serve())
        #uvicorn.run(app, host=HOST, port=PORT)
    finally:
        db_conn.close()
