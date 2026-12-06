"""Camera manifest -> importer -> real edge API (inference excluded)."""
import asyncio
import hashlib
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


if __name__ == '__main__':
    unittest.main()
