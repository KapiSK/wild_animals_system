import io
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer

from PIL import Image
import requests

from original_server.tools.test_web_gui import Handler


class WebGuiTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.headers = {'Origin': self.url, 'X-Test-GUI': '1'}
        self.fields = {'url': 'http://test.example:8000', 'camera': 'testcam01',
                       'sequence': '123', 'index': '1', 'token': 'secret-test-token'}
        image = io.BytesIO()
        Image.new('RGB', (8, 8), 'green').save(image, 'PNG')
        self.files = {'file': ('image.png', image.getvalue(), 'image/png')}

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_page_and_host_protection(self):
        response = requests.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('画像送信テスト', response.text)
        self.assertEqual(requests.get(self.url, headers={'Host': 'evil.example'}).status_code, 403)

    def test_upload_converts_and_uses_existing_sender(self):
        with patch('original_server.tools.test_web_gui.send_frame') as send:
            send.return_value = {'receipt_id': 'testcam01-123:1', 'duplicate': False}
            response = requests.post(self.url + '/api/send', data=self.fields,
                                     files=self.files, headers=self.headers)
            self.assertEqual(response.status_code, 200)
            args = send.call_args.args
            self.assertEqual(args[1:7], ('http://test.example:8000/upload', 'secret-test-token',
                                        'testcam01', '123', 1, args[6]))
            self.assertEqual(Image.open(io.BytesIO(args[6])).format, 'JPEG')
            self.assertNotIn('secret-test-token', response.text)

    def test_cross_origin_and_invalid_image_do_not_send(self):
        with patch('original_server.tools.test_web_gui.send_frame') as send:
            response = requests.post(self.url + '/api/send', data=self.fields, files=self.files,
                                     headers={**self.headers, 'Origin': 'http://evil.example'})
            self.assertEqual(response.status_code, 403)
            response = requests.post(self.url + '/api/send', data=self.fields,
                                     files={'file': ('bad.png', b'not an image')}, headers=self.headers)
            self.assertEqual(response.status_code, 400)
            send.assert_not_called()

    def test_upstream_failure_is_visible(self):
        with patch('original_server.tools.test_web_gui.send_frame', side_effect=RuntimeError('HTTP 401')):
            response = requests.post(self.url + '/api/send', data=self.fields,
                                     files=self.files, headers=self.headers)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()['error'], 'HTTP 401')


if __name__ == '__main__':
    unittest.main()
