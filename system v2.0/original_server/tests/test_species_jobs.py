import ast
import asyncio
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from pipeline_common import Store, worker
from original_server.observations import Observations, Annotation
from original_server.species_jobs import classify_job, enqueue_classification, read_results, write_result
from original_server.species_classifier import SpeciesClassifier
from original_server.species_jobs import consume_species, schedule_cycle


def server_function(name, namespace):
    """Exercise the actual wiring without loading the server's detector/SMTP."""
    source = Path(__file__).parents[1] / 'server.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    node = next(n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), namespace)
    return namespace[name]


class SpeciesJobTests(unittest.IsolatedAsyncioTestCase):
    async def test_idle_worker_resumes_expired_and_new_work(self):
        store = self.store
        seen = []
        async def handle(payload):
            seen.append(payload)

        await worker(store, 'species', handle, idle_timeout=0)
        store.enqueue('example', 'species', {'id': 1})
        self.assertTrue(store.has_claimable('species'))
        store.claim('species')
        self.assertFalse(store.has_claimable('species'))
        with store.connect() as db:
            db.execute("UPDATE jobs SET lease=0 WHERE key='example'")
        self.assertTrue(store.has_claimable('species'))
        await worker(store, 'species', handle, idle_timeout=0)
        self.assertEqual(seen, [{'id': 1}])
        self.assertFalse(store.has_claimable('species'))

    async def test_legacy_md_evidence_survives_classification_retry(self):
        payload = {'camera_id': 'A', 'event_id': 'one', 'filename': 'frame.jpg',
                   'path': str(self.image), 'detections': [], 'recover_legacy': True,
                   'legacy_summary': 'animal: 1', 'md_threshold': .25}
        boxes = [{'label': 'animal', 'conf': .8, 'bbox': [0, 0, 1, 1]}]
        detector = Mock()
        detector.detect.return_value = {'detections': boxes, 'threshold': .25}
        classifier = Mock()
        classifier.classify.return_value = {'status': 'error', 'error': 'temporary', 'detections': []}
        before = self.meta.read_bytes()
        with self.assertRaises(RuntimeError):
            await classify_job(self.metadata, payload, classifier, detector)
        classifier.classify.return_value = self.prediction.copy()
        await classify_job(self.metadata, payload, classifier, detector)
        detector.detect.assert_called_once_with(str(self.image), .25)
        classifier.classify.assert_called_with(str(self.image), boxes)
        stored = read_results(self.metadata, 'A', 'one')['frame.jpg']
        self.assertEqual(stored['md_recovery']['detections'], boxes)
        self.assertEqual(self.meta.read_bytes(), before)
        self.assertEqual(self.store.stats(), [])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.metadata = self.root / 'event_metadata'
        (self.metadata / 'A').mkdir(parents=True)
        self.meta = self.metadata / 'A' / 'one.json'
        self.meta.write_text(json.dumps({'labels': ['animal'], 'speciesnet': {'frame.jpg': {'status': 'pending'}}}), encoding='utf-8')
        self.image = self.root / 'frame.jpg'
        self.image.write_bytes(b'fixture')
        self.store = Store(self.root / 'pipeline.sqlite3')
        self.result = {'camera_id': 'A', 'event_id': 'one', 'filename': 'frame.jpg',
                       'speciesnet': {'status': 'pending'}, 'detections': [{'label': 'animal', 'conf': .92, 'bbox': [0, 0, 1, 1]}]}
        self.prediction = {'status': 'ok', 'detections': [{'accepted': True, 'candidates': [{'name': 'ニホンジカ', 'score': .9}]}]}

    def tearDown(self):
        self.tmp.cleanup()

    def test_md_priority_between_frames_and_retry_delay(self):
        store = self.store
        store.enqueue('s1', 'species', {})
        first = store.claim('species')
        store.enqueue('s2', 'species', {})
        store.enqueue('md', 'infer', {})
        self.assertIsNone(store.claim('infer'))
        store.complete(first)
        self.assertFalse(store.has_claimable('species'))
        self.assertIsNone(store.claim('species'))
        md = store.claim('infer')
        self.assertIsNone(store.claim('species'))
        store.retry(md, 'not available yet', delay=60)
        self.assertTrue(store.has_claimable('species'))
        self.assertEqual(store.claim('species')['key'], 's2')

    async def test_live_cycle_stops_after_first_accepted_frame(self):
        frames = {}
        for i, score in enumerate((.4, .95, .7), 1):
            name = f'{i}.jpg'
            tmp = self.root / 'incoming'
            tmp.write_bytes(b'image')
            self.store.accept(name, 'cycle', i, 'hash', tmp, self.root / name, {})
            self.store.complete(self.store.claim('infer'))
            detections = [{'label': 'animal', 'conf': score}, {'label': 'person', 'conf': .99}]
            self.store.result(name, dict(self.result, filename=name, detections=detections))
            frames[name] = {'status': 'pending', 'representative_only': True}
        self.meta.write_text(json.dumps({'speciesnet': frames}))
        def schedule():
            schedule_cycle(self.store, self.metadata, 'cycle', 'A', 'one')
        schedule()
        job = self.store.claim('species')
        self.assertEqual(job['payload']['filename'], '2.jpg')
        classifier = Mock()
        classifier.classify.side_effect = [
            {'status': 'ok', 'detections': [{'accepted': False}]}, self.prediction]
        async def run(job):
            await consume_species(self.store, self.metadata, job['payload'], classifier, None)
        await run(job)
        await run(job)  # replay after result persisted but before completion
        self.store.complete(job)
        self.store.enqueue('new-md', 'infer', {})
        self.assertIsNone(self.store.claim('species'))
        self.store.complete(self.store.claim('infer'))
        second = self.store.claim('species')
        self.assertEqual(second['payload']['filename'], '3.jpg')
        await run(second)
        self.store.complete(second)
        schedule()
        self.assertIsNone(self.store.claim('species'))
        self.assertEqual(classifier.classify.call_count, 2)
        self.assertEqual(read_results(self.metadata, 'A', 'one', frames)['1.jpg']['status'], 'skipped')
        self.assertEqual(len(read_results(self.metadata, 'A', 'one')), 2)

    def queue(self):
        with patch.dict('os.environ', {'SPECIESNET_ENABLED': 'true'}):
            enqueue_classification(self.store, 'A', 'one', self.image, self.result)
        return self.store.claim('species')

    async def test_only_md_animals_enter_species_queue(self):
        self.result['detections'] = [{'label': 'person', 'bbox': [0, 0, 1, 1]}]
        self.assertIsNone(self.queue())
        self.result['detections'] = []
        self.assertIsNone(self.queue())
        self.result['detections'] = [{'category': 0, 'bbox': [0, 0, 1, 1]}]
        self.assertIsNotNone(self.queue())

    async def test_notification_completes_while_classification_is_blocked(self):
        started, release = threading.Event(), threading.Event()
        notified = asyncio.Event()

        def slow_classify(*args):
            started.set()
            if not release.wait(5):
                raise RuntimeError('Test did not release classifier')
            return self.prediction

        job = self.queue()
        classification = asyncio.create_task(classify_job(self.metadata, job['payload'], Mock(classify=slow_classify)))
        self.store.enqueue('notify:test', 'notify', {})

        async def notify(payload):
            notified.set()

        notification = asyncio.create_task(worker(self.store, 'notify', notify))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            await asyncio.wait_for(notified.wait(), timeout=2)
            self.assertFalse(classification.done())
            self.assertEqual(read_results(self.metadata, 'A', 'one'), {})
        finally:
            release.set()
            await classification
            notification.cancel()
            await asyncio.gather(notification, return_exceptions=True)
        self.assertEqual(read_results(self.metadata, 'A', 'one')['frame.jpg']['status'], 'ok')

    async def test_retry_and_restart_retain_job_without_repeating_notification(self):
        job = self.queue()
        bad = Mock(classify=Mock(return_value={'status': 'error', 'error': 'download_failed'}))
        with self.assertRaises(RuntimeError):
            await classify_job(self.metadata, job['payload'], bad)
        self.store.retry(job, 'download_failed', delay=0)
        restarted = Store(self.store.path)
        retry = restarted.claim('species')
        self.assertEqual(retry['attempts'], 2)
        self.assertEqual(read_results(self.metadata, 'A', 'one')['frame.jpg']['status'], 'error')
        await classify_job(self.metadata, retry['payload'], Mock(classify=Mock(return_value=self.prediction)))
        restarted.complete(retry)
        self.assertIsNone(restarted.claim('notify'))
        self.assertEqual(restarted.job(job['key'])['state'], 'done')

    async def test_deduplication_and_lease_recovery(self):
        first = self.queue()
        self.assertIsNone(self.queue())
        with self.store.connect() as db:
            db.execute('UPDATE jobs SET lease=0 WHERE key=?', (first['key'],))
        second = Store(self.store.path).claim('species')
        self.assertEqual(first['key'], second['key'])
        self.assertNotEqual(first['token'], second['token'])

    async def test_deleted_event_not_resurrected_and_missing_image_reported(self):
        job = self.queue()
        classifier = Mock()
        self.image.unlink()
        await classify_job(self.metadata, job['payload'], classifier)
        classifier.classify.assert_not_called()
        self.assertEqual(read_results(self.metadata, 'A', 'one')['frame.jpg']['error'], 'source_image_missing')
        self.meta.unlink()
        await classify_job(self.metadata, job['payload'], classifier)
        self.assertFalse(self.meta.exists())

    async def test_late_results_survive_metadata_updates_and_manual_confirmation(self):
        job = self.queue()
        write_result(self.metadata, job['payload'], self.prediction)
        self.meta.write_text(json.dumps({'labels': ['animal']}), encoding='utf-8')
        observations = Observations(self.metadata, self.root / 'observation_annotations')
        principal = {'role': 'admin'}
        rows, _ = observations.read(principal)
        self.assertEqual(rows[0]['species_source'], 'ai')
        observations.save('A', 'one', Annotation(species=['イノシシ']), 'tester')
        rows, _ = observations.read(principal)
        self.assertEqual(rows[0]['species'], ['イノシシ'])
        self.assertEqual(rows[0]['ai_species'], ['ニホンジカ'])
        self.assertEqual(observations.read({'role': 'user', 'allowed_cameras': []})[0], [])

    async def test_detection_path_does_not_invoke_speciesnet(self):
        namespace = {'_model_lock': threading.Lock(), 'species_enabled': lambda: True,
                     '_analyze_image_for_cycle': Mock(return_value={'detections': []})}
        analyze = server_function('analyze_image_for_cycle', namespace)
        self.assertEqual(analyze('image', 'name', 'pi')['speciesnet']['status'], 'pending')
        with patch.dict('os.environ', {'SPECIESNET_DEVICE': ''}):
            self.assertEqual(SpeciesClassifier.from_env().device, 'cpu')

    async def test_aggregation_queues_classification_after_notification_is_scheduled(self):
        calls = []
        row = {'key': 'A:1', 'path': str(self.image), 'result': dict(self.result, inference_ms=10),
               'received': 1, 'idx': 1, 'payload': {'save_ms': 2}}
        store = Mock(images=Mock(return_value=[row]))

        async def process_cycle(event, data):
            calls.append('notification_scheduled')

        def enqueue(*args):
            calls.append('classification_queued')

        namespace = {'asyncio': asyncio, 'delivery_store': store,
                     'cycle_manager': Mock(process_cycle=process_cycle), 'schedule_cycle': enqueue,
                     'EVENT_METADATA_DIR': self.metadata}
        aggregate = server_function('aggregate_cloud_cycle', namespace)
        await aggregate({'cycle': 'A'})
        self.assertEqual(calls, ['notification_scheduled', 'classification_queued'])
        store.terminal.assert_called_once_with('A:1')


if __name__ == '__main__':
    unittest.main()
