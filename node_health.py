"""Lightweight Linux metrics and camera observations for the v1 heartbeat."""
from pathlib import Path
import logging
import re
import shutil
import time


def resources(directory):
    disk = shutil.disk_usage(directory)
    result = {'disk_total': disk.total, 'disk_free': disk.free}
    # Sample off the event loop. Missing counters remain unknown.
    try:
        mem = {}
        for line in Path('/proc/meminfo').read_text().splitlines():
            name, value, *_ = line.split()
            mem[name.rstrip(':')] = int(value) * 1024
        result.update(ram_total=mem['MemTotal'], ram_free=mem['MemAvailable'],
                      swap_total=mem['SwapTotal'], swap_free=mem['SwapFree'])

        def cpu():
            with open('/proc/stat') as stream:
                fields = list(map(int, stream.readline().split()[1:9]))
            return sum(fields), fields[3] + fields[4]

        total, idle = cpu()
        time.sleep(0.12)
        end, idle_end = cpu()
        if end > total:
            result['cpu'] = round(max(0, min(100, 100 * (1 - (idle_end - idle) / (end - total)))), 1)
        # Physical interfaces only, excluding loopback and VPN double counting.
        interfaces = [p for p in Path('/sys/class/net').iterdir() if (p / 'device').exists()]
        if interfaces:
            result['network_bytes'] = sum(int((p / 'statistics' / field).read_text())
                                          for p in interfaces for field in ('rx_bytes', 'tx_bytes'))
    except (OSError, KeyError, ValueError, IndexError):
        pass
    return result


def record_camera(store, cycle, seen, captured=None, rssi=None):
    match = re.fullmatch(r'([0-9a-fA-F]{12})-\d+', cycle)
    if not match:
        return
    try:
        captured = float(captured)
        if not 0 < captured <= seen + 300:
            captured = None
    except (TypeError, ValueError):
        captured = None
    with store.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS camera_activity(
            mac TEXT PRIMARY KEY, seen REAL NOT NULL, captured REAL, rssi INTEGER)""")
        db.execute("""INSERT INTO camera_activity VALUES(?,?,?,?)
            ON CONFLICT(mac) DO UPDATE SET
            seen=max(seen,excluded.seen),
            captured=CASE WHEN captured IS NULL OR excluded.captured>captured
                          THEN excluded.captured ELSE captured END,
            rssi=CASE WHEN excluded.seen>=seen THEN coalesce(excluded.rssi,rssi) ELSE rssi END""",
                   (match[1].upper(), seen, captured, rssi))


def observe_camera(store, cycle=None, captured=None, log=None):
    # Monitoring must never invalidate an already durable image receipt.
    try:
        rssi = None
        if log:
            with open(log, 'rb') as stream:
                text = stream.read(65536).decode(errors='replace')
            cid = re.search(r'^\[CYCLE\] cid=([A-Fa-f0-9]{12}-[0-9]+)\s*$', text, re.M)
            if not cid:
                return
            cycle = cid[1]
            signal = re.search(r'Signal Strength \(RSSI\): (-?\d{1,3}) dBm', text)
            if signal and -127 <= int(signal[1]) <= 0:
                rssi = int(signal[1])
        record_camera(store, cycle, time.time(), captured, rssi)
    except Exception:
        logging.exception('Camera monitoring update failed')


def reports(store, directory, role):
    cameras = []
    if role == 'edge':
        with store.connect() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='camera_activity'").fetchone():
                cameras = [dict(row) for row in db.execute('SELECT * FROM camera_activity ORDER BY mac')]
    jobs = store.stats()
    pending = {row['kind']: 0 for row in jobs}
    for row in jobs:
        if row['state'] != 'done':
            pending[row['kind']] += row['count']
    info = resources(directory)
    if role == 'satos':
        with store.connect() as db:
            latest = db.execute("SELECT payload FROM jobs WHERE kind='satos' ORDER BY rowid DESC LIMIT 1").fetchone()
            sent = db.execute("SELECT max(completed) FROM jobs WHERE kind='satos' AND state='done'").fetchone()[0]
        if latest:
            import json
            received = json.loads(latest[0]).get('observed_at')
            if received:
                info['last_input'] = received
        if sent:
            info['last_delivery'] = sent
    # Keep each report below the receiver's 16 KiB limit.
    for start in range(0, max(1, len(cameras)), 64):
        yield {'role': role, 'metrics': info, 'pending': pending, 'cameras': cameras[start:start+64]}
