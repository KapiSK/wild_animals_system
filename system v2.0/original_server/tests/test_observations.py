import csv
import io
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from original_server.observations import Annotation, Observations, install_observation_routes
from original_server.camera_purge import install_camera_purge, install_camera_removal
from original_server.camera_map import Locations
from original_server.species_backfill import Backfill
from pipeline_common import Store


class ObservationTests(unittest.TestCase):
    def test_manual_history_keeps_original_ai_and_reset_history(self):
        original = {'frame.jpg': {'status': 'ok', 'threshold': .8, 'detections': []}}
        self.event('A', 'one', '2026/11/01 03:15:00', ['animal'], speciesnet=original)
        path = self.metadata / 'A' / 'one.json'
        before = path.read_bytes()
        for value in ({'review_status': 'species', 'species': ['キツネ']},
                      {'review_status': 'no_animal'}, {'review_status': 'auto'}):
            self.assertEqual(self.client.put('/api/observations/A/one', json=value,
                                            headers=self.headers).status_code, 200)
        data = self.client.get('/api/observations/A/one/history', headers=self.headers).json()
        self.assertEqual(data['original_inference'], original)
        self.assertEqual([x['review_status'] for x in data['history']], ['species', 'no_animal', 'auto'])
        self.assertTrue(all(x['updated_by'] == 'tester' and x['updated_at'] for x in data['history']))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.client.get('/api/observations/A/one/history', headers={'x-test-role': 'user'}).status_code, 403)

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.metadata = self.root / "event_metadata"
        self.event("A", "one", "2026/11/01 03:15:00", ["animal"], images=["a", "b", "c"])
        self.event("A", "two", "2026-11-01T16:00:00Z", ["person"])
        self.event("A", "three", "bad time", ["animal"])
        self.event("B", "one", "2026/11/02 18:15:00", ["animal"])
        self.store = Observations(self.metadata, self.root / "observation_annotations")
        app = FastAPI()

        def principal(request: Request):
            role = request.headers.get("x-test-role")
            if not role:
                raise HTTPException(401)
            return {"role": role, "username": "tester", "allowed_cameras": ["A"]}

        def admin(request: Request):
            user = principal(request)
            if user["role"] != "admin":
                raise HTTPException(403)
            return user

        def optional(request, credentials):
            return principal(request) if request.headers.get("x-test-role") else None

        observations = install_observation_routes(app, self.metadata, principal, admin, lambda: None, optional)
        self.pipeline = Store(self.root / 'pipeline.sqlite3')
        raw = self.root / 'raw'
        install_camera_purge(app, admin, observations, self.pipeline, Backfill(self.metadata, raw, self.pipeline),
                             raw, self.root / 'processed', self.root / 'videos', lambda camera: None,
                             lambda: False, lambda name: Path(name).stem)
        install_camera_removal(app, admin, observations, self.pipeline, Locations(self.root / 'locations'),
                               [raw, self.root / 'processed', self.root / 'videos'], self.root / 'mapping',
                               self.root / 'alerts', self.root / 'access', lambda camera: None, lambda: False)
        self.client = TestClient(app)
        self.headers = {"x-test-role": "admin"}

    def tearDown(self):
        self.client.close()
        self.temporary.cleanup()

    def event(self, camera, event, when, labels, **extra):
        directory = self.metadata / camera
        directory.mkdir(parents=True, exist_ok=True)
        (directory / (event + ".json")).write_text(json.dumps(dict(cycle_time=when, labels=labels, **extra)), encoding="utf-8")

    def get(self, query="", headers=None):
        response = self.client.get("/api/statistics" + query, headers=headers or self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_person_labels_do_not_add_animal_events(self):
        before = self.get()['summary']['animal_events']
        self.event('A', 'mixed', '2026/12/16 12:00:00', ['animal', 'person'],
                   person_scores={'1.jpg': .91})
        data = self.get()
        rows = {r['event_id']: r for r in data['events'] if r['camera_id'] == 'A'}
        self.assertTrue(rows['two']['person'])
        self.assertFalse(rows['two']['animal'])
        self.assertTrue(rows['mixed']['person'] and rows['mixed']['animal'])
        self.assertEqual(rows['mixed']['person_images'], ['1.jpg'])
        self.assertEqual(data['summary']['animal_events'], before + 1)

    def test_remove_unregistered_camera_only_when_empty(self):
        def remove(camera='OLD', role='admin', confirmation='OLD'):
            return self.client.request('DELETE', '/api/config/camera_folder/' + camera,
                                       headers={'x-test-role': role}, json={'confirmation': confirmation})

        self.assertEqual(remove(role='user').status_code, 403)
        self.assertEqual(remove(confirmation='wrong').status_code, 400)
        self.assertEqual(remove('A', confirmation='A').status_code, 409)
        mapping = self.root / 'mapping'
        mapping.write_text('{"MAC":"OLD"}')
        self.assertEqual(remove().status_code, 409)
        self.assertEqual(remove('MAC', confirmation='MAC').status_code, 409)
        mapping.write_text('{}')
        folders = ['raw', 'processed', 'videos', 'event_metadata', 'speciesnet_results', 'observation_annotations']
        for folder in folders:
            (self.root / folder / 'OLD' / 'empty').mkdir(parents=True)
        (self.root / 'locations').mkdir()
        location = self.root / 'locations/OLD.json'
        location.write_text('{}')
        alerts = self.root / 'alerts'
        alerts.write_text('{"OLD":"list","B":"list"}')
        access = self.root / 'access'
        access.write_text('{"users":{"x":{"password":"keep","allowed_cameras":["OLD","B"]}}}')
        image = self.root / 'raw/OLD/test.jpg'
        image.write_bytes(b'image')
        self.assertEqual(remove().status_code, 409)
        self.assertTrue(image.exists())
        self.assertTrue(location.exists())
        image.unlink()
        self.assertEqual(remove().status_code, 200)
        self.assertFalse(location.exists())
        self.assertTrue(all(not (self.root / folder / 'OLD').exists() for folder in folders))
        self.assertEqual(json.loads(alerts.read_text()), {'B':'list'})
        self.assertEqual(json.loads(access.read_text())['users']['x'], {'password':'keep','allowed_cameras':['B']})
        self.assertEqual(remove().status_code, 200)

    def test_counts_events_not_frames_and_excludes_people(self):
        data = self.get()
        self.assertEqual(data["summary"]["events"], 4)
        self.assertEqual(data["summary"]["animal_events"], 3)
        self.assertEqual(data["summary"]["unknown_time"], 1)
        self.assertEqual(sum(r["count"] for r in data["hourly"]), 2)

    def test_remove_only_explicit_tests_and_refresh_statistics(self):
        self.event('A', 'trial', '2026/11/01 03:15:00', ['animal'], is_test=True,
                   include_in_statistics=True, images=['A/frame.jpg', 'A/a'])
        self.event('B', 'trial', '2026/11/01 03:15:00', ['animal'], is_test=True)
        files = ['raw/A/frame.jpg', 'processed/A/frame.jpg', 'videos/A/trial.mp4',
                 'speciesnet_results/A/trial/result.json', 'observation_annotations/A/trial.json']
        for name in files + ['raw/A/a']:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{"filename":"frame.jpg","result":{"status":"ok","detections":[]}}'
                            if name.startswith('speciesnet_results/') else '{}')
        url = '/api/admin/test-events/A'
        preview = self.client.get(url, headers=self.headers).json()
        self.assertEqual(preview['counts']['statistics'], 1)
        self.assertEqual(self.get()['summary']['events'], 5)
        def remove(role='admin'):
            return self.client.request('DELETE', url, json={'camera':'A', 'revision':preview['revision']},
                                       headers={'x-test-role':role})
        self.assertEqual(remove('user').status_code, 403)
        (self.root / files[0]).write_text('changed')
        self.assertEqual(remove().status_code, 409)
        preview = self.client.get(url, headers=self.headers).json()
        self.pipeline.enqueue('job', 'species', {'camera_id':'A', 'event_id':'trial'})
        self.assertEqual(remove().status_code, 409)
        self.pipeline.complete(self.pipeline.claim('species'))
        self.assertEqual(remove().status_code, 200)
        self.assertEqual(self.get()['summary']['events'], 4)
        self.assertEqual(self.get('?data_scope=test')['summary']['events'], 1)
        self.assertTrue((self.root / 'raw/A/a').exists())
        self.assertFalse(any((self.root / f).exists() for f in files))
        self.assertEqual(remove().status_code, 404)

    def test_legacy_period_and_all_are_separate_confirmations(self):
        base = '/api/admin/test-events/A'
        day = base + '?scope=period&start=2026-11-02&end=2026-11-02'
        all_dates = base + '?scope=all'
        self.assertEqual(self.client.get(base, headers=self.headers).status_code, 404)
        for query in ('?scope=period', '?scope=period&start=2026-11-03&end=2026-11-02',
                      '?scope=all&start=2026-11-01'):
            self.assertEqual(self.client.get(base + query, headers=self.headers).status_code, 400)
        preview = self.client.get(day, headers=self.headers).json()
        self.assertEqual(preview['counts']['events'], 1)
        self.assertEqual(preview['counts']['regular'], 1)
        self.assertEqual(preview['counts']['skipped_undated'], 1)
        body = {'camera': 'A', 'revision': preview['revision']}
        self.assertEqual(self.client.request('DELETE', all_dates, headers=self.headers, json=body).status_code, 409)
        self.assertEqual(self.client.request('DELETE', day, headers=self.headers, json=body).status_code, 200)
        self.assertFalse((self.metadata / 'A/two.json').exists())  # 16:00 UTC is next day in Japan.
        self.assertTrue((self.metadata / 'A/three.json').exists())
        preview = self.client.get(all_dates, headers=self.headers).json()
        self.assertEqual(preview['counts']['undated'], 1)
        body['revision'] = preview['revision']
        self.assertEqual(self.client.request('DELETE', all_dates, headers=self.headers, json=body).status_code, 200)
        self.assertEqual(self.get()['summary']['events'], 1)
        self.assertTrue((self.metadata / 'B/one.json').exists())

    def test_failed_test_purge_restores_files_and_job(self):
        import os
        self.event('A', 'trial', '2026/11/01 03:15:00', [], is_test=True, images=['frame.jpg'])
        raw = self.root / 'raw/A/frame.jpg'
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b'image')
        self.pipeline.enqueue('job', 'species', {'camera_id':'A', 'event_id':'trial'})
        self.pipeline.complete(self.pipeline.claim('species'))
        url = '/api/admin/test-events/A'
        revision = self.client.get(url, headers=self.headers).json()['revision']
        replace = os.replace

        def fail_on_image(source, destination):
            if source == raw:
                raise OSError('unavailable')
            replace(source, destination)

        with patch('original_server.camera_purge.os.replace', side_effect=fail_on_image):
            with self.assertRaises(OSError):
                self.client.request('DELETE', url, headers=self.headers, json={'camera':'A', 'revision':revision})
        self.assertTrue((self.metadata / 'A/trial.json').is_file())
        self.assertTrue(raw.is_file())
        self.assertIsNotNone(self.pipeline.job('job'))

    def test_test_data_scope_and_explicit_statistics_opt_in(self):
        self.event('A', 'test', '2026/11/01 03:15:00', ['animal'], is_test=True,
                   include_in_statistics=False, send_notification=False)
        self.assertEqual(self.get()['total'], 4)
        self.assertEqual(self.get('?data_scope=all')['total'], 5)
        result = self.get('?data_scope=test')
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['events'][0]['notification_state'], 'suppressed')
        export = self.client.get('/api/statistics/export', headers=self.headers).text
        self.assertNotIn('A,test,', export)
        self.event('A', 'test', '2026/11/01 03:15:00', ['animal'], is_test=True, include_in_statistics=True)
        self.assertEqual(self.get()['total'], 5)

    def test_ai_manual_precedence_filtering_and_csv(self):
        ai = {"status": "ok", "detections": [{"accepted": True,
              "candidates": [{"name": "ニホンジカ", "score": .9}]}]}
        self.event("A", "one", "2026/11/01 03:15:00", ["animal"], speciesnet={"frame1": ai, "frame2": ai})
        data = self.get("?species=ニホンジカ")
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["events"][0]["species_source"], "ai")
        self.assertFalse(data["events"][0]["reviewed"])
        self.assertEqual(data["summary"]["ai_events"], 1)
        self.assertEqual(self.get("?include_ai=false&species=ニホンジカ")["total"], 0)
        self.store.save("A", "one", Annotation(species=["イノシシ"]), "admin")
        row = self.get("?species=イノシシ")["events"][0]
        self.assertEqual(row["species_source"], "manual")
        self.assertEqual(row["ai_species"], ["ニホンジカ"])
        csv_text = self.client.get("/api/statistics/export?species=イノシシ", headers=self.headers).text
        self.assertIn("manual", csv_text)
        self.assertIn("ニホンジカ", csv_text)
        self.store.save("A", "one", Annotation(), "admin")
        self.assertEqual(self.get("?species=ニホンジカ")["total"], 1)

    def test_group_query_and_export_preserve_unidentified_species(self):
        from original_server.species_classifier import SpeciesClassifier
        result = SpeciesClassifier(runner=lambda *_: [{'classes': [
            'id;mammalia;artiodactyla;cervidae;;;cervidae family'], 'scores': [.99]}]).classify(
                'unused', [{'label': 'animal', 'bbox': [0, 0, 1, 1]}])
        self.event('A', 'one', '2026/11/01 03:15:00', ['animal'], speciesnet={'frame': result})
        data = self.get('?grouping=group&species=シカ類')
        self.assertEqual(data['total'], 1)
        self.assertEqual(data['summary']['unclassified'], 0)
        self.assertEqual(data['events'][0]['ai_species'], [])
        self.assertEqual(data['events'][0]['classification_state'], 'group_classified')
        self.assertEqual(self.get('?grouping=species&species=ニホンジカ')['total'], 0)
        response = self.client.get('/api/statistics/export?grouping=group&species=シカ類', headers=self.headers)
        rows = list(csv.DictReader(io.StringIO(response.text.lstrip('\ufeff'))))
        self.assertEqual(rows[0]['対策グループ'], 'シカ類')
        self.assertIn('未分類', rows[0]['動物種'])

    def test_camera_names_follow_edits_without_changing_historical_ids(self):
        from original_server.camera_map import Location
        locations = Locations(self.root / 'camera_locations')
        locations.save('B', Location(display_name='非公開地点'))
        for name in ('北の畑', 'A & B <入口>', ''):
            locations.save('A', Location(display_name=name))
            data = self.get('?camera=A', {'x-test-role': 'user'})
            self.assertEqual(data['camera_names'], {'A': name} if name else {})
            self.assertEqual(data['total'], 3)
            self.assertTrue(all(r['camera_id'] == 'A' for r in data['events']))

    def test_camera_permissions_cover_options_counts_export(self):
        headers = {"x-test-role": "user"}
        data = self.get(headers=headers)
        self.assertEqual(data["options"]["cameras"], ["A"])
        self.assertEqual(data["summary"]["events"], 3)
        self.assertEqual(self.get("?camera=B", headers)["total"], 0)
        export = self.client.get("/api/statistics/export", headers=headers).text
        self.assertNotIn("B,one", export)

    def test_authentication_and_admin_writes(self):
        self.assertEqual(self.client.get("/api/statistics").status_code, 401)
        self.assertEqual(self.client.get("/api/statistics/export").status_code, 401)
        self.assertEqual(self.client.get("/dashboard", follow_redirects=False).headers["location"], "/login")
        self.assertEqual(self.client.put("/api/observations/A/one", json={"species": ["シカ"]}, headers={"x-test-role": "user"}).status_code, 403)

    def test_annotations_persist_separately_and_deduplicate_species(self):
        response = self.client.put("/api/observations/A/one", headers=self.headers, json={"species": ["シカ", " シカ ", "イノシシ"], "note": "確認済み"})
        self.assertEqual(response.status_code, 200)
        self.event("A", "one", "2026/11/01 03:15:00", ["animal"])
        data = self.get("?species=シカ")
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["summary"]["species"], 2)
        self.assertEqual(data["events"][0]["note"], "確認済み")
        self.assertEqual(len(data["events"][0]["species"]), 2)

    def test_clear_annotation_restores_unclassified(self):
        self.store.save("A", "one", Annotation(species=["シカ"]), "admin")
        self.store.save("A", "one", Annotation(), "admin")
        self.assertEqual(self.get()["summary"]["unclassified"], 3)

    def test_date_boundaries_jst_and_unknown_times(self):
        self.store.save("A", "two", Annotation(species=["タヌキ"]), "admin")
        data = self.get("?start=2026-11-02&end=2026-11-02")
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["hourly"][1]["count"], 1)
        self.assertEqual(data["daily"], [{"label": "2026-11-02", "count": 2}])
        self.assertEqual(self.get("?start=2026-11-03&end=2026-11-03")["daily"][0]["count"], 0)

    def test_invalid_ranges_pagination_and_dates(self):
        for query, code in [("?start=2026-12-01&end=2026-01-01", 400), ("?start=bad", 422), ("?page=0", 422), ("?page_size=101", 422)]:
            self.assertEqual(self.client.get("/api/statistics" + query, headers=self.headers).status_code, code)
        data = self.get("?page_size=1&page=2")
        self.assertEqual(len(data["events"]), 1)
        self.assertEqual(data["total"], 4)

    def test_malformed_metadata_is_reported_without_crashing(self):
        (self.metadata / "A" / "broken.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.get()["skipped"], 1)

    def test_csv_unicode_quotes_newlines_and_formula_safety(self):
        self.store.save("A", "one", Annotation(species=["シカ"], note='=SUM(1,2)\n"note"'), "admin")
        response = self.client.get("/api/statistics/export?species=シカ", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(io.StringIO(response.text.lstrip("\ufeff"))))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][4], "シカ")
        self.assertTrue(rows[1][-1].startswith("'="))

    def test_invalid_annotations_and_missing_event(self):
        for payload in [{"species": ["x"*41]}, {"species": [str(i) for i in range(13)]}, {"note": "x"*1001}]:
            self.assertEqual(self.client.put("/api/observations/A/one", json=payload, headers=self.headers).status_code, 422)
        self.assertEqual(self.client.put("/api/observations/A/missing", json={}, headers=self.headers).status_code, 404)
        with self.assertRaises(HTTPException):
            self.store.annotation_path("..", "one")

    def test_empty_dataset_and_dashboard_served(self):
        self.assertEqual(self.client.get('/mobile', follow_redirects=False).status_code, 303)
        mobile = self.client.get('/mobile', headers=self.headers)
        self.assertEqual(mobile.status_code, 200)
        self.assertEqual(mobile.headers['cache-control'], 'no-store')
        self.assertIn('スマホナビゲーション', mobile.text)
        data = self.get("?camera=missing")
        self.assertEqual(data["total"], 0)
        self.assertEqual(len(data["hourly"]), 24)
        response = self.client.get("/dashboard", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("観測ダッシュボード", response.text)


if __name__ == "__main__":
    unittest.main()
