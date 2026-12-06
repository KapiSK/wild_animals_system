"""Satos queue recovery and image/video/telemetry contracts with the real cloud API."""
import email
import hashlib
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import Mock, patch

import httpx

from test_sftp_pipeline import CloudFixture, SenderFixture
from pipeline_common import Store
from transfer_protocol import validate_manifest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'system v2.0/satos'))
from gmail_image_saver import Config, GmailMovProcessor, StateStore
from satos_transfer import camera_id, enqueue_video, prepare_bundle, process_one, upload_bundle


class SatosCloudTests(CloudFixture):
    def video_manifest(self, data=b'example MOV', **changes):
        return {'version': 1, 'kind': 'video', 'filename': 'KD1X001.mov',
                'camera_id': 'KD1', 'sequence': '123', 'event_id': 'KD1_123',
                'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(), **changes}

    def test_video_receipt_and_lost_ack_retry_save_one_video(self):
        data = b'example MOV'
        for number in (1, 2):
            ready, receipt = self.stage(number, data, self.video_manifest(data))
            self.inbox.process(ready, self.client)
            self.assertEqual(json.loads(receipt.read_text())['receipt_id'], 'video:KD1:123')
        files = list(Path(self.ns['VIDEO_DIR']).rglob('*.mov'))
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].read_bytes(), data)
        self.assertTrue(self.ns['load_event_metadata']('KD1', 'KD1_123')['has_video'])
        self.assertEqual(self.store.stats(), [])

    def test_video_conflict_and_wrong_hash_are_not_acknowledged(self):
        data = b'example MOV'
        ready, _ = self.stage(1, data, self.video_manifest(data))
        self.inbox.process(ready, self.client)
        ready, receipt = self.stage(2, b'changed', self.video_manifest(b'changed'))
        with self.assertRaises(httpx.HTTPStatusError) as error:
            self.inbox.process(ready, self.client)
        self.assertEqual(error.exception.response.status_code, 409)
        self.assertFalse(receipt.exists())
        ready, receipt = self.stage(3, b'changed', self.video_manifest(data))
        with self.assertRaises(ValueError):
            self.inbox.process(ready, self.client)
        self.assertTrue(ready.exists())

    def test_metadata_write_failure_retains_video_until_retry(self):
        ready, receipt = self.stage(1, b'example MOV', self.video_manifest())
        with patch.dict(self.ns, {'save_event_metadata': Mock(side_effect=OSError('disk full'))}):
            with self.assertRaises(httpx.HTTPStatusError):
                self.inbox.process(ready, self.client)
        self.assertTrue(ready.exists())
        self.assertFalse(receipt.exists())
        self.inbox.process(ready, self.client)
        self.assertTrue(receipt.exists())
        self.assertEqual(len(list(Path(self.ns['VIDEO_DIR']).rglob('*.mov'))), 1)

    def test_video_path_header_injection_size_and_edge_role_rejected(self):
        for change in ({'camera_id': '../escape'}, {'sequence': '1\r\nX: 2'},
                       {'event_id': 'other'}, {'filename': 'file.exe'}, {'size': 257 * 1024 * 1024}):
            with self.assertRaises(ValueError):
                validate_manifest(self.video_manifest(**change), 'cloud')
        with self.assertRaises(ValueError):
            validate_manifest(self.video_manifest(), 'edge')

    def test_telemetry_persisted_and_delayed_retry_cannot_overwrite_new_data(self):
        observed = time.time() - 10
        for number, stamp, battery in ((1, observed, '90%'), (2, observed - 100, '10%'), (3, observed, '90%')):
            data = json.dumps({'camera_id': 'KD1', 'battery': battery, 'observed_at': stamp}).encode()
            ready, receipt = self.stage(number, data, self.manifest(data, 'telemetry'))
            self.inbox.process(ready, self.client)
            self.assertTrue(receipt.exists())
            self.assertEqual(self.ns['load_telemetry']()['KD1']['battery'], '90%')

    def test_telemetry_disk_failure_never_acknowledges(self):
        data = json.dumps({'camera_id': 'KD1'}).encode()
        ready, receipt = self.stage(1, data, self.manifest(data, 'telemetry'))
        with patch.dict(self.ns, {'save_telemetry': Mock(side_effect=OSError('disk full'))}):
            with self.assertRaises(httpx.HTTPStatusError):
                self.inbox.process(ready, self.client)
        self.assertFalse(receipt.exists())


class SatosQueueTests(CloudFixture):
    def test_worker_resumes_prepared_bundle_without_repeating_inference(self):
        processor = GmailMovProcessor.__new__(GmailMovProcessor)
        processor.outbox = Store(self.root / 'outbox.db')
        processor._running = True
        processor.outbox.enqueue('prepared', 'satos', {'uid': '42', 'path': str(self.root / 'KD1X1.mov'),
            'telemetry': {}, 'prepared': True, 'forward': True, 'frames': [], 'sequence': '42'})
        processor._extract_frames = Mock(side_effect=AssertionError('Must reuse saved inference decision'))
        processor._upload_to_cloud_server = Mock(side_effect=lambda *args: setattr(processor, '_running', False))
        processor._worker_loop()
        processor._upload_to_cloud_server.assert_called_once()
        processor._extract_frames.assert_not_called()
        self.assertEqual(processor.outbox.job('prepared')['state'], 'done')

    def test_frame_extraction_queues_sftp_with_no_http_url(self):
        processor = GmailMovProcessor.__new__(GmailMovProcessor)
        processor.config = Config('unused', 'unused', cloud_transfer_mode='sftp', enable_local_yolo=False,
                                  frame_save_dir=self.root / 'frames')
        processor.outbox = Store(self.root / 'outbox.db')
        processor.ffmpeg_path = 'ffmpeg'
        video = self.root / 'KD1X1.mov'
        video.write_bytes(b'example MOV')
        enqueue_video(processor.outbox, 'mailbox|1|42|2', '42', video, {})
        job = processor.outbox.claim('satos')
        delivery = {**job['payload'], 'job_key': job['key']}
        processor._upload_to_cloud_server = Mock(side_effect=TimeoutError('offline'))
        def ffmpeg(command, **kwargs):
            Path(command[-1]).write_bytes(self.data)
        with patch('gmail_image_saver.subprocess.run', side_effect=ffmpeg):
            with self.assertRaises(TimeoutError):
                processor._extract_frames('42', video, {}, delivery)
        prepared = processor.outbox.job(job['key'])['payload']
        self.assertTrue(prepared['prepared'])
        self.assertTrue(prepared['forward'])
        self.assertEqual(len(prepared['frames']), 3)
        self.assertTrue(all(Path(path).exists() for path, _ in prepared['frames']))

    def test_reopen_outbox_and_retry_prepared_bundle_with_same_identity(self):
        outbox = Store(self.root / 'outbox.db')
        video = self.root / 'KD1X0001.mov'
        video.write_bytes(b'video')
        enqueue_video(outbox, 'mailbox|uidvalidity|42|2', '42', video, {'battery': '90%'})
        enqueue_video(outbox, 'mailbox|uidvalidity|42|2', '42', video, {})
        def interrupted(payload):
            prepare_bundle(outbox, payload, [(video, 1)], True)
            raise TimeoutError('lost receipt')
        with self.assertLogs(level='ERROR'):
            process_one(outbox, interrupted)
        with outbox.connect() as db:
            row = db.execute('SELECT * FROM jobs').fetchone()
            self.assertEqual(row['state'], 'ready')
            original = json.loads(row['payload'])
            db.execute('UPDATE jobs SET available=0')
        reopened = Store(self.root / 'outbox.db')
        handler = Mock()
        self.assertTrue(process_one(reopened, handler))
        self.assertEqual(handler.call_args.args[0]['sequence'], original['sequence'])
        self.assertTrue(handler.call_args.args[0]['prepared'])
        self.assertEqual(reopened.job(row['key'])['state'], 'done')
        self.assertTrue(video.exists())

    def test_mail_is_queued_durably_before_mark_seen(self):
        processor = GmailMovProcessor.__new__(GmailMovProcessor)
        processor.config = Config('test@example.invalid', 'unused', cloud_transfer_mode='sftp')
        processor.state = StateStore(self.root / 'state.json')
        processor.state.uidvalidity = '11'
        processor.outbox = Store(self.root / 'outbox.db')
        processor.client = Mock()
        processor.client.uid.return_value = ('OK', [(None, b'Subject: test\r\n\r\n')])
        video = self.root / 'KD1X1.mov'
        video.write_bytes(b'MOV')
        processor._maybe_save_mov_part = Mock(return_value=video)
        def seen(uid):
            self.assertEqual(processor.outbox.stats()[0]['count'], 1)
        processor._mark_seen = Mock(side_effect=seen)
        processor._process_message('42')
        processor._mark_seen.assert_called_once_with('42')
        self.assertEqual(processor.client.uid.call_args.args, ('FETCH', '42', '(BODY.PEEK[])'))

    def test_queue_failure_never_marks_mail_seen(self):
        processor = GmailMovProcessor.__new__(GmailMovProcessor)
        processor.config = Config('test@example.invalid', 'unused', cloud_transfer_mode='sftp')
        processor.state = StateStore(self.root / 'state.json')
        processor.outbox = Mock()
        processor.outbox.enqueue.side_effect = OSError('disk full')
        processor.client = Mock()
        processor.client.uid.return_value = ('OK', [(None, b'Subject: test\r\n\r\n')])
        processor._maybe_save_mov_part = Mock(return_value=self.root / 'KD1X1.mov')
        processor._mark_seen = Mock()
        with self.assertRaises(OSError):
            processor._process_message('42')
        processor._mark_seen.assert_not_called()

    def test_camera_names_and_config_without_http_url(self):
        for name in ('KD1X000121', 'KD1_000121', '20261206_42_2_KD1X000121', 'KD1X000121_1'):
            self.assertEqual(camera_id(name, '42'), 'KD1')
        with patch.dict('os.environ', {'GMAIL_ADDRESS': 'a', 'GMAIL_APP_PASSWORD': 'b',
                                     'CLOUD_TRANSFER_MODE': 'sftp', 'CLOUD_SERVER_URL': ''}, clear=True):
            config = Config.from_env()
            self.assertTrue(config.cloud_enabled)
            with patch.dict('os.environ', {'FRAME_IMAGE_FORMAT': 'png'}):
                with self.assertRaises(ValueError):
                    Config.from_env()


class SatosSenderTests(SenderFixture):
    def test_satos_bundle_uses_sftp_for_all_payloads_and_preserves_sources(self):
        video = self.root / 'KD1X0001.mov'
        video.write_bytes(b'example MOV')
        delivery = {'sequence': '42', 'observed_at': time.time() - 1}
        processor = GmailMovProcessor.__new__(GmailMovProcessor)
        processor.config = Config('unused', 'unused', cloud_transfer_mode='sftp', cloud_server_url='http://never-use')
        with patch('satos_transfer.config_from_env', return_value=self.config), patch('requests.post') as http:
            for _ in range(2):
                processor._upload_to_cloud_server('42', video.stem, video, [(self.source, 1)], {'battery': '90%'}, delivery)
            http.assert_not_called()
        self.assertEqual(self.store.image('KD1-42:1')['payload']['source'], 'satos')
        self.assertEqual(len(list(Path(self.ns['VIDEO_DIR']).rglob('*.mov'))), 1)
        self.assertEqual(self.ns['load_telemetry']()['KD1']['battery'], '90%')
        self.assertTrue(video.exists())
        self.assertTrue(self.source.exists())


if __name__ == '__main__':
    unittest.main()
