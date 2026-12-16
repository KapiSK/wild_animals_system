"""SFTP manifests -> actual cloud handlers -> durable Store, without ML startup."""
import ast
import asyncio
from datetime import datetime
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
from typing import Optional
import unittest
from unittest.mock import Mock, patch

import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile, status
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'system v2.0'))
from pipeline_common import (Store, InvalidUpload, ReceiptConflict, StorageFull,
                             image_identity, receive_file, sync_directory, validate_jpeg)
from transfer_receiver import Inbox, publish
from file_transfer import send_sftp, send_sftp_json, validate_config


class CloudFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root / 'pipeline.sqlite3')
        app = FastAPI()
        async def auth(x_api_key: str = Header(None)):
            if x_api_key != 'test-key':
                raise HTTPException(401, 'Invalid API token')
        self.ns = dict(globals(), app=app, delivery_store=self.store, API_TOKEN='test-key',
                       verify_api_token=auth, MIN_FREE_BYTES=0, logger=logging.getLogger('sftp-test'),
                       replace_mac_in_filename=lambda name: name, get_camera_id=lambda name: name,
                       get_or_increment_server_sequence=lambda cam, event: self.store.sequence(cam, event),
                       TELEMETRY_FILE=str(self.root / 'telemetry.json'),
                       _EVENT_METADATA_CACHE={})
        for key in ('UPLOAD_DIR', 'PROCESSED_DIR', 'VIDEO_DIR', 'EVENT_METADATA_DIR'):
            path = self.root / key.lower()
            path.mkdir()
            self.ns[key] = str(path)
        source = ROOT / 'system v2.0/original_server/server.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        names = {'HeartbeatPayload', 'upload_image', 'health_check', 'receive_heartbeat',
                 'load_telemetry', 'save_telemetry', 'upload_video', 'update_telemetry',
                 'build_video_filename', 'extract_event_id_from_video_filename',
                 'get_event_metadata_path', 'load_event_metadata', 'save_event_metadata'}
        nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                 and n.name in names]
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), 'exec'), self.ns)
        def handle(request):
            async def send():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False)) as client:
                    response = await client.request(request.method, str(request.url),
                                                    headers=request.headers, content=request.content)
                    return httpx.Response(response.status_code, headers=response.headers, content=response.content)
            return asyncio.run(send())
        self.client = httpx.Client(transport=httpx.MockTransport(handle))
        self.addCleanup(self.client.close)
        self.inbox = Inbox(self.root / 'transfer', 'http://cloud', 'test-key', min_free=0, role='cloud')
        self.data = (ROOT / 'system v2.0/KD_pi_server/test.jpg').read_bytes()

    def manifest(self, data=None, kind='image'):
        data = self.data if data is None else data
        return {'version': 1, 'kind': kind, 'filename': 'pi_Rcv123456_CAM01-0001-1d.jpg',
                'cycle_id': 'CAM01-0001', 'image_index': 1, 'size': len(data),
                'sha256': hashlib.sha256(data).hexdigest(), 'captured_at': '1700000000',
                'edge_received_at': '1700000001', 'edge_decision': 'positive', 'transfer_reason': 'positive'}

    def stage(self, number=1, data=None, manifest=None):
        data = self.data if data is None else data
        manifest = manifest or self.manifest(data)
        base = self.inbox.root / 'incoming' / f'{number:032x}'
        base.with_suffix('.data').write_bytes(data)
        base.with_suffix('.ready').write_text(json.dumps(manifest), encoding='utf-8')
        return base.with_suffix('.ready'), self.inbox.root / 'receipts' / f'{number:032x}.json'


class CloudSftpTests(CloudFixture):
    def test_camera_activity_report_over_sftp(self):
        from original_server.monitoring import initialize
        initialize(self.store)
        now = time.time()
        for i, age in enumerate([10, 100], 1):
            stamp = now - age
            data = json.dumps({'node_id': 'edge-01', 'observed_at': stamp, 'report': {
                'role': 'edge', 'metrics': {'cpu': 20}, 'pending': {'forward': 3},
                'cameras': [{'mac': 'AABBCCDDEEFF', 'seen': stamp, 'rssi': -72}]}}).encode()
            ready, receipt = self.stage(i, data, self.manifest(data, 'heartbeat'))
            self.inbox.process(ready, self.client)
            self.assertTrue(receipt.exists())
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT seen FROM monitor_cameras').fetchone()[0], now-10)
            self.assertEqual(db.execute('SELECT observed FROM monitor_nodes').fetchone()[0], now-10)

    def test_image_is_multipart_to_cloud_and_preserves_metadata(self):
        ready, receipt = self.stage()
        self.inbox.process(ready, self.client)
        received = json.loads(receipt.read_text())
        self.assertEqual(received['receipt_id'], 'CAM01-0001:1')
        row = self.store.image('CAM01-0001:1')
        self.assertEqual(row['payload']['source'], 'pi')
        self.assertEqual(row['payload']['captured_at'], '1700000000')
        self.assertEqual(row['payload']['edge_decision'], 'positive')
        self.assertEqual(Path(row['path']).read_bytes(), self.data)
        self.assertEqual(self.store.job('infer:CAM01-0001:1')['state'], 'ready')
        self.assertFalse(ready.exists())

    def test_lost_receipt_retry_deduplicates_image_and_inference(self):
        for number in (1, 2):
            ready, _ = self.stage(number)
            self.inbox.process(ready, self.client)
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM images').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 1)

    def test_same_id_different_bytes_is_not_acknowledged(self):
        ready, _ = self.stage()
        self.inbox.process(ready, self.client)
        # JPEG decoders permit trailing bytes, so the API reaches its conflict check.
        ready, receipt = self.stage(2, data=self.data + b'different')
        with self.assertRaises(httpx.HTTPStatusError) as error:
            self.inbox.process(ready, self.client)
        self.assertEqual(error.exception.response.status_code, 409)
        self.assertTrue(ready.exists())
        self.assertFalse(receipt.exists())

    def test_corrupt_and_incomplete_files_never_get_receipts(self):
        ready, receipt = self.stage()
        ready.with_suffix('.data').write_bytes(b'incomplete')
        with self.assertRaises(ValueError):
            self.inbox.process(ready, self.client)
        self.assertTrue(ready.exists())
        self.assertFalse(receipt.exists())

    def test_unauthorized_local_api_keeps_pending_upload(self):
        ready, receipt = self.stage()
        self.inbox.api_token = 'incorrect'
        with self.assertRaises(httpx.HTTPStatusError):
            self.inbox.process(ready, self.client)
        self.assertTrue(ready.exists())
        self.assertFalse(receipt.exists())

    def test_disk_full_rejected_before_api_call(self):
        ready, receipt = self.stage()
        with patch('transfer_receiver.shutil.disk_usage', return_value=Mock(free=0)):
            with self.assertRaises(OSError):
                self.inbox.process(ready, self.client)
        self.assertFalse(receipt.exists())
        self.assertIsNone(self.store.image('CAM01-0001:1'))

    def test_cloud_rejects_camera_log_and_malicious_filename(self):
        for number, change in enumerate(({'kind': 'log'}, {'filename': '../escape.jpg'},
                                          {'edge_decision': 'positive\r\nX-API-KEY: bad'}), 1):
            ready, receipt = self.stage(number, manifest={**self.manifest(), **change})
            with self.assertRaises(ValueError):
                self.inbox.process(ready, self.client)
            self.assertFalse(receipt.exists())

    def test_heartbeat_receipt_follows_persistence_and_stale_replay_is_ignored(self):
        observed = time.time() - 10
        for number, stamp in ((1, observed), (2, observed - 100), (3, observed)):
            data = json.dumps({'node_id': 'edge-01', 'status': 'alive', 'observed_at': stamp}).encode()
            ready, receipt = self.stage(number, data, self.manifest(data, 'heartbeat'))
            self.inbox.process(ready, self.client)
            self.assertEqual(json.loads(receipt.read_text())['receipt_id'], 'heartbeat:' + hashlib.sha256(data).hexdigest())
            saved = json.loads(Path(self.ns['TELEMETRY_FILE']).read_text())
            self.assertEqual(saved['edge-01']['observed_at'], observed)

    def test_heartbeat_save_failure_is_not_acknowledged(self):
        data = json.dumps({'node_id': 'edge-01'}).encode()
        ready, receipt = self.stage(data=data, manifest=self.manifest(data, 'heartbeat'))
        with patch.dict(self.ns, {'save_telemetry': Mock(side_effect=OSError('disk full'))}):
            with self.assertRaises(httpx.HTTPStatusError):
                self.inbox.process(ready, self.client)
        self.assertTrue(ready.exists())
        self.assertFalse(receipt.exists())

    def test_health_status_and_unpublished_parts(self):
        (self.inbox.root / 'incoming' / 'not-ready.data.part').write_bytes(b'partial')
        self.inbox.scan(self.client)
        status = json.loads((self.inbox.root / 'status.json').read_text())
        self.assertEqual(status['status'], 'ok')
        self.assertEqual(list((self.inbox.root / 'receipts').glob('*.json')), [])

    def test_cloud_retry_waits_without_delaying_other_uploads(self):
        failed, _ = self.stage(1)
        other, _ = self.stage(2)
        clock = [100]
        attempted = []
        def process(path, client):
            attempted.append(path)
            if path == failed and clock[0] < 105:
                raise ValueError('temporary failure')
            path.unlink()
        with patch.object(self.inbox, 'process', side_effect=process), patch(
                'transfer_receiver.time.monotonic', side_effect=lambda: clock[0]):
            with self.assertLogs('transfer_receiver', level='ERROR'):
                self.inbox.scan(self.client)
            self.inbox.scan(self.client)
            self.assertEqual(attempted, [failed, other])
            clock[0] = 105
            self.inbox.scan(self.client)
            self.assertEqual(attempted, [failed, other, failed])
            self.assertFalse(self.inbox.retry_schedule)


class LocalSftp:
    """Implements the client file operations over an isolated local test inbox."""
    def __init__(self, inbox, client):
        self.inbox, self.client = inbox, client
        self.on_publish = lambda ready: inbox.process(ready, client)
        self.channel = Mock()
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def get_channel(self):
        return self.channel
    def path(self, remote):
        assert remote.startswith('/transfer/')
        return self.inbox.root / remote[len('/transfer/'):]
    def open(self, path, mode):
        return self.path(path).open(mode)
    def putfo(self, stream, path, file_size, callback, confirm):
        with self.open(path, 'wb') as target:
            shutil.copyfileobj(stream, target, 65536)
        callback(file_size, file_size)
    def rename(self, source, destination):
        self.path(source).rename(self.path(destination))
        if destination.endswith('.ready'):
            self.on_publish(self.path(destination))


class SenderFixture(CloudFixture):
    def setUp(self):
        super().setUp()
        import paramiko
        self.paramiko = paramiko
        key, known = self.root / 'key', self.root / 'known_hosts'
        key.touch()
        known.touch()
        self.config = {'host': 'cloud', 'username': 'edge-upload', 'key_filename': str(key),
                       'known_hosts': str(known), 'receipt_timeout': 1}
        self.source = self.root / 'image.jpg'
        self.source.write_bytes(self.data)
        self.sftp = LocalSftp(self.inbox, self.client)
        self.ssh = Mock()
        self.ssh.__enter__ = Mock(return_value=self.ssh)
        self.ssh.__exit__ = Mock(return_value=False)
        self.ssh.open_sftp.return_value = self.sftp
        self.ssh_patch = patch.object(paramiko, 'SSHClient', return_value=self.ssh)
        self.ssh_patch.start()
        self.addCleanup(self.ssh_patch.stop)
        self.inbox.scan(self.client)


class SenderTests(SenderFixture):
    def test_sender_to_real_cloud_receipt_and_strict_key_settings(self):
        receipt = send_sftp(self.source, self.manifest(), self.config)
        self.assertEqual(receipt['receipt_id'], 'CAM01-0001:1')
        self.assertTrue(self.source.exists())
        self.ssh.load_host_keys.assert_called_once_with(self.config['known_hosts'])
        policy = self.ssh.set_missing_host_key_policy.call_args.args[0]
        self.assertIsInstance(policy, self.paramiko.RejectPolicy)
        self.assertFalse(self.ssh.connect.call_args.kwargs['allow_agent'])
        self.assertFalse(self.ssh.connect.call_args.kwargs['look_for_keys'])

    def test_sender_sends_heartbeat_without_http_connection(self):
        receipt = send_sftp_json({'node_id': 'edge-02', 'status': 'alive', 'observed_at': time.time()},
                                 'heartbeat', self.config)
        self.assertTrue(receipt['receipt_id'].startswith('heartbeat:'))
        self.assertIn('edge-02', json.loads(Path(self.ns['TELEMETRY_FILE']).read_text()))

    def test_missing_receipt_timeout_preserves_source_and_pending_remote(self):
        self.sftp.on_publish = lambda ready: None
        with self.assertRaises(TimeoutError):
            send_sftp(self.source, self.manifest(), {**self.config, 'receipt_timeout': 0.01})
        self.assertTrue(self.source.exists())
        self.assertEqual(len(list((self.inbox.root / 'incoming').glob('*.ready'))), 1)

    def test_mismatched_receipt_is_never_success(self):
        def publish_wrong(ready):
            publish(self.inbox.root / 'receipts' / (ready.stem + '.json'),
                    {'status': 'ok', 'sha256': self.manifest()['sha256'], 'receipt_id': 'wrong'})
        self.sftp.on_publish = publish_wrong
        with self.assertRaisesRegex(ValueError, 'mismatched'):
            send_sftp(self.source, self.manifest(), self.config)
        self.assertTrue(self.source.exists())

    def test_host_key_or_auth_failure_never_uploads(self):
        self.ssh.connect.side_effect = self.paramiko.SSHException('untrusted server')
        with self.assertRaises(self.paramiko.SSHException):
            send_sftp(self.source, self.manifest(), self.config)
        self.ssh.open_sftp.assert_not_called()
        self.assertTrue(self.source.exists())

    def test_stale_status_and_changed_local_file_are_not_sent(self):
        publish(self.inbox.root / 'status.json', {'status': 'ok', 'utc_epoch': time.time() - 300})
        with self.assertRaisesRegex(RuntimeError, 'stale'):
            send_sftp(self.source, self.manifest(), self.config)
        self.source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'no longer matches'):
            send_sftp(self.source, self.manifest(), self.config)
        self.assertEqual(list((self.inbox.root / 'incoming').iterdir()), [])


if __name__ == '__main__':
    unittest.main()
