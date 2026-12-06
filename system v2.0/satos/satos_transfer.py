"""Satos durable processing queue and SFTP delivery. Sources remain on disk."""
import hashlib
import json
import logging
from pathlib import Path
import re
import threading
import time

from file_transfer import config_from_env, send_sftp, send_sftp_json


def enqueue_video(store, identity, uid, path, telemetry):
    key = hashlib.sha256(identity.encode()).hexdigest()
    # Includes mailbox, UIDVALIDITY and attachment index, unlike a bare email UID.
    sequence = str(int(key, 16))
    store.enqueue('satos:' + key, 'satos', {
        'uid': uid, 'path': str(Path(path).resolve()), 'telemetry': telemetry,
        'sequence': sequence, 'observed_at': time.time()})


def process_one(store, handler):
    job = store.claim('satos')
    if not job:
        return False
    stopped = threading.Event()
    def renew():
        while not stopped.wait(30):
            store.renew(job)
    renewal = threading.Thread(target=renew, daemon=True)
    renewal.start()
    try:
        job['payload']['job_key'] = job['key']
        handler(job['payload'])
        store.complete(job)
    except Exception as exc:
        logging.exception('Satos delivery retained for retry')
        store.retry(job, exc)
    finally:
        stopped.set()
        renewal.join()
    return True


def prepare_bundle(store, delivery, frames, forward):
    delivery.update(prepared=True, forward=forward,
                    frames=[(str(path.resolve()), index) for path, index in frames])
    with store.connect() as db:
        db.execute('UPDATE jobs SET payload=? WHERE key=?',
                   (json.dumps(delivery), delivery['job_key']))


def camera_id(video_stem, uid):
    # Default saved filename: date_uid_attachment_original-camera-name.mov.
    stem = re.sub(r'^\d{8}_' + re.escape(uid) + r'_\d+_', '', video_stem)
    match = re.fullmatch(r'(.+?)(?:X|_)\d+(?:_\d+)?', stem)
    camera = match[1] if match else stem
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', camera):
        raise ValueError('Camera filename must identify an ASCII camera ID')
    return camera


def upload_bundle(uid, video_stem, video_path, frames, telemetry, delivery):
    config = config_from_env()
    camera = camera_id(video_stem, uid)
    sequence = delivery['sequence']
    received = time.strftime('%H%M%S', time.localtime(delivery['observed_at']))
    if telemetry:
        send_sftp_json({**telemetry, 'camera_id': camera,
                        'observed_at': delivery['observed_at']}, 'telemetry', config)
    for path, index in frames:
        send_sftp(path, {'kind': 'image', 'filename': f'satos_Rcv{received}_{camera}-{sequence}-{index}.jpg',
                         'cycle_id': f'{camera}-{sequence}', 'image_index': index,
                         'edge_received_at': str(delivery['observed_at']),
                         'edge_decision': 'positive', 'transfer_reason': 'satos'}, config)
    send_sftp(video_path, {'kind': 'video', 'filename': video_path.name,
                          'camera_id': camera, 'sequence': sequence,
                          'event_id': f'{camera}_{sequence}'}, config)
