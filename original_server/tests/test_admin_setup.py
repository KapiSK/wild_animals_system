import ast
import asyncio
import hashlib
import io
from pathlib import Path
import re
import time
import unittest

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.testclient import TestClient
from PIL import Image

from pipeline_common import image_identity


def function(name, namespace):
    source = Path(__file__).parents[1] / 'server.py'
    tree = ast.parse(source.read_text(encoding='utf-8'))
    node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source), 'exec'), namespace)
    return namespace[name]


class AdminSetupTests(unittest.TestCase):
    def setUp(self):
        self.received = []
        self.policies = []
        def admin(request: Request):
            if request.headers.get('x-role') != 'admin':
                raise HTTPException(403)
            return {'role': 'admin'}
        async def upload(request, file, api_key):
            from original_server.test_policy import upload_policy
            self.policies.append(upload_policy(request.headers))
            data = await file.read()
            self.assertEqual(api_key, 'server-token')
            cycle, index, key = image_identity(file.filename,
                request.headers['x-cycle-id'], request.headers['x-img-index'])
            self.assertEqual(hashlib.sha256(data).hexdigest(), request.headers['x-content-sha256'])
            self.assertEqual(Image.open(io.BytesIO(data)).format, 'JPEG')
            self.received.append((cycle, index))
            return {'status': 'ok', 'receipt_id': key}
        namespace = dict(globals(), __package__='original_server', verify_admin=admin,
                         upload_image=upload, API_TOKEN='server-token')
        app = FastAPI()
        app.add_api_route('/api/admin/test-image', function('admin_test_image', namespace), methods=['POST'])
        self.client = TestClient(app)
        image = io.BytesIO()
        Image.new('RGB', (8, 8), 'green').save(image, 'PNG')
        self.image = image.getvalue()

    def test_admin_images_use_normal_upload_contract(self):
        for index in range(1, 4):
            response = self.client.post('/api/admin/test-image', headers={'x-role': 'admin'},
                data={'camera': 'testcam01', 'sequence': '123', 'index': index},
                files={'file': ('animal.png', self.image, 'image/png')})
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.received, [('testcam01-123', i) for i in range(1, 4)])
        self.assertTrue(all(p['is_test'] and not p['send_notification'] and not p['include_in_statistics'] for p in self.policies))

    def test_notification_and_statistics_can_be_enabled_for_test_upload(self):
        response = self.client.post('/api/admin/test-image', headers={'x-role': 'admin'},
            data={'camera': 'testcam01', 'sequence': '124', 'index': 1,
                  'include_statistics': 'true', 'send_notification': 'true'},
            files={'file': ('animal.png', self.image, 'image/png')})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.policies[0], dict(is_test=True, include_in_statistics=True, send_notification=True))

    def test_unauthorized_and_invalid_camera_cannot_upload(self):
        args = {'data': {'camera': 'testcam01', 'sequence': '123', 'index': 1},
                'files': {'file': ('animal.png', self.image, 'image/png')}}
        self.assertEqual(self.client.post('/api/admin/test-image', **args).status_code, 403)
        args['data']['camera'] = '../outside'
        self.assertEqual(self.client.post('/api/admin/test-image', headers={'x-role': 'admin'},
                                          **args).status_code, 422)
        self.assertEqual(self.received, [])

    def test_admin_page_contains_settings_and_test_form(self):
        namespace = dict(globals(), security=HTTPBasic(auto_error=False),
            get_optional_principal=lambda *_: {'role': 'admin'},
            THEME_TOGGLE_SCRIPT='', THEME_TOGGLE_UI='', get_env_badge=lambda *_: '',
            APP_DIR=str(Path(__file__).parents[1]))
        page = asyncio.run(function('admin_dashboard', namespace)(None, None))
        self.assertNotIn('__RUNTIME_SETTINGS__', page)
        for element in ('runtime-form', 'setup-test-send', 'access-setup', 'camera-registered'):
            self.assertIn(f'id="{element}"', page)


if __name__ == '__main__':
    unittest.main()
