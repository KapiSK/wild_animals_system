"""FTP for camera manifests (shared login) and vendor JPEGs (one login per device)."""
import argparse
import errno
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile

import httpx
from dotenv import load_dotenv
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.filesystems import AbstractedFS
from pyftpdlib.handlers import DTPHandler, FTPHandler
from pyftpdlib.servers import ThreadedFTPServer

log = logging.getLogger(__name__)
MAX_BYTES = 16 * 1024 * 1024  # /upload limit


class Upload:
    def __init__(self, name, camera):
        self.name = name
        self.camera = camera
        self.stream = tempfile.TemporaryFile()
        self.digest = hashlib.sha256()

    def write(self, chunk):
        if self.stream.tell() + len(chunk) > MAX_BYTES:
            raise OSError(errno.EFBIG, 'Image too large')
        self.stream.write(chunk)
        self.digest.update(chunk)

    @property
    def closed(self):
        return self.stream.closed

    def close(self):
        self.stream.close()


class UploadFS(AbstractedFS):
    def open(self, filename, mode):
        if self.cmd_channel.username == self.cmd_channel.shared_user:
            remote = self.fs2ftp(filename)
            if mode == 'wb' and re.fullmatch(r'/incoming/[0-9a-f]{32}\.(data|json)\.part', remote):
                return super().open(filename, 'xb')
            if mode == 'rb' and (remote == '/status.json' or
                                 re.fullmatch(r'/receipts/[0-9a-f]{32}\.json', remote)):
                return super().open(filename, mode)
            raise OSError(errno.EACCES, 'Unsupported camera inbox path')
        if mode != 'wb' or Path(filename).suffix.lower() not in {'.jpg', '.jpeg'}:
            raise OSError(errno.EINVAL, 'Expected a JPEG upload')
        return Upload(self.fs2ftp(filename), self.cmd_channel.username)

    def rename(self, src, dst):
        source = self.fs2ftp(src)
        match = re.fullmatch(r'(/incoming/[0-9a-f]{32})\.(data|json)\.part', source)
        if not match or self.cmd_channel.username != self.cmd_channel.shared_user:
            raise OSError(errno.EACCES, 'Invalid camera transfer')
        suffix = '.data' if match[2] == 'data' else '.ready'
        if self.fs2ftp(dst) != match[1] + suffix:
            raise OSError(errno.EACCES, 'Invalid camera transfer destination')
        return super().rename(src, dst)


def deliver(upload, camera, pattern, url, token):
    stream = upload.stream
    size = stream.tell()
    stream.seek(0)
    if size < 4 or stream.read(2) != b'\xff\xd8':
        raise ValueError('Invalid JPEG header')
    stream.seek(-2, os.SEEK_END)
    if stream.read() != b'\xff\xd9':
        raise ValueError('Incomplete JPEG')
    digest = upload.digest.hexdigest()
    match = pattern.fullmatch(upload.name) if pattern else None
    if pattern and not match:
        raise ValueError('Filename does not match configured burst pattern')
    if match:
        identity, index = match.group('cycle', 'index')
        if not identity or index not in ('1', '2', '3'):
            raise ValueError('Invalid burst or frame number')
    else:
        identity, index = upload.name + '\0' + digest, '1'
    sequence = int.from_bytes(hashlib.sha256(identity.encode()).digest()[:16], 'big')
    cycle = f'ftp_{camera}-{sequence}'
    stream.seek(0)
    response = httpx.post(url.rstrip('/') + '/upload', headers={
        'X-API-Key': token, 'X-Content-SHA256': digest,
        'X-File-Name': f'{cycle}-{index}.jpg', 'Content-Length': str(size),
        'Content-Type': 'image/jpeg',
    }, content=iter(lambda: stream.read(65536), b''), timeout=60, trust_env=False)
    response.raise_for_status()
    receipt = response.json()
    if (receipt.get('status'), receipt.get('receipt_id'), receipt.get('sha256')) != (
            'ok', f'{cycle}:{index}', digest):
        raise ValueError('Mismatched edge API receipt')


class ReceiptDTP(DTPHandler):
    def handle_close(self):
        if self.receive and not self._closed and isinstance(self.file_obj, Upload):
            try:
                self.cmd_channel.deliver(self.file_obj, self.file_obj.camera)
            except Exception:
                log.exception('Camera upload failed for %s', self.file_obj.name)
                self.transfer_finished = False
                self._resp = ('451 Image was not accepted.', log.warning)
                self.close()
                return
        super().handle_close()


def make_server(address, accounts, homes, passive_ports, submit, shared_user=None, shared_root=None):
    authorizer = DummyAuthorizer()
    if not isinstance(accounts, dict) or not accounts:
        raise ValueError('Configure at least one camera account')
    if shared_user is not None:
        if shared_user not in accounts or not shared_root or not Path(shared_root).is_absolute():
            raise ValueError('Set the shared FTP account and absolute FTP_SHARED_ROOT')
        for directory in ('incoming', 'receipts'):
            if not (Path(shared_root) / directory).is_dir():
                raise ValueError('Prepare FTP_SHARED_ROOT/incoming and receipts first')
    for camera, password in accounts.items():
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,32}', camera) or not isinstance(password, str) or not password:
            raise ValueError('Invalid camera account')
        if camera == shared_user:
            authorizer.add_user(camera, password, str(shared_root), perm='erwf')
            continue
        home = homes / camera
        home.mkdir(parents=True, exist_ok=True)
        authorizer.add_user(camera, password, str(home), perm='elmw')

    class Handler(FTPHandler):
        abstracted_fs = UploadFS
        dtp_handler = ReceiptDTP
        deliver = staticmethod(submit)
        proto_cmds = {k: v for k, v in FTPHandler.proto_cmds.items()
                      if k not in {'STOU', 'APPE', 'REST', 'REIN'}}

    Handler.authorizer = authorizer
    Handler.shared_user = shared_user
    Handler.passive_ports = passive_ports
    return ThreadedFTPServer(address, Handler)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--env-file', required=True)
    args = cli.parse_args()
    load_dotenv(args.env_file)
    token = os.environ['API_TOKEN']
    url = os.getenv('EDGE_API_URL', 'http://127.0.0.1:8000')
    accounts = json.loads(os.environ['FTP_ACCOUNTS'])
    shared_user = os.getenv('FTP_SHARED_USER')
    overrides = json.loads(os.getenv('FTP_BURST_PATTERNS', '{}'))
    if not isinstance(overrides, dict) or set(overrides) - (set(accounts) - {shared_user}):
        raise ValueError('FTP_BURST_PATTERNS keys must be vendor accounts')
    patterns = {}
    for camera in accounts:
        if camera != shared_user:
            value = overrides.get(camera, os.getenv('FTP_BURST_PATTERN'))
            if value:
                pattern = re.compile(value, re.IGNORECASE)
                if not {'cycle', 'index'} <= pattern.groupindex.keys():
                    raise ValueError(f'Burst pattern for {camera} requires cycle and index groups')
                patterns[camera] = pattern
    first = int(os.getenv('FTP_PASSIVE_MIN', '50000'))
    last = int(os.getenv('FTP_PASSIVE_MAX', '50031'))
    if not 1024 <= first <= last <= 65535:
        raise ValueError('Invalid passive port range')
    with tempfile.TemporaryDirectory() as homes:
        server = make_server((os.environ['FTP_HOST'], int(os.getenv('FTP_PORT', '2121'))),
                             accounts, Path(homes),
                             range(first, last + 1),
                             lambda upload, camera: deliver(upload, camera, patterns.get(camera), url, token),
                             shared_user, os.getenv('FTP_SHARED_ROOT'))
        try:
            server.serve_forever()
        finally:
            server.close_all()


if __name__ == '__main__':
    main()
