"""Admin-only removal of camera observations after a scoped preview."""
import hashlib
import json
import logging
import os
import re
import tempfile
from collections import Counter
from contextlib import ExitStack
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import Body, Depends, HTTPException
from pydantic import BaseModel
from .observations import event_time


class Confirmation(BaseModel):
    camera: str
    revision: str


def media_names(meta, field, camera):
    names = set()
    values = meta.get(field) or []
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise HTTPException(409, '画像・動画の一覧を確認できないため中止しました。')
    for value in values:
        name = Path(value).name
        if not name or name in ('.', '..') or '\\' in value or value not in (name, f'{camera}/{name}'):
            raise HTTPException(409, '画像・動画の保存先を確認できないため中止しました。')
        names.add(name)
    return names


class Selection:
    def __init__(self, scope: Literal['test', 'period', 'all'] = 'test',
                 start: date | None = None, end: date | None = None):
        if scope == 'period':
            if not start or not end or start > end:
                raise HTTPException(400, '開始日と終了日を正しい順で指定してください。')
        elif start or end:
            raise HTTPException(400, '日付を指定する場合は期間指定を選択してください。')
        self.scope = scope
        self.start = start
        self.end = end

    def includes(self, test, when):
        if self.scope == 'period':
            return when is not None and self.start <= when.date() <= self.end
        return self.scope == 'all' or test


def plan(camera, roots, video_event, selection):
    dirs = {key: root / camera for key, root in roots.items()}
    if any(folder.is_symlink() for folder in dirs.values()):
        raise HTTPException(409, 'リンク先のデータは削除できません。')
    files = {}
    targets, protected = set(), set()
    videos, protected_videos = set(), set()
    events, origins = set(), set()
    counts = Counter()
    first = last = None
    for path in sorted(dirs['events'].glob('*.json')):
        if path.is_symlink():
            raise HTTPException(409, '観測記録のリンクを確認してください。')
        try:
            meta = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise HTTPException(409, '読めない観測記録があります。記録を確認してください。') from None
        if not isinstance(meta, dict):
            raise HTTPException(409, '観測記録の形式を確認してください。')
        event = path.stem
        images = media_names(meta, 'images', camera)
        clips = media_names(meta, 'video_paths', camera)
        when = event_time(meta.get('cycle_time'))
        test = meta.get('is_test') is True
        if not selection.includes(test, when):
            protected.update(images)
            protected_videos.update(clips)
            if when is None and selection.scope == 'period':
                counts['skipped_undated'] += 1
            continue
        if (not re.fullmatch(r'[A-Za-z0-9_-]+', event)
                or meta.get('camera_id', camera) != camera or meta.get('event_id', event) != event):
            raise HTTPException(409, '観測記録のIDが一致しません。')
        events.add(event)
        if meta.get('origin_cycle_id'):
            origins.add(meta['origin_cycle_id'])
        targets.update(images)
        videos.update(clips)
        counts['statistics'] += bool(meta.get('include_in_statistics', not test))
        counts['regular'] += not test
        if when is None:
            counts['undated'] += 1
        else:
            first = min(first, when) if first else when
            last = max(last, when) if last else when
        files[path] = 'events'
        files[dirs['reviews'] / path.name] = 'reviews'
        results = dirs['results'] / event
        if results.is_symlink():
            raise HTTPException(409, '推論結果の保存先を確認してください。')
        for result in results.glob('*.json'):
            files[result] = 'results'
    if not events:
        raise HTTPException(404, '対象の記録はありません。期間指定では日時不明の記録は除外されます。')
    for name in targets - protected:
        for kind in ('raw', 'processed'):
            files[dirs[kind] / name] = kind
    if dirs['videos'].is_dir():
        for path in dirs['videos'].iterdir():
            if path.suffix.lower() in ('.mp4', '.mov') and video_event(path.name) in events:
                videos.add(path.name)
    for name in videos - protected_videos:
        files[dirs['videos'] / name] = 'videos'
    digest = hashlib.sha256(str((camera, selection.scope, selection.start, selection.end)).encode())
    present = []
    for path, kind in sorted(files.items()):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise HTTPException(409, '通常ファイル以外が含まれるため中止しました。')
        if path.is_file():
            stat = path.stat()
            digest.update(str((path, stat.st_ino, stat.st_size, stat.st_mtime_ns)).encode())
            counts[kind] += 1
            present.append(path)
    summary = dict(counts=counts, revision=digest.hexdigest(), scope=selection.scope,
                   first=first, last=last)
    return summary, present, events, origins


def clean_pipeline(db, camera, events, origins, paths, test_only):
    # Keep receipt keys and hashes so retries cannot recreate deleted images.
    removed = {str(p) for p in paths}
    keys = set()
    for row in db.execute('SELECT key, cycle, path, terminal, payload FROM images'):
        if row['path'] in removed or (row['cycle'] in origins and Path(row['path']).parent.name == camera):
            if test_only and json.loads(row['payload']).get('is_test') is False:
                raise HTTPException(409, '通常画像が混在するイベントがあるため中止しました。')
            if not row['terminal']:
                raise HTTPException(409, '画像処理の完了後に再試行してください。')
            keys.add(row['key'])
            origins.add(row['cycle'])
    jobs = []
    for job in db.execute('SELECT key, kind, state, payload FROM jobs'):
        data = json.loads(job['payload'])
        if ((job['kind'] == 'species' and data.get('camera_id') == camera and data.get('event_id') in events)
                or (job['kind'] == 'infer' and data.get('key') in keys)
                or (job['kind'] == 'aggregate' and data.get('cycle') in origins)
                or (job['kind'] == 'notify' and data.get('origin_cycle') in origins)):
            if job['state'] != 'done':
                raise HTTPException(409, '対象の処理・通知が完了してから再試行してください。')
            jobs.append((job['key'],))
    db.executemany('DELETE FROM jobs WHERE key=?', jobs)
    db.executemany("UPDATE images SET result=NULL, payload='{}' WHERE key=?", [(key,) for key in keys])


def install_camera_purge(app, verify_admin, observations, pipeline, backfill,
                         raw, processed, videos, invalidate, starting, video_event):
    metadata = observations.metadata_dir
    roots = dict(events=metadata, reviews=observations.annotation_dir,
                 results=metadata.parent / 'speciesnet_results',
                 raw=Path(raw), processed=Path(processed), videos=Path(videos))
    route = '/api/admin/test-events/{camera}'

    @app.get(route)
    def preview(camera: str, admin=Depends(verify_admin), selection: Selection = Depends()):
        return plan(observations.valid_id(camera), roots, video_event, selection)[0]

    @app.delete(route)
    def purge(camera: str, value: Confirmation, admin=Depends(verify_admin), selection: Selection = Depends()):
        observations.valid_id(camera)
        if value.camera != camera:
            raise HTTPException(400, 'カメラIDが一致しません。')
        if starting():
            raise HTTPException(409, '起動時の処理が完了してから再試行してください。')
        with observations.lock, backfill.lock, ExitStack() as staging:
            moved = []
            folders = {}
            try:
                with pipeline.connect() as db:
                    db.execute('BEGIN IMMEDIATE')
                    summary, paths, events, origins = plan(camera, roots, video_event, selection)
                    if value.revision != summary['revision']:
                        raise HTTPException(409, '対象が変更されました。件数を確認し直してください。')
                    clean_pipeline(db, camera, events, origins, paths, selection.scope == 'test')
                    for path in paths:
                        if path.parent not in folders:
                            folders[path.parent] = Path(staging.enter_context(
                                tempfile.TemporaryDirectory(dir=path.parent, prefix='.purge-')))
                        dest = folders[path.parent] / path.name
                        os.replace(path, dest)
                        moved.append((path, dest))
            except Exception:
                for original, staged in reversed(moved):
                    os.replace(staged, original)
                raise
            invalidate(camera)
            logging.info('Events removed camera=%s scope=%s start=%s end=%s count=%s by=%s',
                         camera, selection.scope, selection.start, selection.end, len(events), admin.get('username'))
            return summary


def read_config(path):
    if path.is_symlink():
        raise HTTPException(409, '設定ファイルのリンクを確認してください。')
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise HTTPException(409, '設定ファイルの形式を確認してください。')
    return data


def empty_directories(folder):
    if folder.is_symlink():
        raise HTTPException(409, 'リンクのあるカメラは削除できません。')
    if not folder.exists():
        return
    if not folder.is_dir():
        raise HTTPException(409, '保存先がディレクトリではありません。')
    for child in folder.iterdir():
        if child.is_symlink() or not child.is_dir():
            raise HTTPException(409, '観測記録やファイルが残っています。先に「観測記録を削除」で対象を確認してください。')
        yield from empty_directories(child)
    yield folder


def remove_settings(camera, alerts_path, access_path, location, folders):
    alerts = read_config(alerts_path)
    access = read_config(access_path)
    users = access.get('users', access)
    if not isinstance(users, dict):
        raise HTTPException(409, '閲覧権限の形式を確認してください。')
    edits = {}
    if camera in alerts:
        del alerts[camera]
        edits[alerts_path] = alerts
    for user in users.values():
        allowed = user.get('allowed_cameras') if isinstance(user, dict) else None
        if isinstance(allowed, list):
            remaining = [item for item in allowed if str(item).strip() != camera]
            if remaining != allowed:
                user['allowed_cameras'] = remaining
                edits[access_path] = access
    if location.is_symlink() or location.parent.is_symlink():
        raise HTTPException(409, '位置情報のリンクを確認してください。')
    if location.exists():
        if not location.is_file():
            raise HTTPException(409, '位置情報の保存先を確認してください。')
        edits[location] = None

    # Preserve exact originals until all replacements and empty-directory removals succeed.
    with ExitStack() as staging:
        originals = {}
        replacements = {}
        for path, data in edits.items():
            tmp = Path(staging.enter_context(tempfile.TemporaryDirectory(dir=path.parent)))
            originals[path] = tmp / 'original'
            os.link(path, originals[path])
            if data is not None:
                replacement = tmp / 'new'
                replacement.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
                replacement.chmod(path.stat().st_mode & 0o777)
                replacements[path] = replacement
        changed = []
        removed = []
        try:
            for folder in folders:
                mode = folder.stat().st_mode & 0o777
                folder.rmdir()
                removed.append((folder, mode))
            for path in edits:
                if path in replacements:
                    os.replace(replacements[path], path)
                else:
                    path.unlink()
                changed.append(path)
        except Exception:
            for path in reversed(changed):
                os.replace(originals[path], path)
            for folder, mode in reversed(removed):
                folder.mkdir(mode=mode, exist_ok=True)
            raise


def install_camera_removal(app, verify_admin, observations, pipeline, locations,
                           media, mapping_file, alerts_file, access_file, invalidate, starting):
    metadata = observations.metadata_dir
    roots = {Path(root).resolve() for root in media}
    roots.update([metadata, observations.annotation_dir, metadata.parent / 'speciesnet_results'])

    @app.delete('/api/config/camera_folder/{camera}')
    async def remove_camera(camera: str, confirmation: str = Body(embed=True), admin=Depends(verify_admin)):
        observations.valid_id(camera)
        if camera == 'unknown' or confirmation != camera:
            raise HTTPException(400, 'カメラIDを確認してください。')
        if starting():
            raise HTTPException(409, '起動時の処理が完了してから再試行してください。')
        # Mapping, alert and access writes also run synchronously on this event loop.
        try:
            with observations.lock, locations.lock, pipeline.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                mapping = read_config(Path(mapping_file))
                if camera in mapping or camera in mapping.values():
                    raise HTTPException(409, '登録済みのカメラです。一覧を更新してください。')
                folders = [folder for root in roots for folder in empty_directories(root / camera)]
                remove_settings(camera, Path(alerts_file), Path(access_file), locations.path(camera), folders)
                invalidate(camera)
        except (OSError, ValueError):
            logging.exception('Camera removal failed: %s', camera)
            raise HTTPException(409, '削除を完了できませんでした。保存先と設定ファイルを確認してください。') from None
        logging.info('Unregistered camera removed camera=%s by=%s', camera, admin.get('username'))
        return {'status': 'ok', 'camera': camera}
