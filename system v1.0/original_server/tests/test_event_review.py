import json
from pathlib import Path
import tempfile
import unittest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from original_server.observations import Annotation, Observations, classification_state, install_observation_routes


class EventReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.meta = self.root / 'metadata'
        (self.meta / 'A').mkdir(parents=True)
        self.event = {'labels': ['animal'], 'complete': True, 'origin_cycle_id': 'A-12',
                      'detected_images_count': 1, 'best_image': 'A/one.jpg',
                      'images': ['A/one.jpg', 'B/private.jpg', 'A/../secret', 'A/two.jpg'],
                      'speciesnet': {'one.jpg': {'status': 'ok', 'detections': [
                          {'accepted': True, 'candidates': [{'name': 'deer'}]}]}}}
        (self.meta / 'A' / 'one.json').write_text(json.dumps(self.event))
        self.store = Observations(self.meta, self.root / 'annotations')
        self.admin = {'role': 'admin'}

    def tearDown(self):
        self.tmp.cleanup()

    def test_false_positive_and_unknown_override_ai_and_reset(self):
        for review, animal, species in [('no_animal', False, []), ('unknown', True, ['未分類の動物'])]:
            self.store.save('A', 'one', Annotation(review_status=review), 'admin')
            row = self.store.read(self.admin)[0][0]
            self.assertEqual(row['animal'], animal)
            self.assertEqual(row['species'], species)
            self.assertTrue(row['reviewed'])
            self.assertEqual(row['ai_species'], ['deer'])
        self.store.save('A', 'one', Annotation(), 'admin')
        row = self.store.read(self.admin)[0][0]
        self.assertEqual(row['species'], ['deer'])
        self.assertFalse(row['reviewed'])

    def test_preview_paths_are_scoped_to_authorized_camera(self):
        row = self.store.read({'role': 'user', 'allowed_cameras': ['A']})[0][0]
        self.assertEqual(row['images'], ['/images/raw/A/one.jpg', '/images/raw/A/two.jpg'])
        self.assertEqual(self.store.read({'role': 'user', 'allowed_cameras': ['B']})[0], [])

    def test_classification_reasons_and_partial_failures(self):
        cases = [({}, 'not_run'), ({'status': 'pending'}, 'pending'),
                 ({'status': 'error'}, 'error'), ({'status': 'disabled'}, 'disabled'),
                 ({'status': 'no_animals'}, 'no_animals'),
                 ({'status': 'ok', 'detections': [{'accepted': True}]}, 'classified'),
                 ({'status': 'ok', 'detections': [{'prediction_source': 'classifier+geofence+family'}]}, 'geofenced'),
                 ({'status': 'ok', 'detections': [{'candidates': [{'is_species': False}]}]}, 'higher_taxon'),
                 ({'status': 'ok', 'detections': [{'candidates': [{'is_species': True}]}]}, 'low_score')]
        for result, expected in cases:
            self.assertEqual(classification_state({'file': result}), expected)
        self.assertEqual(classification_state({'a': {'status': 'ok'}, 'b': {'status': 'pending'}}), 'pending')

    def test_notification_status_uses_jobs_and_enforces_permissions(self):
        app = FastAPI()
        def principal(request: Request):
            return {'role': 'user', 'allowed_cameras': ['A'] if request.headers.get('x-access') else []}
        def admin():
            raise HTTPException(403)
        jobs = {'state': 'ready', 'error': 'sensitive smtp details'}
        store = install_observation_routes(app, self.meta, principal, admin, lambda: None,
                                          lambda *_: None, notification_job=lambda _: jobs)
        client = TestClient(app)
        self.assertEqual(client.get('/api/statistics').json()['events'], [])
        for state, error, expected in [('ready', 'secret', 'retry'), ('ready', None, 'queued'),
                                       ('working', None, 'sending'), ('done', None, 'sent')]:
            jobs.update(state=state, error=error)
            response = client.get('/api/statistics', headers={'x-access': 'yes'})
            self.assertEqual(response.json()['events'][0]['notification_state'], expected)
            self.assertNotIn('secret', response.text)
        self.assertEqual(client.put('/api/observations/A/one', json={'review_status': 'no_animal'}).status_code, 403)


if __name__ == '__main__':
    unittest.main()
