import tempfile
import unittest
from pathlib import Path

from pipeline_common import Store


class QueuePriorityTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.store = Store(root / 'jobs.sqlite')
        for cycle, start in [('cam-9999', 10), ('cam-0001', 20), ('ftp_a-123', 30)]:
            for index in (1, 2, 3):
                key = f'{cycle}:{index}'
                source = root / 'upload'
                source.write_bytes(b'image')
                self.store.accept(key, cycle, index, 'digest', source,
                                  root / f'{cycle}-{index}.jpg', {'received_at': start + index})
                self.store.enqueue('forward:' + key, 'forward', {'key': key})
            self.store.enqueue('aggregate:' + cycle + ':1,2,3', 'aggregate', {'cycle': cycle})
            self.store.enqueue('notify:' + cycle, 'notify', {'origin_cycle': cycle})

    def test_latest_cycle_then_fifo_slot_per_worker(self):
        for kind in ('infer', 'forward'):
            for suffix in ('ftp_a-123:1', 'ftp_a-123:2', 'ftp_a-123:3', 'cam-9999:1',
                           'cam-0001:1'):
                job = self.store.claim(kind)
                self.assertEqual(job['key'], kind + ':' + suffix)
                self.store.complete(job)

    def test_cloud_uses_arrival_not_enqueue_or_filename_order(self):
        with self.store.connect() as db:
            db.execute("UPDATE images SET received=100 WHERE cycle='cam-0001' AND idx=3")
        self.assertEqual(self.store.claim('aggregate')['key'], 'aggregate:cam-0001:1,2,3')
        self.assertEqual(self.store.claim('notify')['key'], 'notify:cam-0001')

    def test_retry_delay_and_leases_are_respected(self):
        job = self.store.claim('notify')
        self.store.retry(job, 'offline', delay=600)
        self.assertEqual(self.store.claim('notify')['key'], 'notify:cam-0001')
        self.assertEqual(self.store.claim('notify')['key'], 'notify:cam-9999')
        self.assertIsNone(self.store.claim('notify'))
        with self.store.connect() as db:
            db.execute("UPDATE jobs SET lease=0 WHERE key='notify:cam-0001'")
        self.assertEqual(self.store.claim('notify')['key'], 'notify:cam-0001')

    def test_other_queue_order_unchanged(self):
        for key in ('species:z', 'species:a'):
            self.store.enqueue(key, 'species', {})
        self.assertIsNone(self.store.claim('species'))
        while job := self.store.claim('infer'):
            self.store.complete(job)
        self.assertEqual(self.store.claim('species')['key'], 'species:a')
