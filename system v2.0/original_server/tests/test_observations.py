import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from original_server.observations import Annotation, Observations, install_observation_routes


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

        install_observation_routes(app, self.metadata, principal, admin, lambda: None, optional)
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

    def test_counts_events_not_frames_and_excludes_people(self):
        data = self.get()
        self.assertEqual(data["summary"]["events"], 4)
        self.assertEqual(data["summary"]["animal_events"], 3)
        self.assertEqual(data["summary"]["unknown_time"], 1)
        self.assertEqual(sum(r["count"] for r in data["hourly"]), 2)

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
