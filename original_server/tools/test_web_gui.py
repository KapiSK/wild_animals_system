"""Loopback-only browser interface for the edge upload simulator."""
import argparse
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import requests

try:
    from .send_test_images import jpeg_bytes, send_frame
except ImportError:
    from send_test_images import jpeg_bytes, send_frame


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log image names, credentials, or request bodies.

    def reply(self, status, data, content_type='application/json; charset=utf-8'):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.end_headers()
        self.wfile.write(body)

    def local_request(self):
        port = self.server.server_port
        return self.headers.get('Host') in (f'127.0.0.1:{port}', f'localhost:{port}')

    def do_GET(self):
        if not self.local_request():
            return self.reply(403, {'error': 'ローカルURLからアクセスしてください。'})
        if self.path in ('/ui-assets/common.css', '/ui-assets/common.js'):
            path = Path(__file__).parents[1] / 'ui' / self.path.rsplit('/', 1)[-1]
            return self.reply(200, path.read_bytes(), 'text/css; charset=utf-8' if path.suffix == '.css'
                              else 'application/javascript; charset=utf-8')
        if self.path != '/':
            return self.reply(404, {'error': 'Not found'})
        self.reply(200, Path(__file__).with_name('test_web_gui.html').read_bytes(),
                   'text/html; charset=utf-8')

    def do_POST(self):
        origin = self.headers.get('Origin')
        if (not self.local_request() or self.headers.get('X-Test-GUI') != '1'
                or origin != 'http://' + self.headers.get('Host', '')):
            return self.reply(403, {'error': 'GUI画面から送信してください。'})
        if self.path != '/api/send':
            return self.reply(404, {'error': 'Not found'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 20 * 1024 * 1024:
                raise ValueError('入力画像は20 MiB以下にしてください。')
            content_type = self.headers.get('Content-Type', '')
            if not content_type.startswith('multipart/form-data;'):
                raise ValueError('画像フォームが必要です。')
            self.connection.settimeout(30)
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError('画像の受信が途中で終了しました。')
            message = BytesParser(policy=default).parsebytes(
                f'Content-Type: {content_type}\r\n\r\n'.encode() + body)
            fields = {part.get_param('name', header='content-disposition'):
                      part.get_payload(decode=True) for part in message.iter_parts()}
            def field(name):
                return fields.get(name, b'').decode('utf-8')
            url = field('url').strip().rstrip('/')
            parts = urlsplit(url)
            if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username
                    or parts.password or parts.query or parts.fragment or parts.path not in ('', '/upload')):
                raise ValueError('送信先は http(s)://ホスト:ポート または /upload 付きURLを指定してください。')
            if not parts.path:
                url += '/upload'
            camera, sequence, index = field('camera'), field('sequence'), field('index')
            if not re.fullmatch(r'[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)*', camera) or 'X' in camera:
                raise ValueError('カメラIDは英数字とハイフンで指定してください（大文字Xを除く）。')
            if not re.fullmatch(r'[0-9]{1,30}', sequence) or index not in ('1', '2', '3'):
                raise ValueError('イベント番号または画像番号が不正です。')
            token = field('token').strip()
            if not token or '\r' in token or '\n' in token:
                raise ValueError('API_TOKENを入力してください。')
            data = jpeg_bytes(io.BytesIO(fields.get('file', b'')))
            with requests.Session() as session:
                receipt = send_frame(session, url, token, camera, sequence, int(index), data,
                    include_statistics=field('include_statistics') == 'true',
                    send_notification=field('send_notification') == 'true')
            # Only return the fields used by the GUI, never upstream diagnostics.
            self.reply(200, {'receipt_id': receipt['receipt_id'],
                             'duplicate': bool(receipt.get('duplicate'))})
        except ValueError as exc:
            self.reply(400, {'error': str(exc)})
        except RuntimeError as exc:
            self.reply(502, {'error': str(exc)})
        except Exception:
            self.reply(400, {'error': '処理できませんでした。画像形式・サイズ・接続先を確認してください。'})


def main():
    parser = argparse.ArgumentParser(description='ブラウザで画像送信テスト（PCローカル専用）')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'ブラウザで http://127.0.0.1:{server.server_port} を開いてください。終了: Ctrl+C', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
