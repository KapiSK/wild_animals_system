import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from original_server.camera_map import install_map_routes


class CameraMapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        metadata = self.root / 'event_metadata'
        for camera in ('A', 'B'):
            (metadata / camera).mkdir(parents=True)
            for event, when in [('old', '2026/11/01 10:00:00'), ('new', '2026/11/02 10:00:00')]:
                (metadata / camera / (event + '.json')).write_text(json.dumps({
                    'cycle_time': when, 'labels': ['animal'], 'best_image': camera + '/one.jpg',
                    'speciesnet': {'one.jpg': {'status': 'pending'}}}))
        def principal(request: Request):
            role = request.headers.get('x-role')
            if not role:
                raise HTTPException(401)
            return {'role': role, 'allowed_cameras': ['A']}
        def admin(request: Request):
            value = principal(request)
            if value['role'] != 'admin':
                raise HTTPException(403)
            return value
        app = FastAPI()
        self.available = ['A', 'B', 'C']
        self.locations = install_map_routes(app, metadata, lambda: self.available, principal,
            admin, lambda: None, lambda request, _: {'role': 'user'} if request.headers.get('x-role') else None)
        self.client = TestClient(app)
        self.admin = {'x-role': 'admin'}
        self.location = {'display_name': '北側入口', 'latitude': 35.1, 'longitude': 139.2, 'note': '林道'}

    def tearDown(self):
        self.tmp.cleanup()

    def test_scopes_coordinates_notes_images_and_unlocated_list(self):
        for camera in ('A', 'B'):
            self.assertEqual(self.client.put('/api/camera-map/'+camera, json=self.location,
                                              headers=self.admin).status_code, 200)
        response = self.client.get('/api/camera-map', headers={'x-role': 'user'})
        data = response.json()
        self.assertFalse(data['can_edit'])
        self.assertEqual([c['camera_id'] for c in data['cameras']], ['A'])
        self.assertEqual(data['cameras'][0]['latest']['event_id'], 'new')
        self.assertEqual(data['cameras'][0]['latest']['images'], ['/images/raw/A/one.jpg'])
        self.assertEqual(data['cameras'][0]['latest']['classification_state'], 'pending')
        self.assertEqual(response.headers['cache-control'], 'no-store')
        admin_data = self.client.get('/api/camera-map', headers=self.admin).json()
        self.assertEqual(len(admin_data['cameras']), 3)
        self.assertIsNone(admin_data['cameras'][2]['latitude'])
        self.assertIsNone(admin_data['cameras'][2]['latest'])

    def test_authentication_and_validation(self):
        self.assertEqual(self.client.get('/api/camera-map').status_code, 401)
        self.assertEqual(self.client.get('/map', follow_redirects=False).status_code, 303)
        self.assertEqual(self.client.put('/api/camera-map/A', json=self.location,
                                        headers={'x-role': 'user'}).status_code, 403)
        for fields in [{'latitude': 91}, {'longitude': -181}, {'latitude': None},
                       {'latitude': 'NaN'}, {'display_name': 'a'*81}]:
            self.assertEqual(self.client.put('/api/camera-map/A', json=self.location | fields,
                                            headers=self.admin).status_code, 422)
        self.assertEqual(self.client.put('/api/camera-map/notregistered', json=self.location,
                                        headers=self.admin).status_code, 404)

    def test_clear_coordinates_preserves_observations_and_name(self):
        self.client.put('/api/camera-map/A', json=self.location, headers=self.admin)
        self.client.put('/api/camera-map/A', json=self.location | {'latitude': None, 'longitude': None},
                        headers=self.admin)
        data = self.client.get('/api/camera-map', headers=self.admin).json()['cameras'][0]
        self.assertIsNone(data['latitude'])
        self.assertEqual(data['display_name'], '北側入口')
        self.assertEqual(data['latest']['event_id'], 'new')

    def test_marker_color_persistence_validation_and_legacy_default(self):
        self.locations.root.mkdir(parents=True)
        self.locations.path('A').write_text(json.dumps(self.location), encoding='utf-8')
        self.assertEqual(self.locations.read('A').marker_color, '#17664d')
        value = self.location | {'marker_color': '#E84422'}
        self.assertEqual(self.client.put('/api/camera-map/A', json=value,
                                        headers=self.admin).status_code, 200)
        self.assertEqual(self.locations.read('A').marker_color, '#E84422')
        row = self.client.get('/api/camera-map', headers=self.admin).json()['cameras'][0]
        self.assertEqual(row['marker_color'], '#E84422')
        for color in ('red', '#abc', '#12345678', 'url(test)', None):
            self.assertEqual(self.client.put('/api/camera-map/A',
                json=self.location | {'marker_color': color}, headers=self.admin).status_code, 422)
        self.assertEqual(self.locations.read('A').marker_color, '#E84422')

    def test_mac_style_camera_does_not_hide_other_cameras(self):
        self.available.append('aa:bb:cc:dd:ee:ff')
        response = self.client.get('/api/camera-map', headers=self.admin)
        self.assertEqual(response.status_code, 200)
        cameras = {row['camera_id']: row for row in response.json()['cameras']}
        self.assertIn('A', cameras)
        self.assertIn('aa:bb:cc:dd:ee:ff', cameras)
        self.assertTrue(cameras['aa:bb:cc:dd:ee:ff']['location_error'])
        self.assertIsNone(cameras['aa:bb:cc:dd:ee:ff']['latitude'])

    def test_atomic_failure_keeps_previous_location(self):
        self.client.put('/api/camera-map/A', json=self.location, headers=self.admin)
        with patch('original_server.camera_map.os.replace', side_effect=OSError('disk full')):
            response = self.client.put('/api/camera-map/A', json=self.location | {'latitude': 36},
                                       headers=self.admin)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.locations.read('A').latitude, 35.1)
        self.assertEqual(list(self.locations.root.glob('.location-*')), [])

    def test_local_assets_and_map_page(self):
        self.assertEqual(self.client.get('/map', headers=self.admin).status_code, 200)
        self.assertIn('Leaflet', self.client.get('/map-assets/leaflet.js').text)
        self.assertEqual(self.client.get('/map-assets/camera_locations.json').status_code, 404)


if __name__ == '__main__':
    unittest.main()
