"""FTP for camera manifests and vendor JPEGs or short videos."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import errno
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import sqlite3
import tempfile

import httpx
from dotenv import load_dotenv
from PIL import Image
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.filesystems import AbstractedFS
from pyftpdlib.handlers import DTPHandler, FTPHandler
from pyftpdlib.servers import ThreadedFTPServer

log = logging.getLogger(__name__)
MAX_BYTES = 16 * 1024 * 1024  # /upload limit
MAX_VIDEO_BYTES = 64 * 1024 * 1024
VIDEO_SUFFIXES = {'.avi', '.mov', '.mp4'}


class Upload:
    def __init__(self, name, camera):
        self.name = name
        self.camera = camera
        suffix = Path(name).suffix.lower()
        self.video_dir = tempfile.TemporaryDirectory() if suffix in VIDEO_SUFFIXES else None
        self.video_path = Path(self.video_dir.name) / ('clip' + suffix) if self.video_dir else None
        self.stream = self.video_path.open('w+b') if self.video_path else tempfile.TemporaryFile()
        self.limit = MAX_VIDEO_BYTES if self.video_path else MAX_BYTES
        self.digest = hashlib.sha256()

    def write(self, chunk):
        if self.stream.tell() + len(chunk) > self.limit:
            raise OSError(errno.EFBIG, 'Camera upload too large')
        self.stream.write(chunk)
        self.digest.update(chunk)

    @property
    def closed(self):
        return self.stream.closed

    def close(self):
        self.stream.close()
        if self.video_dir:
            self.video_dir.cleanup()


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
        if mode != 'wb' or Path(filename).suffix.lower() not in VIDEO_SUFFIXES | {'.jpg', '.jpeg'}:
            raise OSError(errno.EINVAL, 'Expected JPEG, AVI, MOV or MP4')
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


def extract_video_frames(upload):
    import cv2

    upload.stream.flush()
    upload.stream.seek(0)
    header = upload.stream.read(12)
    if not ((header[:4] == b'RIFF' and header[8:12] == b'AVI ') or
            header[4:8] in {b'ftyp', b'moov', b'mdat', b'wide', b'free'}):
        raise ValueError('Expected AVI or QuickTime/MP4 container')
    capture = cv2.VideoCapture(str(upload.video_path), cv2.CAP_FFMPEG)
    frames = []
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not capture.isOpened() or not math.isfinite(fps) or fps <= 0:
            raise ValueError('Cannot decode video or determine its frame rate')
        frame_number = 0
        while len(frames) < 3:
            ok, frame = capture.read()
            if not ok:
                raise ValueError(f'Video ended before sample at {len(frames)}s')
            timestamp = capture.get(cv2.CAP_PROP_POS_MSEC)
            if not math.isfinite(timestamp) or timestamp <= 0:
                timestamp = frame_number * 1000 / fps
            frame_number += 1
            if timestamp < len(frames) * 1000:
                continue
            ok, jpeg = cv2.imencode('.jpg', frame)
            if not ok or jpeg.nbytes > MAX_BYTES:
                raise ValueError('Cannot encode frame within edge image size limit')
            frames.append(jpeg.tobytes())
    finally:
        capture.release()
    return frames


def video_cycle(db_path, camera, digest, received):
    # Reserve the ID before posting frame 1 so a partial upload can be retried.
    with closing(sqlite3.connect(db_path, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS video_cycles (
            camera TEXT NOT NULL, digest TEXT NOT NULL, stamp TEXT NOT NULL,
            PRIMARY KEY(camera, digest), UNIQUE(camera, stamp))""")
        row = db.execute("SELECT stamp FROM video_cycles WHERE camera=? AND digest=?",
                         (camera, digest)).fetchone()
        if row:
            return f'ftp_{camera}-{row[0]}'
        while True:
            stamp = received.strftime('%Y%m%d%H%M%S%f')
            if db.execute("INSERT OR IGNORE INTO video_cycles VALUES (?, ?, ?)",
                          (camera, digest, stamp)).rowcount:
                return f'ftp_{camera}-{stamp}'
            received += timedelta(microseconds=1)


def deliver(upload, camera, pattern, url, token, video_db):
    stream = upload.stream
    size = stream.tell()
    digest = upload.digest.hexdigest()
    if upload.video_path:
        received = datetime.now(timezone(timedelta(hours=9)))
        frames = extract_video_frames(upload)
        cycle = video_cycle(video_db, camera, digest, received)
        for index, frame in enumerate(frames, 1):
            with io.BytesIO(frame) as source:
                submit_image(source, len(frame), hashlib.sha256(frame).hexdigest(),
                             cycle, index, url, token)
        log.info('Video %s accepted as %s (3 frames)', upload.name, cycle)
        return
    stream.seek(0)
    if size < 4 or stream.read(2) != b'\xff\xd8':
        raise ValueError('Invalid JPEG header')
    stream.seek(-2, os.SEEK_END)
    if stream.read() != b'\xff\xd9':
        # Some cameras append metadata/padding after the JPEG end marker.
        # Decode the main image; searching for FF D9 could match a thumbnail.
        stream.seek(0)
        try:
            with Image.open(stream, formats=('JPEG',)) as image:
                image.draft('RGB', (1, 1))
                image.load()
        except OSError as exc:
            raise ValueError(f'Incomplete or invalid JPEG ({size} bytes): {exc}') from exc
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
    submit_image(stream, size, digest, cycle, index, url, token)


def submit_image(stream, size, digest, cycle, index, url, token):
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
    video_db = Path(args.env_file).resolve().with_name('camera_ftp_video_cycles.sqlite3')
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
                             lambda upload, camera: deliver(upload, camera, patterns.get(camera), url, token, video_db),
                             shared_user, os.getenv('FTP_SHARED_ROOT'))
        try:
            server.serve_forever()
        finally:
            server.close_all()


if __name__ == '__main__':
    main()
