import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from pipeline_common import Store
from original_server.species_backfill import Backfill, Selection, install_backfill_routes


class BackfillTests(unittest.TestCase):
    def test_queue_diagnostics_are_bounded_and_hide_raw_errors(self):
        for i in range(55):
            self.store.enqueue('diagnostic:'+str(i), 'species',
                               {'camera_id': 'A', 'filename': str(i)+'.jpg', 'path': '/private/image.jpg'})
        job = self.store.claim('species')
        self.store.retry(job, 'Weights only load failed /private/token=secret', delay=60)
        result = self.service.status()
        self.assertEqual(result['queue_counts']['retry'], 1)
        self.assertEqual(result['queue_counts']['queued'], 54)
        self.assertEqual(len(result['queue_details']), 50)
        detail = result['queue_details'][0]
        self.assertEqual(detail['state'], 'retry')
        self.assertEqual(detail['attempts'], 1)
        self.assertGreater(detail['retry_seconds'], 0)
        self.assertIn('互換性', detail['error'])
        self.assertNotIn('secret', json.dumps(result))
        self.assertNotIn('/private', json.dumps(result))

    def test_legacy_recovery_selects_only_recorded_animal_images(self):
        self.event('one', detections=None, image_summaries={'one.jpg': 'animal: 1'}, source='pi')
        self.event('two', detections=None, image_summaries={'two.jpg': 'No targets'})
        self.assertEqual(self.service.preview(Selection())['total'], 0)
        report = self.service.preview(Selection(recover_legacy=True))
        self.assertEqual(report['total'], 1)
        item = self.service.state['items'][0]['payload']
        self.assertTrue(item['recover_legacy'])
        self.assertEqual(item['md_threshold'], .1)
        with patch('original_server.species_backfill.enabled', return_value=True):
            self.service.control('start', report['id'])
            self.service.step()
        self.assertTrue(self.store.claim('species')['payload']['recover_legacy'])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.meta = self.root / 'events'
        self.images = self.root / 'images'
        (self.meta / 'A').mkdir(parents=True)
        (self.images / 'A').mkdir(parents=True)
        self.store = Store(self.root / 'pipeline.sqlite3')
        self.service = Backfill(self.meta, self.images, self.store)
        self.service.thread = Mock(is_alive=Mock(return_value=True))
        self.event('one')

    def event(self, name, **extra):
        filename = name + '.jpg'
        (self.images / 'A' / filename).write_bytes(b'fixture')
        value = {'cycle_time': '2026/11/30 12:00:00', 'images': ['A/' + filename],
                 'detections': {filename: [{'label': 'animal', 'bbox': [0, 0, 1, 1]}]}, **extra}
        (self.meta / 'A' / (name + '.json')).write_text(json.dumps(value))

    def test_preview_and_enqueue_are_bounded_and_never_notify(self):
        self.event('two')
        report = self.service.preview(Selection(limit=1))
        self.assertEqual(report['total'], 1)
        self.assertTrue(report['capped'])
        self.assertEqual(self.store.stats(), [])
        with patch('original_server.species_backfill.enabled', return_value=True):
            self.service.control('start', report['id'])
        self.service.step()
        self.service.step()
        self.assertEqual(self.service.status()['phase'], 'finished')
        self.assertEqual(self.store.stats(), [{'kind': 'species', 'state': 'ready', 'count': 1}])
        self.assertEqual(self.service.preview(Selection())['total'], 1)

    def test_completed_results_missing_boxes_and_test_images_are_excluded(self):
        self.event('two', speciesnet={'two.jpg': {'status': 'ok'}})
        self.event('three', detections={})
        self.event('four', is_test=True)
        report = self.service.preview(Selection())
        self.assertEqual(report['total'], 1)
        self.assertEqual(report['skipped']['分類済み'], 1)
        self.assertEqual(report['skipped']['動物の検出枠なし'], 1)
        self.assertEqual(report['skipped']['テストデータ'], 1)

    def test_selected_camera_does_not_enqueue_other_cameras(self):
        (self.meta / 'B').mkdir()
        (self.images / 'B').mkdir()
        (self.meta / 'B' / 'one.json').write_bytes((self.meta / 'A' / 'one.json').read_bytes())
        (self.images / 'B' / 'one.jpg').write_bytes(b'fixture')
        report = self.service.preview(Selection(camera='B'))
        self.assertEqual(report['total'], 1)
        self.assertEqual(report['selection']['camera'], 'B')
        self.assertEqual(self.service.state['items'][0]['payload']['camera_id'], 'B')
        with patch('original_server.species_backfill.enabled', return_value=True):
            self.service.control('start', report['id'])
        self.service.step()
        self.assertEqual(self.store.stats(), [{'kind': 'species', 'state': 'ready', 'count': 1}])

    def test_all_pending_advances_batches_without_duplicates(self):
        self.event('two')
        self.event('three', detections={})
        report = self.service.preview(Selection(camera='A', limit=1, all_pending=True))
        with patch('original_server.species_backfill.enabled', return_value=True):
            self.service.control('start', report['id'])
            for _ in range(6):
                self.service.step()
        status = self.service.status()
        self.assertEqual(status['phase'], 'finished')
        self.assertEqual(status['id'], report['id'])
        self.assertEqual(status['previous_added'], 2)
        self.assertEqual(status['queue_pending'], 2)
        self.assertEqual(self.store.stats(), [{'kind': 'species', 'state': 'ready', 'count': 2}])

    def test_pause_recovery_and_backpressure(self):
        report = self.service.preview(Selection())
        with patch('original_server.species_backfill.enabled', return_value=True):
            self.service.control('start', report['id'])
        recovered = Backfill(self.meta, self.images, self.store)
        self.assertEqual(recovered.status()['phase'], 'paused')
        for i in range(10):
            self.store.enqueue('existing' + str(i), 'species', {})
        self.service.step()
        self.assertEqual(self.service.status()['phase'], 'waiting')
        self.assertEqual(self.service.status()['cursor'], 0)
        self.service.control('pause', report['id'])
        self.service.step()
        self.assertEqual(self.service.status()['phase'], 'paused')
        self.assertEqual(self.service.status()['added'], 0)

    def test_deleted_image_is_rechecked_before_enqueue(self):
        report = self.service.preview(Selection())
        (self.images / 'A' / 'one.jpg').unlink()
        with patch('original_server.species_backfill.enabled', return_value=True):
            self.service.control('start', report['id'])
        self.service.step()
        self.assertEqual(self.service.status()['changed'], 1)
        self.assertEqual(self.store.stats(), [])

    def test_date_filter_and_unsafe_filenames(self):
        self.assertEqual(self.service.preview(Selection(start='2026-12-01'))['total'], 0)
        self.event('one', images=['A/one.jpg'], detections={'../escape.jpg': [{'label':'animal','bbox':[0,0,1,1]}]})
        self.assertEqual(self.service.preview(Selection())['total'], 0)

    def test_admin_only_and_disabled_worker(self):
        app = FastAPI()
        def admin(request: Request):
            if request.headers.get('x-role') != 'admin':
                raise HTTPException(403)
        install_backfill_routes(app, self.meta, self.images, self.store, admin)
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/admin/species-backfill').status_code, 403)
            response = client.post('/api/admin/species-backfill/preview', json={}, headers={'x-role':'admin'})
            identity = response.json()['id']
            with patch('original_server.species_backfill.enabled', return_value=False):
                response = client.post('/api/admin/species-backfill/start', params={'identity':identity}, headers={'x-role':'admin'})
            self.assertEqual(response.status_code, 409)
