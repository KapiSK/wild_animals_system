import ast
import asyncio
from datetime import datetime
import hashlib
import json
import os
import re
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI, HTTPException
from node_health import record_camera, reports
from original_server.monitoring import Monitor, camera_state, save_report
from pipeline_common import Store


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / 'db')
        self.app = FastAPI()
        self.send = Mock()
        self.mac = 'AABBCCDDEEFF'

        def admin():
            raise HTTPException(403)
        self.admin = admin
        with patch.dict(os.environ, MONITOR_ALERT_EMAIL='ops@example.invalid', MONITOR_CAMERA_MACS=''):
            self.monitor = Monitor(self.app, self.store, admin, lambda mac: 'KD1',
                                   self.send, self.root, lambda: {})
        self.now = time.time()

    def report(self, seen):
        save_report(self.store, 'test-edge', self.now, {
            'role': 'edge', 'metrics': {'cpu': 2, 'secret': 9},
            'cameras': [{'mac': self.mac, 'seen': seen, 'rssi': -71}]})

    def test_boundaries(self):
        for hours, state in [(0,'ok'), (6,'watch'), (12,'warning'), (24,'offline')]:
            self.assertEqual(camera_state(hours * 3600), state)

    def test_dashboard_and_data_require_admin(self):
        self.report(self.now - 13*3600)
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                         base_url='http://fixture') as client:
                for path in ('/monitor', '/api/monitor'):
                    self.assertEqual((await client.get(path)).status_code, 403)
                self.app.dependency_overrides[self.admin] = lambda: {}
                self.assertIn('稼働監視', (await client.get('/monitor')).text)
                data = (await client.get('/api/monitor')).json()
                self.assertEqual(data['cameras'][0]['state'], 'warning')
                self.assertEqual(data['cameras'][0]['name'], 'KD1')
                self.assertNotIn('secret', data['nodes'][1]['metrics'])
        asyncio.run(check())

    def test_single_alert_recovery_suppression_and_second_outage(self):
        self.report(self.now - 72*3600)
        self.monitor.disabled.touch()
        self.monitor.schedule()
        self.assertIsNone(self.store.claim('offline'))
        self.monitor.disabled.unlink()
        self.monitor.schedule()
        self.monitor.schedule()
        first = self.store.claim('offline')
        self.monitor.alert(first['payload'])
        self.send.assert_called_once()
        self.store.complete(first)
        self.monitor.schedule()
        self.assertIsNone(self.store.claim('offline'))
        self.report(self.now - 25*3600)
        self.monitor.schedule()
        second = self.store.claim('offline')
        self.report(self.now)
        self.monitor.alert(second['payload'])
        self.send.assert_called_once()

    def test_report_validation_and_batches(self):
        for seen in [self.now+500, float('nan'), 'bad']:
            with self.assertRaises(HTTPException):
                self.report(seen)
        for n in range(65):
            record_camera(self.store, f'{n:012X}-00000001', self.now)
        batches = list(reports(self.store, self.root, 'edge'))
        self.assertEqual([len(b['cameras']) for b in batches], [64,1])
        self.assertTrue(all(len(json.dumps(b)) < 16000 for b in batches))

    def test_satos_reports_processing_times_without_mail_or_paths(self):
        self.store.enqueue('satos:1', 'satos', {'observed_at': self.now, 'path': 'private.mov'})
        self.store.complete(self.store.claim('satos'))
        report = next(reports(self.store, self.root, 'satos'))
        self.assertEqual(report['metrics']['last_input'], self.now)
        self.assertGreaterEqual(report['metrics']['last_delivery'], self.now)
        self.assertNotIn('private.mov', json.dumps(report))

    def test_late_frame_aggregates_without_duplicate_notification(self):
        source = Path(__file__).resolve().parents[1] / 'server.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        names = {'schedule_cloud_cycles_once', 'aggregate_cloud_cycle', 'CycleManager'}
        module = ast.Module(body=[f for f in tree.body if getattr(f,'name',None) in names], type_ignores=[])
        save = Mock()
        ns = dict(asyncio=asyncio, time=time, delivery_store=self.store, CYCLE_TIMEOUT_SECONDS=60,
                  datetime=datetime, re=re, os=os, hashlib=hashlib, logger=Mock(),
                  get_recipients_for_camera=Mock(return_value=['test@example.invalid']),
                  load_telemetry=dict, get_video_relpaths_for_event=Mock(return_value=[]),
                  save_event_metadata=save, schedule_cycle=Mock(), EVENT_METADATA_DIR=self.root, open=Mock())
        exec(compile(module, str(source), 'exec'), ns)
        ns['cycle_manager'] = ns['CycleManager']()
        for i in (1,2,3):
            path = self.root / 'incoming'
            path.write_bytes(b'image')
            key = 'cam-1:' + str(i)
            self.store.accept(key, 'cam-1', i, 'hash', path, self.root / str(i),
                              {'received_at': self.now, 'save_ms': 1})
            self.store.result(key, {'event_id': 'KD1_1', 'camera_id': 'KD1', 'inference_ms': 1,
                                    'filename': f'KD1_20261212121212_1_{i}.jpg', 'target_count': 1,
                                    'summary_text': 'animal', 'max_conf': .9, 'annotated_path': 'mock.jpg'})
            if i == 1:
                asyncio.run(ns['schedule_cloud_cycles_once']())
                self.assertIsNone(self.store.claim('aggregate'))
                with self.store.connect() as db:
                    db.execute('UPDATE images SET received=received-61')
                asyncio.run(ns['schedule_cloud_cycles_once']())
                job = self.store.claim('aggregate')
                self.assertEqual(job['key'], 'aggregate:cam-1:1')
                asyncio.run(ns['aggregate_cloud_cycle'](job['payload']))
                self.assertFalse(save.call_args.args[2]['complete'])
                self.store.complete(job)
                self.store.complete(self.store.claim('notify'))
        asyncio.run(ns['schedule_cloud_cycles_once']())
        job = self.store.claim('aggregate')
        self.assertEqual(job['key'], 'aggregate:cam-1:1,2,3')
        asyncio.run(ns['aggregate_cloud_cycle'](job['payload']))
        self.assertTrue(save.call_args.args[2]['complete'])
        self.assertEqual(len(save.call_args.args[2]['images']), 3)
        self.assertEqual(save.call_args.args[:2], ('KD1', 'KD1_1'))
        self.assertEqual(self.store.job('notify:cam-1')['state'], 'done')
        self.assertIsNone(self.store.claim('notify'))
