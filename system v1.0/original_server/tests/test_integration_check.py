import json
from pathlib import Path
import tempfile
import unittest

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from original_server.integration_check import inspect_storage, install_integration_routes


class IntegrationCheckTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = {label: self.root / folder for label, folder in
                      [('元画像', 'received_images'), ('処理画像', 'processed_images'),
                       ('動画', 'received_videos'), ('観測記録', 'event_metadata')]}
        for root in self.paths.values():
            (root / 'CAM_001').mkdir(parents=True)
        (self.paths['元画像'] / 'CAM_001' / 'one.jpg').write_bytes(b'fixture')
        (self.paths['観測記録'] / 'CAM_001' / 'one.json').write_text(json.dumps({'speciesnet': {'one.jpg': {'status': 'pending'}}}))
        self.mapping = self.root / 'mapping.json'
        self.mapping.write_text(json.dumps({'edge1': 'CAM_001', 'edge2': 'CAM_001'}))

    def test_inventory_duplicates_and_no_modification(self):
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()}
        report = inspect_storage(self.paths, self.mapping)
        self.assertEqual(report['events'], 1)
        self.assertEqual(report['classification_counts'], {'pending': 1})
        self.assertEqual(report['duplicate_ids'], [{'id': 'CAM_001', 'sources': ['edge1', 'edge2']}])
        self.assertEqual(report['unlocated'], ['CAM_001'])
        self.assertEqual(report['unregistered'], [])
        self.assertEqual(report['stores'][0]['bytes'], 7)
        after = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_bad_records_and_missing_paths_are_reported(self):
        (self.paths['観測記録'] / 'CAM_001' / 'broken.json').write_text('{')
        (self.paths['元画像'] / 'legacy').mkdir()
        self.paths['動画'] = self.root / 'missing'
        report = inspect_storage(self.paths, self.mapping)
        self.assertEqual(report['events'], 1)
        self.assertEqual(report['issue_count'], 2)
        self.assertEqual(report['unregistered'], ['legacy'])

    def test_admin_only(self):
        app = FastAPI()
        def admin(request: Request):
            if request.headers.get('x-role') != 'admin':
                raise HTTPException(403)
            return {'role': 'admin'}
        install_integration_routes(app, self.paths, self.mapping, admin)
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/admin/integration-check').status_code, 403)
            self.assertEqual(client.get('/api/admin/integration-check', headers={'x-role': 'admin'}).status_code, 200)
