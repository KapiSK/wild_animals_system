"""Camera manifest -> importer -> real edge API (inference excluded)."""
import asyncio
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from transfer_receiver import Inbox


class CameraSftpTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        spec = importlib.util.spec_from_file_location('edge_test', ROOT / 'KD_pi_server/main.py')
        self.edge = importlib.util.module_from_spec(spec)
        # No model download/load: these tests exercise durable receipt endpoints.
        detector = types.ModuleType('detector')
        detector.Detector = object
        with patch('logging.basicConfig'), patch.dict(sys.modules, {'detector': detector}), patch.dict(os.environ, {
            'UPLOAD_DIR': str(root / 'uploads'), 'PIPELINE_DB': str(root / 'db.sqlite'),
            'API_TOKEN': 'test-token', 'MIN_FREE_MB': '0', 'CLOUD_TRANSFER_MODE': 'http',
            'ESP_MIRROR_MACS': 'aa:bb:cc:dd:ee:ff',
        }):
            spec.loader.exec_module(self.edge)
        self.inbox = Inbox(root / 'transfer', 'http://edge', 'test-token', min_free=0)

        def handle(request):
            async def send():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.edge.app)) as client:
                    response = await client.request(request.method, str(request.url),
                                                    headers=request.headers, content=request.content)
                    return httpx.Response(response.status_code, content=response.content,
                                          headers=response.headers)
            return asyncio.run(send())
        self.client = httpx.Client(transport=httpx.MockTransport(handle))
        self.addCleanup(self.client.close)

    def stage(self, number=1, kind='image', data=None):
        data = data if data is not None else (ROOT / 'KD_pi_server/test.jpg').read_bytes()
        token = f'{number:032x}'
        base = self.inbox.root / 'incoming' / token
        base.with_suffix('.data').write_bytes(data)
        manifest = {'version': 1, 'kind': kind, 'filename': 'AABBCCDDEEFF-00000001-1d.jpg',
                    'cycle_id': 'AABBCCDDEEFF-00000001', 'image_index': 1,
                    'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
        ready = base.with_suffix('.ready')
        ready.write_text(json.dumps(manifest), encoding='utf-8')
        return ready, self.inbox.root / 'receipts' / (token + '.json')

    def test_esp_mirror_receipt_retry_and_forward(self):
        from PIL import Image
        image = Image.new('RGB', (64, 32), 'white')
        image.paste('black', (0, 0, 32, 16))
        buf = io.BytesIO()
        image.save(buf, 'JPEG')
        data = buf.getvalue()
        original = hashlib.sha256(data).hexdigest()
        key = 'AABBCCDDEEFF-00000001:1'
        for number in (1, 2):
            ready, receipt = self.stage(number, data=data)
            self.inbox.process(ready, self.client)
            self.assertEqual(json.loads(receipt.read_text())['sha256'], original)
            row = self.edge.store.image(key)
            with Image.open(row['path']) as corrected:
                self.assertEqual(corrected.size, image.size)
                self.assertLess(corrected.getpixel((48, 8))[0], 10)
                self.assertGreater(corrected.getpixel((16, 8))[0], 240)
                self.assertGreater(corrected.getpixel((48, 24))[0], 240)
        saved = Path(row['path']).read_bytes()
        self.edge.store.result(key, {'decision':'negative', 'inference_ms': 1})
        self.edge.CLOUD_TRANSFER_MODE = 'sftp'
        self.edge.LOCAL_MODE = False
        with patch('file_transfer.send_sftp') as send, patch('file_transfer.config_from_env'):
            asyncio.run(self.edge.forward_image({'key':key, 'reason':'negative_sample'}))
            message = send.call_args.args[1]
            self.assertEqual(message['sha256'], hashlib.sha256(saved).hexdigest())
            self.assertEqual(message['size'], len(saved))
        for camera in ('ftp_ltl01', '112233445566'):
            response = self.client.post('http://edge/upload', headers={
                'X-API-KEY':'test-token', 'X-File-Name':camera+'-123-1.jpg',
                'X-Content-SHA256':original}, content=data)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(Path(self.edge.store.image(camera+'-123:1')['path']).read_bytes(), data)

    def test_image_and_duplicate_create_one_inference_job(self):
        for number in (1, 2):
            ready, receipt = self.stage(number)
            self.inbox.process(ready, self.client)
            self.assertEqual(json.loads(receipt.read_text())['receipt_id'], 'AABBCCDDEEFF-00000001:1')
            self.assertFalse(ready.exists())
        with self.edge.store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM images').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 1)

    def test_log_receipt(self):
        ready, receipt = self.stage(kind='log', data=b'camera log\n')
        self.inbox.process(ready, self.client)
        self.assertTrue(json.loads(receipt.read_text())['receipt_id'].startswith('log:'))

    def test_conflict_is_parked_once_without_ack_or_overwrite(self):
        original, _ = self.stage(1)
        self.inbox.process(original, self.client)
        saved = self.edge.store.image('AABBCCDDEEFF-00000001:1')
        data = Path(saved['path']).read_bytes()
        # A JPEG comment changes the digest without invalidating the image.
        other = data[:2] + b'\xff\xfe\x00\x04OK' + data[2:]
        for _ in range(2):
            ready, receipt = self.stage(2, data=other)
            body = ready.read_bytes()
            with self.assertLogs('transfer_receiver', level='WARNING'):
                self.inbox.scan(self.client)
            self.assertFalse(ready.exists())
            self.assertFalse(receipt.exists())
        parked = list((self.inbox.root / '.quarantine').glob('conflict-*/*.ready'))
        self.assertEqual(len(parked), 2)
        for path in parked:
            self.assertEqual(path.read_bytes(), body)
            self.assertEqual(path.with_suffix('.data').read_bytes(), other)
        self.assertEqual(Path(saved['path']).read_bytes(), data)
        self.assertFalse(self.inbox.retry_schedule)

    def test_invalid_grace_and_recovery(self):
        bad, receipt = self.stage(1)
        bad.write_bytes(b'')
        repaired, other = self.stage(2)
        body = repaired.read_bytes()
        repaired.write_bytes(b'{')
        with patch('transfer_receiver.time.monotonic', return_value=100) as clock:
            with self.assertLogs('transfer_receiver', level='ERROR'):
                self.inbox.scan(self.client)
            self.assertTrue(bad.exists())
            repaired.write_bytes(body)
            clock.return_value = 106
            with self.assertLogs('transfer_receiver', level='ERROR'):
                self.inbox.scan(self.client)
            self.assertTrue(other.exists())
            clock.return_value = 161
            with self.assertLogs('transfer_receiver', level='WARNING'):
                self.inbox.scan(self.client)
        self.assertFalse(receipt.exists())
        self.assertFalse(bad.exists())
        parked, = (self.inbox.root / '.quarantine').glob('invalid-*/*.ready')
        self.assertEqual(parked.read_bytes(), b'')
        self.assertTrue(parked.with_suffix('.data').is_file())

    def test_edge_failure_backs_off_without_blocking_valid_upload(self):
        ready, receipt = self.stage(1)
        self.inbox.api_token = 'wrong'
        with patch('transfer_receiver.time.monotonic', return_value=100) as clock:
            with self.assertLogs('transfer_receiver', level='ERROR'):
                self.inbox.scan(self.client)
            self.assertEqual(self.inbox.retry_schedule[ready], (105, 5))
            self.inbox.api_token = 'test-token'
            _, other = self.stage(2)
            self.inbox.scan(self.client)
            self.assertTrue(other.exists())
            self.assertFalse(receipt.exists())
            clock.return_value = 105
            self.inbox.scan(self.client)
            self.assertTrue(receipt.exists())
            self.assertFalse(self.inbox.retry_schedule)

    def test_corruption_retained_without_receipt(self):
        ready, receipt = self.stage()
        ready.with_suffix('.data').write_bytes(b'broken')
        with self.assertRaises(ValueError):
            self.inbox.process(ready, self.client)
        self.assertTrue(ready.exists())
        self.assertFalse(receipt.exists())

    def test_auth_failure_retained_without_receipt(self):
        ready, receipt = self.stage()
        self.inbox.api_token = 'wrong'
        with self.assertRaises(httpx.HTTPStatusError):
            self.inbox.process(ready, self.client)
        self.assertTrue(ready.exists())
        self.assertFalse(receipt.exists())

    def test_status(self):
        self.inbox.scan(self.client)
        self.assertEqual(json.loads((self.inbox.root / 'status.json').read_text())['status'], 'ok')

    def test_shared_ftp_manifest_receipts_and_account_isolation(self):
        from ftplib import FTP, error_perm
        from io import BytesIO
        import threading
        from camera_ftp import make_server

        self.inbox.scan(self.client)
        server = make_server(('127.0.0.1', 0), {'camera': 'shared', 'vendor': 'one'},
                             Path(self.temp.name) / 'homes', None, None, 'camera', self.inbox.root)
        stop = threading.Event()
        def run():
            while not stop.is_set():
                server.serve_forever(timeout=0.05, blocking=False, handle_exit=False)
        thread = threading.Thread(target=run)
        thread.start()
        try:
            with FTP() as ftp:
                ftp.connect('127.0.0.1', server.socket.getsockname()[1], timeout=5)
                ftp.login('camera', 'shared')
                status = BytesIO()
                ftp.retrbinary('RETR status.json', status.write)
                self.assertEqual(json.loads(status.getvalue())['role'], 'edge')
                with self.assertRaises(error_perm):
                    ftp.storbinary('STOR status.json', BytesIO(b'{}'))
                for n, camera in enumerate(('AABBCCDDEEFF', '112233445566'), 1):
                    data = (ROOT / 'KD_pi_server/test.jpg').read_bytes()
                    digest = hashlib.sha256(data).hexdigest()
                    cycle = camera + '-00000001'
                    manifest = dict(version=1, kind='image', filename=cycle+'-1d.jpg',
                                    cycle_id=cycle, image_index=1, size=len(data), sha256=digest)
                    token = f'{n:032x}'
                    base = 'incoming/' + token
                    for part, final, body in [('data', 'data', data), ('json', 'ready', json.dumps(manifest).encode())]:
                        ftp.storbinary(f'STOR {base}.{part}.part', BytesIO(body))
                        ftp.rename(f'{base}.{part}.part', f'{base}.{final}')
                    self.inbox.scan(self.client)
                    receipt = BytesIO()
                    ftp.retrbinary(f'RETR receipts/{token}.json', receipt.write)
                    self.assertEqual(json.loads(receipt.getvalue())['receipt_id'], cycle + ':1')
            with FTP() as ftp:
                ftp.connect('127.0.0.1', server.socket.getsockname()[1], timeout=5)
                ftp.login('vendor', 'one')
                with self.assertRaises(error_perm):
                    ftp.retrbinary('RETR status.json', BytesIO().write)
        finally:
            stop.set()
            thread.join()
            server.close_all()

    def test_vendor_ftp_concurrent_bursts_and_retries(self):
        from concurrent.futures import ThreadPoolExecutor
        from ftplib import FTP, error_temp
        from io import BytesIO
        import re
        import threading
        from camera_ftp import make_server, deliver

        data = (ROOT / 'KD_pi_server/test.jpg').read_bytes()
        pattern = re.compile(r'/(?P<cycle>event\d+)_(?P<index>[123])\.jpg')
        def submit(upload, camera):
            selected_pattern = None if camera == 'other' else pattern
            deliver(upload, camera, selected_pattern, 'http://edge', 'test-token', self.inbox.root / 'cycles.sqlite3')

        server = make_server(('127.0.0.1', 0), {'north': 'one', 'south': 'two', 'other': 'three'},
                             self.inbox.root, None, submit)
        port = server.socket.getsockname()[1]
        stop = threading.Event()
        def run():
            while not stop.is_set():
                server.serve_forever(timeout=0.05, blocking=False, handle_exit=False)
        thread = threading.Thread(target=run)
        thread.start()
        def burst(camera, password):
            with FTP() as ftp:
                ftp.connect('127.0.0.1', port, timeout=10)
                ftp.login(camera, password)
                with self.assertRaises(error_temp):
                    ftp.storbinary('STOR event123_1.jpg', BytesIO(data[:-8]))
                for index in (3, 1, 2, 1):
                    self.assertTrue(ftp.storbinary(f'STOR event123_{index}.jpg',
                                                   BytesIO(data)).startswith('226'))
        try:
            with patch('camera_ftp.httpx.post',
                       side_effect=lambda url, trust_env, **kw: self.client.post(url, **kw)):
                with ThreadPoolExecutor(2) as pool:
                    list(pool.map(burst, ('north', 'south'), ('one', 'two')))
                with FTP() as ftp:
                    ftp.connect('127.0.0.1', port, timeout=10)
                    ftp.login('other', 'three')
                    with patch('camera_ftp.httpx.post', side_effect=httpx.ConnectError('offline')):
                        with self.assertRaises(error_temp):
                            ftp.storbinary('STOR photo.jpeg', BytesIO(data))
                    for _ in range(2):
                        ftp.storbinary('STOR photo.jpeg', BytesIO(data + b'camera trailer'))
        finally:
            stop.set()
            thread.join()
            server.close_all()
        with self.edge.store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 7)
            self.assertEqual(db.execute("SELECT hash FROM images WHERE cycle LIKE 'ftp_other-%'").fetchone()[0],
                             hashlib.sha256(data + b'camera trailer').hexdigest())
            cycles = db.execute('SELECT cycle, count(*) FROM images GROUP BY cycle').fetchall()
            self.assertEqual(sorted((cycle.split('-')[0], count) for cycle, count in cycles),
                             [('ftp_north', 3), ('ftp_other', 1), ('ftp_south', 3)])

    def test_vendor_ftp_short_video_one_cycle_and_retry(self):
        from ftplib import FTP, error_temp
        from io import BytesIO
        import threading
        import cv2
        import numpy as np
        from camera_ftp import make_server, deliver

        def clip(seconds):
            path = Path(self.temp.name) / 'source.avi'
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'MJPG'), 5, (64, 48))
            self.assertTrue(writer.isOpened())
            try:
                for i in range(seconds * 5):
                    writer.write(np.full((48, 64, 3), 40 + i * 10, dtype=np.uint8))
            finally:
                writer.release()
            return path.read_bytes()

        short, video = clip(1), clip(3)
        staged = []
        def submit(upload, camera):
            staged.append(upload.video_path)
            deliver(upload, camera, None, 'http://edge', 'test-token', self.inbox.root / 'cycles.sqlite3')

        server = make_server(('127.0.0.1', 0), {'ltl01': 'test'},
                             Path(self.temp.name) / 'homes', None, submit)
        stop = threading.Event()
        def run():
            while not stop.is_set():
                server.serve_forever(timeout=0.05, blocking=False, handle_exit=False)
        thread = threading.Thread(target=run)
        thread.start()
        def post(url, trust_env, **kw):
            return self.client.post(url, **kw)
        def fail_second(url, trust_env, **kw):
            if kw['headers']['X-File-Name'].endswith('-2.jpg'):
                raise httpx.ConnectError('offline')
            return post(url, trust_env, **kw)
        try:
            with FTP() as ftp:
                ftp.connect('127.0.0.1', server.socket.getsockname()[1], timeout=10)
                ftp.login('ltl01', 'test')
                with patch('camera_ftp.httpx.post') as request, self.assertRaises(error_temp):
                    ftp.storbinary('STOR clip.AVI', BytesIO(short))
                request.assert_not_called()
                with patch('camera_ftp.httpx.post', side_effect=fail_second), self.assertRaises(error_temp):
                    ftp.storbinary('STOR clip.AVI', BytesIO(video))
                with patch('camera_ftp.httpx.post', side_effect=post):
                    for name in ('clip.AVI', 'retry.AVI'):
                        self.assertTrue(ftp.storbinary('STOR ' + name, BytesIO(video)).startswith('226'))
        finally:
            stop.set()
            thread.join()
            server.close_all()
        self.assertTrue(all(not path.exists() for path in staged))
        with self.edge.store.connect() as db:
            rows = db.execute('SELECT cycle, idx, path FROM images ORDER BY idx').fetchall()
            self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 3)
        self.assertEqual([r['idx'] for r in rows], [1, 2, 3])
        self.assertEqual(len({r['cycle'] for r in rows}), 1)
        self.assertRegex(rows[0]['cycle'], r'^ftp_ltl01-[0-9]{20}$')
        for row, expected in zip(rows, [40, 90, 140]):
            self.assertAlmostEqual(cv2.imread(row['path']).mean(), expected, delta=3)

    def test_video_timestamp_collision_and_retry(self):
        from datetime import datetime, timedelta
        from camera_ftp import video_cycle
        db = Path(self.temp.name) / 'cycles.sqlite3'
        now = datetime(2026, 12, 11, 13, 46, 33, 123456)
        first = video_cycle(db, 'ltl01', 'first', now)
        self.assertEqual(first, 'ftp_ltl01-20261211134633123456')
        self.assertNotEqual(first, video_cycle(db, 'ltl01', 'other', now))
        self.assertEqual(first, video_cycle(db, 'ltl01', 'first', now + timedelta(days=1)))

    def test_edge_forward_only_marks_sent_after_sftp_receipt(self):
        ready, _ = self.stage()
        self.inbox.process(ready, self.client)
        key = 'AABBCCDDEEFF-00000001:1'
        self.edge.store.result(key, {'decision': 'positive', 'inference_ms': 1.0})
        self.edge.CLOUD_TRANSFER_MODE = 'sftp'
        self.edge.LOCAL_MODE = False
        self.edge.MAIN_SERVER_URL = 'http://must-not-be-used/upload'
        with patch('file_transfer.send_sftp', side_effect=TimeoutError('no receipt')):
            with self.assertRaises(TimeoutError):
                asyncio.run(self.edge.forward_image({'key': key, 'reason': 'positive'}))
        self.assertNotIn('forwarded', self.edge.store.image(key)['result'])
        with patch('file_transfer.send_sftp', return_value={'status': 'ok'}) as send:
            asyncio.run(self.edge.forward_image({'key': key, 'reason': 'positive'}))
        message = send.call_args.args[1]
        from transfer_protocol import validate_manifest
        self.assertEqual(validate_manifest(message, role='cloud'), key)
        self.assertTrue(message['filename'].startswith('pi_Rcv'))
        self.assertEqual(message['cycle_id'], 'AABBCCDDEEFF-00000001')
        self.assertTrue(self.edge.store.image(key)['result']['forwarded'])
        # Terminal state remains the queue worker/aggregation loop's responsibility.
        self.assertFalse(self.edge.store.image(key)['terminal'])

    def test_sftp_heartbeat_ignores_http_url(self):
        self.edge.CLOUD_TRANSFER_MODE = 'sftp'
        self.edge.LOCAL_MODE = False
        self.edge.MAIN_SERVER_URL = 'http://must-not-be-used/upload'
        with patch('file_transfer.send_sftp_json', return_value={'status': 'ok'}) as send:
            asyncio.run(self.edge.send_heartbeat())
        self.assertEqual(send.call_args.args[1], 'heartbeat')
        self.assertIn('observed_at', send.call_args.args[0])

    def test_camera_report_includes_images_before_inference_and_log_rssi(self):
        from node_health import reports
        ready, _ = self.stage(1)
        self.inbox.process(ready, self.client)
        ready, _ = self.stage(2, 'log', b'[CYCLE] cid=AABBCCDDEEFF-00000001\n'
                              b'[uptime=1 ms] [WIFI] Signal Strength (RSSI): -72 dBm\n')
        self.inbox.process(ready, self.client)
        report = next(reports(self.edge.store, self.temp.name, 'edge'))
        self.assertEqual(report['pending']['infer'], 1)
        camera, = report['cameras']
        self.assertEqual(camera['mac'], 'AABBCCDDEEFF')
        self.assertEqual(camera['rssi'], -72)
        self.assertIsNone(camera['captured'])

    def test_partial_timeout_and_late_frame_forward_once(self):
        cid = 'AABBCCDDEEFF-00000001'
        for i in (1, 2, 3):
            ready, _ = self.stage(i)
            manifest = json.loads(ready.read_text())
            manifest.update(image_index=i, filename=f'{cid}-{i}d.jpg')
            ready.write_text(json.dumps(manifest))
            self.inbox.process(ready, self.client)
            self.edge.store.result(f'{cid}:{i}', dict(decision='positive'))
            if i == 1:
                with patch.object(self.edge, 'CYCLE_TIMEOUT', 30):
                    asyncio.run(self.edge.aggregate_once())
                self.assertIsNone(self.edge.store.job('forward:'+cid+':1'))
                with self.edge.store.connect() as db:
                    db.execute('UPDATE images SET received=received-31')
                with patch.object(self.edge, 'CYCLE_TIMEOUT', 30):
                    asyncio.run(self.edge.aggregate_once())
                self.edge.store.complete(self.edge.store.claim('forward'))
        asyncio.run(self.edge.aggregate_once())
        self.assertEqual(self.edge.store.job('forward:'+cid+':1')['state'], 'done')
        for idx in [2,3]:
            self.assertEqual(self.edge.store.job(f'forward:{cid}:{idx}')['state'], 'ready')


if __name__ == '__main__':
    unittest.main()
