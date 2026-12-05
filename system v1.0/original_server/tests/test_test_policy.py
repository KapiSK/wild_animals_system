import unittest
from original_server.test_policy import upload_policy, cycle_policy
from original_server.species_jobs import classification_progress


class TestDataPolicyTests(unittest.TestCase):
    def test_existing_uploads_remain_production(self):
        self.assertEqual(upload_policy({}), dict(is_test=False, include_in_statistics=True, send_notification=True))
        self.assertTrue(cycle_policy([{}, {}])['send_notification'])

    def test_test_defaults_and_explicit_opt_in(self):
        value = upload_policy({'X-Test-Data': 'true'})
        self.assertEqual(value, dict(is_test=True, include_in_statistics=False, send_notification=False))
        enabled = upload_policy({'X-Test-Data': 'true', 'X-Test-Notify': 'true', 'X-Test-Statistics': 'true'})
        self.assertTrue(enabled['send_notification'])
        self.assertFalse(cycle_policy([value, enabled])['send_notification'])
        self.assertFalse(cycle_policy([value, enabled])['include_in_statistics'])

    def test_progress_distinguishes_working_retry_and_hides_errors(self):
        row = {'camera_id': 'A', 'event_id': 'one', 'speciesnet': {'image.jpg': {'status': 'error'}}}
        for job, expected in [({'state': 'working'}, 'processing'),
                              ({'state': 'ready', 'error': 'private-path'}, 'retry'),
                              ({'state': 'ready'}, 'queued')]:
            result = classification_progress(row, lambda _: job)
            self.assertEqual(result[0]['state'], expected)
            self.assertNotIn('private-path', str(result))
