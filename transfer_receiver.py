"""Import camera SFTP manifests through the edge server's durable HTTP API.

OpenSSH handles authentication and uploads; this process never opens an SSH port.
"""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import time
import uuid

import httpx
from dotenv import load_dotenv
from pipeline_common import image_identity, sync_directory

logger = logging.getLogger(__name__)


def publish(path, value):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


class Inbox:
    def __init__(self, root, api_url, api_token, min_free=64 * 1024 * 1024):
        self.root = Path(root)
        self.api_url = api_url.rstrip('/')
        self.api_token = api_token
        self.min_free = min_free
        for name in ('incoming', 'receipts'):
            (self.root / name).mkdir(parents=True, exist_ok=True)

    def process(self, ready, client):
        token = ready.stem
        if not re.fullmatch(r'[0-9a-f]{32}', token):
            raise ValueError('Invalid transfer token')
        data_path = ready.with_suffix('.data')
        if ready.is_symlink() or data_path.is_symlink():
            raise ValueError('Symlink uploads are not supported')
        if ready.stat().st_size > 16384:
            raise ValueError('Manifest too large')
        manifest = json.loads(ready.read_text(encoding='utf-8'))
        if manifest.get('version') != 1 or manifest.get('kind') not in ('image', 'log'):
            raise ValueError('Unsupported manifest')
        is_image = manifest['kind'] == 'image'
        limit = (16 if is_image else 2) * 1024 * 1024
        size = manifest.get('size')
        digest = manifest.get('sha256', '')
        if type(size) is not int or not 0 < size <= limit:
            raise ValueError('Invalid size')
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('Invalid SHA256')
        filename = manifest.get('filename', '')
        if not isinstance(filename, str) or '/' in filename or '\\' in filename:
            raise ValueError('Invalid filename')
        if is_image:
            _, _, receipt_id = image_identity(filename, manifest.get('cycle_id'), manifest.get('image_index'))
        else:
            receipt_id = 'log:' + digest
        # Bounded read creates a stable snapshot even if the uploader rewrites it.
        with data_path.open('rb') as stream:
            data = stream.read(limit + 1)
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Data size/hash mismatch')
        headers = {'X-API-KEY': self.api_token, 'X-Content-SHA256': digest,
                   'Content-Type': 'image/jpeg' if is_image else 'text/plain'}
        if is_image:
            headers.update({'X-File-Name': filename, 'X-Cycle-Id': manifest['cycle_id'],
                            'X-Img-Index': str(manifest['image_index'])})
            if manifest.get('captured_at'):
                headers['X-Captured-At'] = str(manifest['captured_at'])
        response = client.post(self.api_url + ('/upload' if is_image else '/esp_log'),
                               content=data, headers=headers)
        response.raise_for_status()
        receipt = response.json()
        if (receipt.get('status') != 'ok' or receipt.get('sha256') != digest or
                (is_image and receipt.get('receipt_id') != receipt_id)):
            raise ValueError('API did not confirm matching durable receipt')
        publish(self.root / 'receipts' / (token + '.json'),
                {'status': 'ok', 'sha256': digest, 'receipt_id': receipt_id})
        # Receipt first: a crash before cleanup is safely retried by the API.
        ready.unlink()
        data_path.unlink(missing_ok=True)
        sync_directory(ready.parent)

    def scan(self, client):
        try:
            response = client.get(self.api_url + '/healthz')
            response.raise_for_status()
            status = response.json()
            healthy = status.get('status') == 'ok' and shutil.disk_usage(self.root).free >= self.min_free
        except (httpx.HTTPError, ValueError):
            healthy = False
        publish(self.root / 'status.json',
                {'status': 'ok' if healthy else 'unavailable', 'utc_epoch': int(time.time())})
        if not healthy:
            return
        for ready in sorted((self.root / 'incoming').glob('*.ready')):
            try:
                self.process(ready, client)
            except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError):
                # No success ACK on failure. Keep data for diagnosis/retry.
                logger.exception('Transfer retained: %s', ready.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--transport', choices=['sftp'], default='sftp')
    parser.add_argument('--role', choices=['edge'], default='edge')
    parser.add_argument('--env-file', required=True)
    args = parser.parse_args()
    load_dotenv(args.env_file)
    token = os.environ.get('API_TOKEN')
    if not token or token == 'CHANGE_ME':
        parser.error('Set API_TOKEN to match KD_pi_server/.env')
    inbox = Inbox(os.environ['TRANSFER_ROOT'], os.getenv('INGEST_API_URL', 'http://127.0.0.1:8000'),
                  token, int(os.getenv('MIN_FREE_MB', '64')) * 1024 * 1024)
    logging.basicConfig(level=logging.INFO)
    with httpx.Client(timeout=10, trust_env=False) as client:
        while True:
            inbox.scan(client)
            time.sleep(0.25)


if __name__ == '__main__':
    main()
