"""Durable video receipts, sharing the cloud pipeline database (no inference job)."""
import os
from pathlib import Path

from pipeline_common import ReceiptConflict, sync_directory


def accept_video(store, key, digest, temporary, destination):
    with store.connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS video_receipts (
            key TEXT PRIMARY KEY, hash TEXT NOT NULL, path TEXT NOT NULL)''')
        db.execute('BEGIN IMMEDIATE')
        old = db.execute('SELECT * FROM video_receipts WHERE key=?', (key,)).fetchone()
        if old:
            if old['hash'] != digest:
                raise ReceiptConflict('Same video event has different content')
            Path(temporary).unlink(missing_ok=True)
            return old['path'], True
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        os.replace(temporary, destination)
        sync_directory(Path(destination).parent)
        db.execute('INSERT INTO video_receipts VALUES(?,?,?)', (key, digest, str(destination)))
    return str(destination), False
