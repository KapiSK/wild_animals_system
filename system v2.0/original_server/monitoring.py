"""Administrator-only node and camera monitoring."""
import asyncio
from datetime import datetime, timezone, timedelta
import json
import logging
import math
import os
from pathlib import Path
import re
import time

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse

from node_health import resources
from pipeline_common import worker

MAC = re.compile('[A-Fa-f0-9]{12}')
JST = timezone(timedelta(hours=9))
METRICS = ('disk_total', 'disk_free', 'ram_total', 'ram_free', 'swap_total',
           'swap_free', 'network_bytes', 'cpu', 'last_input', 'last_delivery')
PENDING = ('forward', 'infer', 'notify', 'aggregate', 'species', 'satos')
log = logging.getLogger(__name__)


def camera_state(age):
    if age >= 24*3600:
        return 'offline'
    if age >= 12*3600:
        return 'warning'
    if age >= 6*3600:
        return 'watch'
    return 'ok'


def initialize(store):
    with store.connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS monitor_nodes(
                node TEXT PRIMARY KEY, role TEXT, observed REAL, metrics TEXT, pending TEXT);
            CREATE TABLE IF NOT EXISTS monitor_cameras(
                mac TEXT PRIMARY KEY, node TEXT, seen REAL, captured REAL, rssi INTEGER,
                started REAL NOT NULL);
        """)


def number(value, low=0, high=2**63-1):
    if type(value) not in (float, int) or not low <= value <= high or not math.isfinite(value):
        raise HTTPException(422, 'Invalid monitor value')
    return value


def save_report(store, node, observed, report):
    role = report.get('role')
    cameras = report.get('cameras', [])
    metrics = report.get('metrics', {})
    pending = report.get('pending', {})
    if (role not in ('edge', 'satos') or not isinstance(cameras, list) or len(cameras) > 64
            or not isinstance(metrics, dict) or not isinstance(pending, dict)
            or (role != 'edge' and cameras)):
        raise HTTPException(422, 'Invalid monitor report')
    metrics = {k: number(metrics[k], high=100 if k == 'cpu' else 2**63-1)
               for k in METRICS if k in metrics}
    pending = {k: number(pending[k]) for k in PENDING if k in pending}
    rows = []
    for item in cameras:
        if not isinstance(item, dict) or not MAC.fullmatch(str(item.get('mac', ''))):
            raise HTTPException(422, 'Invalid camera MAC')
        seen = number(item.get('seen'), 1, observed + 300)
        captured, rssi = item.get('captured'), item.get('rssi')
        rows.append((str(item['mac']).upper(), node, seen,
                     None if captured is None else number(captured, 1, seen + 300),
                     None if rssi is None else number(rssi, -127, 0), seen))
    with store.connect() as db:
        db.execute("""INSERT INTO monitor_nodes VALUES(?,?,?,?,?)
            ON CONFLICT(node) DO UPDATE SET observed=excluded.observed, role=excluded.role,
            metrics=excluded.metrics, pending=excluded.pending
            WHERE excluded.observed > monitor_nodes.observed""",
                   (node, role, observed, json.dumps(metrics), json.dumps(pending)))
        db.executemany("""INSERT INTO monitor_cameras VALUES(?,?,?,?,?,?)
            ON CONFLICT(mac) DO UPDATE SET node=excluded.node, seen=excluded.seen,
            captured=excluded.captured, rssi=excluded.rssi
            WHERE monitor_cameras.seen IS NULL OR excluded.seen > monitor_cameras.seen""", rows)


class Monitor:
    def __init__(self, app, store, admin, camera_name, send_email, state, telemetry):
        self.store = store
        self.name = camera_name
        self.send = send_email
        self.telemetry = telemetry
        self.disabled = Path(state) / '.disable_notifications'
        self.recipients = [v.strip() for v in os.getenv('MONITOR_ALERT_EMAIL', '').split(',') if v.strip()]
        self.macs = {v.strip().upper() for v in os.getenv('MONITOR_CAMERA_MACS', '').split(',') if v.strip()}
        if not all(map(MAC.fullmatch, self.macs)):
            raise ValueError('MONITOR_CAMERA_MACS must contain 12 hexadecimal digits per MAC')
        initialize(store)
        if self.macs:
            with store.connect() as db:
                db.executemany('INSERT OR IGNORE INTO monitor_cameras(mac,started) VALUES(?,?)',
                               [(mac, time.time()) for mac in self.macs])

        @app.get('/monitor', dependencies=[Depends(admin)])
        def page():
            return FileResponse(Path(__file__).parent / 'ui' / 'monitor.html',
                                headers={'Cache-Control': 'no-store'})

        @app.get('/api/monitor', dependencies=[Depends(admin)])
        def data():
            return JSONResponse(self.snapshot(), headers={'Cache-Control': 'no-store'})

    def cameras(self, now):
        with self.store.connect() as db:
            records = db.execute('SELECT * FROM monitor_cameras ORDER BY mac').fetchall()
        result = []
        for row in records:
            mac = row['mac']
            if self.macs and mac not in self.macs:
                continue
            age = max(0, now - (row['seen'] or row['started']))
            state = camera_state(age)
            if not row['seen'] and state != 'offline':
                state = 'unknown'
            result.append({**row, 'name': self.name(mac), 'age': int(age), 'state': state})
        return sorted(result, key=lambda r: -r['age'])

    def snapshot(self):
        now = time.time()
        jobs = self.store.stats()
        pending = {}
        for job in jobs:
            if job['state'] != 'done':
                key = job['kind']
                pending[key] = pending.get(key, 0) + job['count']
        nodes = [dict(node='cloud', role='cloud', observed=now, state='ok',
                      metrics=resources(Path(self.store.path).parent), pending=pending)]
        with self.store.connect() as db:
            for row in db.execute('SELECT * FROM monitor_nodes ORDER BY node'):
                age = now - row['observed']
                nodes.append(dict(node=row['node'], role=row['role'], observed=row['observed'],
                                  state='offline' if age >= 3600 else 'warning' if age >= 900 else 'ok',
                                  metrics=json.loads(row['metrics']), pending=json.loads(row['pending'])))
        # Older senders give no resource counters. Never expose raw telemetry.
        telemetry = self.telemetry()
        for key, value in telemetry.items():
            if not isinstance(value, dict) or any(n['node'] == key for n in nodes):
                continue
            observed = value.get('observed_at')
            if type(observed) in (int, float) and 0 < observed <= now + 300:
                nodes.append(dict(node=key, role='legacy', observed=observed,
                                  state='unknown' if now - observed < 7200 else 'offline',
                                  metrics={}, pending=None))
        cameras = self.cameras(now)
        for camera in cameras:
            measurements = telemetry.get(camera['mac'], telemetry.get(camera['name'], {}))
            if isinstance(measurements, dict):
                battery = measurements.get('battery')
                if isinstance(battery, (str, int, float)):
                    camera['battery'] = str(battery)[:32]
                    camera['battery_at'] = measurements.get('telemetry_observed_at')
        return dict(now=now, nodes=nodes, cameras=cameras,
                    mail_enabled=bool(self.recipients) and not self.disabled.exists())

    def schedule(self):
        if not self.recipients or self.disabled.exists():
            return
        for camera in self.cameras(time.time()):
            if camera['state'] == 'offline':
                # Last reception identifies the outage across restarts and retries.
                key = f"offline:{camera['mac']}:{camera['seen'] or camera['started']}"
                self.store.enqueue(key, 'offline', {'mac': camera['mac'], 'seen': camera['seen']})

    def alert(self, payload):
        if not self.recipients or self.disabled.exists():
            return
        camera = next((c for c in self.cameras(time.time()) if c['mac'] == payload['mac']), None)
        if not camera or camera['state'] != 'offline' or camera['seen'] != payload['seen']:
            return
        last = (datetime.fromtimestamp(camera['seen'], JST).strftime('%Y/%m/%d %H:%M JST')
                if camera['seen'] else '受信記録なし')
        self.send(subject=f"【通信確認】{camera['mac']} から24時間以上受信がありません",
                  body=f"カメラ {camera['name']}（{camera['mac']}）\n最終受信 {last}\n"
                       "監視画面でエッジの最終報告時刻とカメラの電源・通信環境をご確認ください。",
                  recipients=self.recipients)

    async def scan_loop(self):
        while True:
            try:
                await asyncio.to_thread(self.schedule)
            except Exception:
                log.exception('Camera monitoring scan failed')
            await asyncio.sleep(300)

    async def deliver(self, payload):
        await asyncio.to_thread(self.alert, payload)

    def start(self):
        if not self.recipients:
            return []
        return [asyncio.create_task(self.scan_loop()),
                asyncio.create_task(worker(self.store, 'offline', self.deliver))]
