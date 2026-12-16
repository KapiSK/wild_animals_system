"""Import SFTP manifests through an edge/cloud server's local durable HTTP API.

OpenSSH handles authentication and uploads; this process never opens an SSH port.
"""
import argparse
import contextlib
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import time
import uuid
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv
from pipeline_common import image_identity, sync_directory
from transfer_protocol import IMAGE_HEADERS, VIDEO_HEADERS, LIMITS, ROLE_KINDS, validate_manifest

logger = logging.getLogger(__name__)


class InvalidTransfer(ValueError):
    """Malformed input, distinct from a bad response from the local API."""


def transfer_signature(ready):
    result = []
    for path in (ready, ready.with_suffix('.data')):
        try:
            info = path.lstat()
        except FileNotFoundError:
            result.append(None)
            continue
        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Not a regular transfer file')
        result.append((info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return tuple(result)


@contextlib.contextmanager
def regular_file(path, limit):
    # On Linux, reject symlinks atomically and never block on an uploaded FIFO.
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    if path.is_symlink():
        raise ValueError('Symlink uploads are not supported')
    fd = os.open(path, flags)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise InvalidTransfer('Invalid uploaded file type/size')
        yield stream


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
    def __init__(self, root, api_url, api_token, min_free=64 * 1024 * 1024, role='edge'):
        self.root = Path(root)
        self.api_url = api_url.rstrip('/')
        self.api_token = api_token
        self.min_free = min_free
        if role not in ROLE_KINDS:
            raise ValueError('Unknown receiver role')
        self.role = role
        self.retry_schedule = {}
        self.invalid_since = {}
        for name in ('incoming', 'receipts'):
            if (self.root / name).is_symlink():
                raise ValueError('Inbox directories must not be symlinks')
            (self.root / name).mkdir(parents=True, exist_ok=True)
        self.processing = self.root / '.processing'
        if self.processing.is_symlink():
            raise ValueError('Snapshot directory must not be a symlink')
        self.processing.mkdir(mode=0o700, exist_ok=True)

    def process(self, ready, client):
        token = ready.stem
        if not re.fullmatch(r'[0-9a-f]{32}', token):
            raise ValueError('Invalid transfer token')
        data_path = ready.with_suffix('.data')
        with regular_file(ready, 16384) as source:
            body = source.read(16385)
        if len(body) > 16384:
            raise InvalidTransfer('Manifest too large')
        try:
            manifest = json.loads(body)
            receipt_id = validate_manifest(manifest, self.role)
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise InvalidTransfer('Invalid manifest') from exc
        is_image = manifest['kind'] == 'image'
        size, digest, filename = manifest['size'], manifest['sha256'], manifest['filename']
        if shutil.disk_usage(self.root).free < self.min_free + size:
            raise OSError('Insufficient storage for a stable upload snapshot')
        headers = {'X-API-KEY': self.api_token, 'X-Content-SHA256': digest,
                   'X-File-Size': str(size)}
        if is_image:
            cycle, index, _ = image_identity(filename, manifest.get('cycle_id'), manifest.get('image_index'))
            headers.update({'X-File-Name': filename, 'X-Cycle-Id': cycle, 'X-Img-Index': str(index)})
            headers.update({header: str(manifest[key]) for key, header in IMAGE_HEADERS.items()
                            if manifest.get(key) is not None})
        # Snapshot before calling the API: uploaders may still hold a write handle.
        # Disk-backed streaming keeps memory bounded even with concurrent imports.
        with tempfile.TemporaryFile(dir=self.processing) as snapshot:
            calculated, count = hashlib.sha256(), 0
            with regular_file(data_path, LIMITS[manifest['kind']]) as source:
                while chunk := source.read(64 * 1024):
                    count += len(chunk)
                    if count > size:
                        raise InvalidTransfer('Data size mismatch')
                    calculated.update(chunk)
                    snapshot.write(chunk)
            if count != size or calculated.hexdigest() != digest:
                raise InvalidTransfer('Data size/hash mismatch')
            snapshot.seek(0)
            if self.role == 'cloud' and manifest['kind'] in ('image', 'video'):
                is_video = manifest['kind'] == 'video'
                if is_video:
                    headers.update({header: manifest[key] for key, header in VIDEO_HEADERS.items()})
                response = client.post(self.api_url + ('/upload_video' if is_video else '/upload'), headers=headers,
                                       files={'file': (filename, snapshot, 'video/quicktime' if is_video else 'image/jpeg')})
            else:
                endpoint = ('/upload' if is_image else '/esp_log' if self.role == 'edge'
                            else '/api/telemetry' if manifest['kind'] == 'telemetry' else '/api/v1/heartbeat')
                headers['Content-Type'] = ('image/jpeg' if is_image else 'text/plain'
                                           if self.role == 'edge' else 'application/json')
                headers['Content-Length'] = str(size)
                response = client.post(self.api_url + endpoint, headers=headers,
                                       content=iter(lambda: snapshot.read(64 * 1024), b''))
        response.raise_for_status()
        receipt = response.json()
        if (not isinstance(receipt, dict) or receipt.get('status') != 'ok' or receipt.get('sha256') != digest or
                (manifest['kind'] != 'log' and receipt.get('receipt_id') != receipt_id)):
            raise ValueError('API did not confirm matching durable receipt')
        publish(self.root / 'receipts' / (token + '.json'),
                {'status': 'ok', 'sha256': digest, 'receipt_id': receipt_id})
        # Receipt first: a crash before cleanup is safely retried by the API.
        ready.unlink()
        data_path.unlink(missing_ok=True)
        sync_directory(ready.parent)

    def quarantine(self, ready, signature, reason):
        # One private directory per attempt. A camera may reuse the same token.
        root = self.root / '.quarantine'
        if root.is_symlink():
            raise ValueError('Unsafe quarantine directory')
        root.mkdir(mode=0o700, exist_ok=True)
        if signature[0] is None or transfer_signature(ready) != signature:
            raise ValueError('Transfer changed during validation')
        dest = Path(tempfile.mkdtemp(prefix=reason + '-', dir=root))
        # Retire the marker first. Even on interruption both files are
        # recoverable by token; never replace another upload or issue an ACK.
        ready.rename(dest / ready.name)
        if signature[1] is not None:
            data = ready.with_suffix('.data')
            data.rename(dest / data.name)
        for directory in (dest, root, ready.parent):
            sync_directory(directory)
        logger.warning('Transfer quarantined: %s in %s', ready.name, dest.name)

    def scan(self, client):
        try:
            response = client.get(self.api_url + '/healthz')
            response.raise_for_status()
            status = response.json()
            healthy = isinstance(status, dict) and status.get('status') == 'ok' and shutil.disk_usage(self.root).free >= self.min_free
        except (OSError, httpx.HTTPError, ValueError, TypeError):
            healthy = False
        publish(self.root / 'status.json',
                {'status': 'ok' if healthy else 'unavailable', 'utc_epoch': int(time.time()),
                 'role': self.role, 'kinds': sorted(ROLE_KINDS[self.role])})
        if not healthy:
            return
        pending = sorted((self.root / 'incoming').glob('*.ready'))
        for schedule in (self.retry_schedule, self.invalid_since):
            for missing in schedule.keys() - set(pending):
                del schedule[missing]
        for ready in pending:
            due, delay = self.retry_schedule.get(ready, (0, 0))
            if due > time.monotonic():
                continue
            signature = None
            try:
                if self.role == 'edge':
                    signature = transfer_signature(ready)
                    if signature[1] is None:
                        raise InvalidTransfer('Missing data')
                self.process(ready, client)
                self.retry_schedule.pop(ready, None)
                self.invalid_since.pop(ready, None)
            except (OSError, ValueError, KeyError, TypeError, httpx.HTTPError) as exc:
                now = time.monotonic()
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                reason = None
                if signature and status == 409:
                    reason = 'conflict'
                elif signature and isinstance(exc, InvalidTransfer):
                    previous, since = self.invalid_since.get(ready, (None, now))
                    if previous != signature:
                        self.invalid_since[ready] = (signature, now)
                        delay = 0
                    elif now - since >= 60:
                        reason = 'invalid'
                else:
                    self.invalid_since.pop(ready, None)
                if reason:
                    try:
                        self.quarantine(ready, signature, reason)
                    except (OSError, ValueError) as error:
                        logger.error('Cannot quarantine %s: %s', ready.name, error)
                    else:
                        self.retry_schedule.pop(ready, None)
                        self.invalid_since.pop(ready, None)
                        continue
                delay = min(300, max(5, delay * 2))
                self.retry_schedule[ready] = (now + delay, delay)
                logger.error('Transfer retained: %s (%s); retry in %ss',
                             ready.name, status or type(exc).__name__, delay)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--transport', choices=['sftp'], default='sftp')
    parser.add_argument('--role', choices=['edge', 'cloud'], default='edge')
    parser.add_argument('--env-file', required=True)
    args = parser.parse_args()
    load_dotenv(args.env_file)
    token = os.environ.get('API_TOKEN')
    if not token or token == 'CHANGE_ME':
        parser.error('Set API_TOKEN to match the local API .env')
    url = os.getenv('INGEST_API_URL', 'http://127.0.0.1:8000')
    if urlsplit(url).scheme != 'http' or urlsplit(url).hostname not in ('127.0.0.1', '::1', 'localhost'):
        parser.error('INGEST_API_URL must point to the local HTTP API')
    inbox = Inbox(os.environ['TRANSFER_ROOT'], url, token,
                  int(os.getenv('MIN_FREE_MB', '64')) * 1024 * 1024, role=args.role)
    logging.basicConfig(level=logging.INFO)
    # One importer per inbox. Do not race another process over ready/receipt files.
    import fcntl
    with (inbox.root / '.import.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with httpx.Client(timeout=60, trust_env=False) as client:
            while True:
                try:
                    inbox.scan(client)
                except OSError:
                    logger.exception('Inbox unavailable; retaining uploads')
                    time.sleep(5)
                time.sleep(2 if args.role == 'cloud' else 0.25)


if __name__ == '__main__':
    main()
