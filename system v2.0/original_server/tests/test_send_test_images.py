import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from email.parser import BytesParser
from email.policy import default
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image
import requests

from original_server.tools.send_test_images import main, send_frame
from pipeline_common import image_identity


class TestEdgeSimulator(unittest.TestCase):
    def setUp(self):
        self.uploads = []
        self.statuses = []
        self.bad_receipt = False
        self.accepted = set()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                message = BytesParser(policy=default).parsebytes(
                    f'Content-Type: {self.headers["Content-Type"]}\r\n\r\n'.encode() + body)
                part = next(message.iter_parts())
                data = part.get_payload(decode=True)
                cycle, index, key = image_identity(part.get_filename(),
                    self.headers['X-Cycle-Id'], self.headers['X-Img-Index'])
                owner.uploads.append((self.path, dict(self.headers), data, cycle, index))
                status = owner.statuses.pop(0) if owner.statuses else 200
                duplicate = key in owner.accepted
                if status == 200:
                    owner.accepted.add(key)
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'status': 'ok', 'receipt_id': key,
                    'sha256': 'bad' if owner.bad_receipt else hashlib.sha256(data).hexdigest(),
                    'duplicate': duplicate}).encode())

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_png_becomes_complete_three_frame_event(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / '任意の画像.png'
            Image.new('RGBA', (12, 12), (0, 128, 0, 255)).save(path)
            original = path.read_bytes()
            with patch.dict('os.environ', {'API_TOKEN': 'test-token'}):
                self.assertEqual(main(['--url', self.url, '--sequence', '123', str(path)]), 0)
            self.assertEqual(path.read_bytes(), original)
        self.assertEqual([row[4] for row in self.uploads], [1, 2, 3])
        for url, headers, data, cycle, _ in self.uploads:
            self.assertEqual(url, '/upload')
            self.assertEqual(cycle, 'testcam01-123')
            self.assertEqual(headers['X-API-KEY'], 'test-token')
            self.assertEqual(int(headers['X-File-Size']), len(data))
            self.assertEqual(headers['X-Content-SHA256'], hashlib.sha256(data).hexdigest())
            self.assertEqual(Image.open(io.BytesIO(data)).format, 'JPEG')

    def test_transient_failure_reuses_identity_and_bytes(self):
        self.statuses = [503, 200]
        with requests.Session() as session, patch('original_server.tools.send_test_images.time.sleep'):
            send_frame(session, self.url + '/upload', 'token', 'testcam01', '123', 1, b'jpeg')
        first, second = self.uploads
        self.assertEqual(first[0], second[0])
        self.assertEqual(first[2:], second[2:])
        self.assertEqual({k: v for k, v in first[1].items() if k.startswith('X-')},
                         {k: v for k, v in second[1].items() if k.startswith('X-')})

    def test_auth_failure_is_not_retried(self):
        self.statuses = [401]
        with requests.Session() as session:
            with self.assertRaisesRegex(RuntimeError, '401'):
                send_frame(session, self.url + '/upload', 'token', 'testcam01', '123', 1, b'jpeg')
        self.assertEqual(len(self.uploads), 1)

    def test_mismatched_receipt_fails(self):
        self.bad_receipt = True
        with requests.Session() as session:
            with self.assertRaisesRegex(RuntimeError, 'mismatched'):
                send_frame(session, self.url + '/upload', 'token', 'testcam01', '123', 1, b'jpeg')


if __name__ == '__main__':
    unittest.main()
