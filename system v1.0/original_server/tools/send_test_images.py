"""Send a three-frame camera event using the edge server's HTTP protocol."""
import argparse
import getpass
import hashlib
import io
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageOps


def jpeg_bytes(path):
    """Validate JPEGs; convert other image formats without changing source files."""
    with Image.open(path) as image:
        image.load()
        if image.format == 'JPEG':
            if hasattr(path, 'read'):
                path.seek(0)
                data = path.read()
            else:
                data = Path(path).read_bytes()
        else:
            output = io.BytesIO()
            ImageOps.exif_transpose(image).convert('RGB').save(output, 'JPEG', quality=95)
            data = output.getvalue()
    if len(data) > 16 * 1024 * 1024:
        raise ValueError(f'Image exceeds the server limit of 16 MiB: {path}')
    return data


def send_frame(session, url, token, camera, sequence, index, data, attempts=3, timeout=30, include_statistics=False, send_notification=False):
    cycle = f'{camera}-{sequence}'
    filename = f'pi_Rcv{time.strftime("%H%M%S")}_{cycle}-{index}.jpg'
    digest = hashlib.sha256(data).hexdigest()
    headers = {
        'X-Test-Data': 'true', 'X-Test-Statistics': str(include_statistics).lower(),
        'X-Test-Notify': str(send_notification).lower(),
        'X-API-KEY': token, 'X-Cycle-Id': cycle, 'X-Img-Index': str(index),
        'X-Content-SHA256': digest, 'X-File-Size': str(len(data)),
        'X-Edge-Received-At': str(time.time()),
        'X-Edge-Decision': 'positive', 'X-Transfer-Reason': 'positive',
    }
    for attempt in range(attempts):
        try:
            response = session.post(url, headers=headers,
                                    files={'file': (filename, data, 'image/jpeg')},
                                    timeout=timeout, allow_redirects=False)
        except requests.RequestException:
            if attempt + 1 == attempts:
                raise RuntimeError('Connection failed or timed out; receipt is unconfirmed.') from None
        else:
            if response.status_code == 200:
                try:
                    receipt = response.json()
                except ValueError:
                    raise RuntimeError('Server returned invalid JSON.') from None
                if not isinstance(receipt, dict) or any((
                    receipt.get('status') != 'ok',
                    receipt.get('receipt_id') != f'{cycle}:{index}',
                    receipt.get('sha256') != digest,
                )):
                    raise RuntimeError('Server returned a mismatched receipt.')
                return receipt
            if response.status_code not in (408, 429) and response.status_code < 500:
                raise RuntimeError(f'Upload rejected: HTTP {response.status_code} '
                                   '(check API_TOKEN, URL, and event ID).')
            if attempt + 1 == attempts:
                raise RuntimeError(f'Upload failed: HTTP {response.status_code}')
        time.sleep(min(2 ** attempt, 8))


def main(argv=None):
    parser = argparse.ArgumentParser(description='エッジを模倣して画像3枚のイベントを送信します。実際の通知も発生します。')
    parser.add_argument('images', nargs='+', type=Path, help='画像1枚（3回送信）または異なる3枚')
    parser.add_argument('--url', required=True, help='例: http://100.75.119.78:8000 または /upload 付きURL')
    parser.add_argument('--camera-id', default='testcam01', help='英数字とハイフン（既定: testcam01）')
    parser.add_argument('--sequence', help='数字のイベント番号。省略時は自動生成。再送時は同じ番号を指定')
    parser.add_argument('--timeout', type=float, default=30, help='各リクエストのタイムアウト秒')
    parser.add_argument('--include-statistics', action='store_true', help='テスト画像を通常の統計に含める')
    parser.add_argument('--send-notification', action='store_true', help='テストでも通知メールを送る')
    args = parser.parse_args(argv)
    if len(args.images) not in (1, 3):
        parser.error('画像は1枚または3枚を指定してください。')
    if not re.fullmatch(r'[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)*', args.camera_id) or 'X' in args.camera_id:
        parser.error('camera-idは英数字とハイフンで指定してください（大文字Xはサーバーの予約文字）。')
    if args.sequence is not None and not re.fullmatch(r'[0-9]+', args.sequence):
        parser.error('sequenceは数字のみで指定してください。')
    if not 0 < args.timeout < float('inf'):
        parser.error('timeoutは正の有限値で指定してください。')
    url = args.url.rstrip('/')
    parts = urlsplit(url)
    if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.username
            or parts.password or parts.query or parts.fragment or parts.path not in ('', '/upload')):
        parser.error('URLには http(s)://ホスト:ポート またはその /upload を指定してください。')
    if not parts.path:
        url += '/upload'
    try:
        frames = [jpeg_bytes(path) for path in args.images]
        if len(frames) == 1:
            frames *= 3
        token = os.getenv('API_TOKEN') or getpass.getpass('サーバーのAPI_TOKEN: ')
        if not token.strip():
            raise ValueError('API_TOKENが空です。')
        sequence = args.sequence or str(time.time_ns())
        print(f'camera={args.camera_id} sequence={sequence}', flush=True)
        print(f'テスト送信：通常集計={args.include_statistics} 通知={args.send_notification}', flush=True)
        with requests.Session() as session:
            for index, data in enumerate(frames, 1):
                receipt = send_frame(session, url, token, args.camera_id, sequence, index, data,
                                     timeout=args.timeout, include_statistics=args.include_statistics,
                                     send_notification=args.send_notification)
                print(f'{index}/3 accepted: {receipt["receipt_id"]} '
                      f'duplicate={receipt.get("duplicate", False)}', flush=True)
        print('全画像の受領を確認しました。検出・分類は非同期です。Web画面を更新してください。')
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
