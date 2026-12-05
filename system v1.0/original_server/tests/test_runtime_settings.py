import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from original_server.runtime_settings import Settings, SettingsStore, install_settings_routes


class RuntimeSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / '.env'
        self.path.write_text("# keep me\nAPI_TOKEN='private'\nSENDER_PASSWORD='secret'\n", encoding='utf-8')
        app = FastAPI()
        def admin(request: Request):
            if request.headers.get('x-role') != 'admin':
                raise HTTPException(403)
            return {'role': 'admin'}
        with patch.dict('os.environ', {'SENDER_PASSWORD': 'secret'}, clear=True):
            self.store = install_settings_routes(app, self.path, admin)
        self.client = TestClient(app)
        self.headers = {'x-role': 'admin'}

    def tearDown(self):
        self.tmp.cleanup()

    def test_auth_and_secret_redaction(self):
        self.assertEqual(self.client.get('/api/config/runtime').status_code, 403)
        self.assertEqual(self.client.post('/api/config/runtime', json={}).status_code, 403)
        response = self.client.get('/api/config/runtime', headers=self.headers)
        self.assertNotIn('secret', response.text)
        self.assertNotIn('private', response.text)
        self.assertTrue(response.json()['saved']['password_configured'])

    def test_save_preserves_keys_and_password_and_requires_restart(self):
        response = self.client.post('/api/config/runtime', headers=self.headers,
            json=Settings(SPECIESNET_COUNTRY='JPN').model_dump())
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['restart_required'])
        self.assertEqual(data['active']['SPECIESNET_COUNTRY'], '')
        self.assertEqual(data['saved']['SPECIESNET_COUNTRY'], 'JPN')
        saved = dotenv_values(self.path)
        self.assertEqual(saved['API_TOKEN'], 'private')
        self.assertEqual(saved['SENDER_PASSWORD'], 'secret')
        self.assertIn('# keep me', self.path.read_text())
        restarted = SettingsStore(self.path, saved)
        self.assertFalse(restarted.state()['restart_required'])

    def test_invalid_input_never_changes_file(self):
        before = self.path.read_bytes()
        for changes in [{'SPECIESNET_COUNTRY': 'XXX'}, {'SPECIESNET_MIN_CONF': 2},
                        {'SPECIESNET_CPU_THREADS': 0}, {'SMTP_PORT': 0},
                        {'SENDER_EMAIL': 'a\nAPI_TOKEN=injected'}, {'SPECIESNET_DEVICE': 'shell'}]:
            data = Settings().model_dump() | changes
            self.assertEqual(self.client.post('/api/config/runtime', json=data,
                                             headers=self.headers).status_code, 422)
        self.assertEqual(before, self.path.read_bytes())

    def test_atomic_write_failure_preserves_existing_file(self):
        before = self.path.read_bytes()
        with patch('original_server.runtime_settings.os.replace', side_effect=OSError('disk full')):
            response = self.client.post('/api/config/runtime', headers=self.headers,
                json=Settings(SPECIESNET_COUNTRY='JPN').model_dump())
        self.assertEqual(response.status_code, 500)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(list(self.path.parent.glob('.settings-*')), [])

    def test_secret_quotes_roundtrip(self):
        password = "contains'quote\\and$dollar"
        self.store.save(Settings(SENDER_PASSWORD=password))
        self.assertEqual(dotenv_values(self.path, interpolate=False)['SENDER_PASSWORD'], password)


if __name__ == '__main__':
    unittest.main()
