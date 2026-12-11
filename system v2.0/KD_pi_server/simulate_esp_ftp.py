"""Send one three-JPEG ESP camera cycle to the edge FTP receiver."""
import argparse
import ftplib
import getpass
import hashlib
import io
import json
from pathlib import Path
import secrets
import sys
import time
import uuid


def read_json(ftp, path):
    buffer = io.BytesIO()
    ftp.retrbinary(f'RETR {path}', buffer.write)
    return json.loads(buffer.getvalue())


def send_image(ftp, cycle, index, data):
    digest = hashlib.sha256(data).hexdigest()
    manifest = dict(version=1, kind='image', filename=f'{cycle}-{index}d.jpg',
                    cycle_id=cycle, image_index=index, size=len(data), sha256=digest)
    token = uuid.uuid4().hex
    base = f'incoming/{token}'
    print(f'送信 {manifest["filename"]} ({len(data)} bytes) token={token}', flush=True)
    for part, final, body in [('data', 'data', data), ('json', 'ready', json.dumps(manifest).encode())]:
        ftp.storbinary(f'STOR {base}.{part}.part', io.BytesIO(body))
        ftp.rename(f'{base}.{part}.part', f'{base}.{final}')

    receipt_id = f'{cycle}:{index}'
    deadline = time.monotonic() + 90
    while True:
        try:
            receipt = read_json(ftp, f'receipts/{token}.json')
            break
        except ftplib.error_perm as exc:
            if not str(exc).startswith('550'):
                raise
            if time.monotonic() >= deadline:
                raise TimeoutError(f'受領確認タイムアウト: {receipt_id} token={token}') from exc
            time.sleep(1)
    if (receipt.get('status'), receipt.get('receipt_id'), receipt.get('sha256')) != ('ok', receipt_id, digest):
        raise ValueError(f'受領内容の不一致: {receipt_id} token={token}')
    print(f'受領 OK {receipt_id}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', type=Path, nargs=3, metavar='JPEG')
    parser.add_argument('--host', default='192.168.8.16')
    parser.add_argument('--port', type=int, default=2121)
    parser.add_argument('--sequence', type=int, help='再送時は同じ8桁の番号を指定')
    args = parser.parse_args()
    sequence = args.sequence if args.sequence is not None else secrets.randbelow(99_999_999) + 1
    if not 1 <= sequence <= 99_999_999:
        parser.error('--sequence は 1〜99999999 を指定してください')
    images = []
    for path in args.images:
        with path.open('rb') as source:
            data = source.read(16 * 1024 * 1024 + 1)
        if len(data) > 16 * 1024 * 1024 or not data.startswith(b'\xff\xd8'):
            parser.error(f'16 MiB以下のJPEGを指定してください: {path}')
        images.append(data)

    cycle = f'020000000001-{sequence:08d}'
    print(f'テストサイクル {cycle} → {args.host}:{args.port} (camera)', flush=True)
    password = getpass.getpass('camera のFTPパスワード: ')
    with ftplib.FTP() as ftp:
        ftp.connect(args.host, args.port, timeout=15)
        ftp.login('camera', password)
        status = read_json(ftp, 'status.json')
        if status.get('role') != 'edge' or status.get('status') != 'ok' or 'image' not in status.get('kinds', []):
            raise ValueError(f'エッジの受信準備を確認できません: {status}')
        for index, data in enumerate(images, 1):
            send_image(ftp, cycle, index, data)
    print(f'3/3 枚をエッジが受領しました。推論ログの検索文字列: Cycle={cycle}')


if __name__ == '__main__':
    try:
        main()
    except ftplib.all_errors + (ValueError,) as exc:
        sys.exit(f'送信失敗: {exc}')
