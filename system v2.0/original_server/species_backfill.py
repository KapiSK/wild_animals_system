"""Bounded, resumable enqueueing of historical crops; no detection or email."""
from collections import Counter
from datetime import date
import hashlib
import json
import logging
import math
import os
import re
from pathlib import Path
import threading
import uuid
import time

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from .observations import event_time
from .species_jobs import enabled, read_results, safe_id


class Selection(BaseModel):
    camera: str = ''
    start: date | None = None
    end: date | None = None
    limit: int = Field(default=100, ge=1, le=500)
    include_test: bool = False
    all_pending: bool = False
    recover_legacy: bool = False

    @model_validator(mode='after')
    def validate_range(self):
        if self.camera:
            safe_id(self.camera)
        if self.start and self.end and self.start > self.end:
            raise ValueError('開始日は終了日以前にしてください')
        return self


def job_key(camera, event, filename):
    return 'species:' + hashlib.sha256('\0'.join((camera, event, filename)).encode()).hexdigest()


def error_summary(error):
    """Public diagnostic categories; never expose paths or credentials in exceptions."""
    text = str(error or '').lower()
    if not text:
        return ''
    if 'weights only' in text or 'unsupported global' in text:
        return 'MDモデル読み込みの互換性エラー。修正版コードを反映し、サーバーを再起動してください。'
    if 'legacy md weights not found' in text:
        return '旧画像用MDの重みが見つかりません。モデルの配置・設定を確認してください。'
    if 'out of memory' in text:
        return 'メモリー不足です。他の処理の負荷と空きメモリーを確認してください。'
    if 'permission' in text:
        return 'ファイルのアクセス権限を確認してください。'
    if 'no space' in text or 'disk full' in text:
        return '保存先の空き容量が不足しています。'
    if 'speciesnet:' in text:
        return 'SpeciesNetの分類に失敗しました。モデル・画像・ワーカーログを確認してください。'
    return '処理に失敗しました。詳細はspecies-workerのサーバーログを確認してください。'


class Backfill:
    def __init__(self, metadata, images, store):
        self.metadata, self.images, self.store = Path(metadata), Path(images).resolve(), store
        self.path = self.metadata.parent / 'species_backfill.json'
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.state = {'phase': 'idle', 'items': [], 'cursor': 0, 'skipped': {}}
        if self.path.exists():
            try:
                self.state = json.loads(self.path.read_text(encoding='utf-8'))
                if self.state['phase'] in ('running', 'waiting'):
                    self.state['phase'] = 'paused'
            except (OSError, ValueError, KeyError, TypeError):
                self.state = {'phase': 'error', 'items': [], 'cursor': 0, 'skipped': {},
                              'message': '保存した進捗を読み込めません。対象確認からやり直してください。'}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(self.state, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)

    def payload(self, camera, event, filename, meta, results, recover_legacy=False):
        safe_id(camera); safe_id(event)
        if filename != Path(filename).name or '/' in filename or '\\' in filename:
            raise ValueError('unsafe filename')
        path = (self.images / camera / filename).resolve()
        if not path.is_relative_to(self.images / camera) or not path.is_file():
            return None, '元画像なし'
        result = results.get(filename, {})
        if result.get('status') in ('ok', 'no_animals'):
            return None, '分類済み'
        detections = (meta.get('detections') or {}).get(filename, [])
        animals = [d for d in detections if d.get('label', '').lower() == 'animal' or
                   (not d.get('label') and str(d.get('category')) == '0')]
        if not animals:
            summary = (meta.get('image_summaries') or {}).get(filename, '')
            if recover_legacy and re.search(r'(?:^|,)\s*animal\s*:\s*[1-9]\d*\s*(?:,|$)', summary, re.I):
                return {'camera_id': camera, 'event_id': event, 'filename': filename,
                        'path': str(path), 'detections': [], 'recover_legacy': True,
                        'legacy_summary': summary, 'md_threshold': .1 if meta.get('source') == 'pi' else .25}, None
            return None, '動物の検出枠なし'
        for d in animals:
            box = d.get('bbox', [])
            if len(box) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in box) or box[2] <= 0 or box[3] <= 0:
                return None, '検出枠が不正'
        return {'camera_id': camera, 'event_id': event, 'filename': filename,
                'path': str(path), 'detections': animals}, None

    def preview(self, selection):
        with self.lock:
            if self.state['phase'] in ('running', 'waiting', 'paused'):
                raise HTTPException(409, '現在の追加処理を終了してから対象を変更してください。')
            items, skipped = [], Counter()
            scanned = 0
            capped = False
            for path in self.metadata.glob((selection.camera or '*') + '/*.json'):
                if path.is_symlink() or path.parent.is_symlink():
                    skipped['リンクは対象外'] += 1
                    continue
                scanned += 1
                try:
                    meta = json.loads(path.read_text(encoding='utf-8'))
                    if meta.get('is_test') and not selection.include_test:
                        skipped['テストデータ'] += 1
                        continue
                    when = event_time(meta.get('cycle_time'))
                    if (selection.start or selection.end) and not when:
                        skipped['日時不明'] += 1
                        continue
                    if when and ((selection.start and when.date() < selection.start) or
                                 (selection.end and when.date() > selection.end)):
                        continue
                    camera, event = path.parent.name, path.stem
                    results = dict(meta.get('speciesnet') or {})
                    results.update(read_results(self.metadata, camera, event))
                    filenames = set(meta.get('detections') or {})
                    filenames.update(meta.get('image_summaries') or {})
                    filenames.update(str(name).split('/')[-1] for name in meta.get('images', []))
                    if not filenames:
                        skipped['画像情報なし'] += 1
                    for filename in sorted(filenames):
                        payload, reason = self.payload(camera, event, filename, meta, results, selection.recover_legacy)
                        if reason:
                            skipped[reason] += 1
                            continue
                        key = job_key(camera, event, filename)
                        if self.store.job(key):
                            skipped['既存ジョブあり'] += 1
                            continue
                        items.append({'key': key, 'payload': payload})
                        if len(items) >= selection.limit:
                            capped = True
                            break
                except (OSError, ValueError, TypeError, AttributeError, HTTPException):
                    skipped['読み込み不可'] += 1
                if capped:
                    break
            self.state = {'phase': 'preview', 'id': uuid.uuid4().hex, 'items': items,
                          'cursor': 0, 'selection': selection.model_dump(mode='json'),
                          'skipped': dict(skipped), 'scanned_events': scanned, 'capped': capped,
                          'added': 0, 'changed': 0}
            self.save()
            return self.status()

    def status(self):
        with self.lock:
            result = {k: v for k, v in self.state.items() if k != 'items'}
            result['total'] = len(self.state['items'])
            counts = Counter()
            keys = [item['key'] for item in self.state['items'][:self.state['cursor']]]
            if keys:
                with self.store.connect() as db:
                    jobs = db.execute('SELECT state,error FROM jobs WHERE key IN (' + ','.join('?' for _ in keys) + ')', keys)
                    for job in jobs:
                        counts['completed' if job['state'] == 'done' else 'processing' if job['state'] == 'working' else 'retry' if job['error'] else 'queued'] += 1
            result['jobs'] = dict(counts)
            result['enabled'] = enabled()
            result['queue_pending'] = sum(r['count'] for r in self.store.stats()
                                          if r['kind'] == 'species' and r['state'] != 'done')
            result['queue_counts'] = {}
            result['queue_details'] = []
            now = time.time()
            with self.store.connect() as db:
                for row in db.execute("SELECT state, CASE WHEN error IS NULL OR error='' THEN 0 ELSE 1 END AS failed, COUNT(*) AS n FROM jobs WHERE kind='species' GROUP BY state,failed"):
                    state = 'completed' if row['state'] == 'done' else 'processing' if row['state'] == 'working' else 'retry' if row['failed'] else 'queued'
                    result['queue_counts'][state] = result['queue_counts'].get(state, 0) + row['n']
                rows = db.execute("SELECT key,payload,state,attempts,available,error FROM jobs WHERE kind='species' AND state!='done' ORDER BY CASE WHEN error IS NOT NULL THEN 0 ELSE 1 END, available LIMIT 50")
                current = {i['key'] for i in self.state['items']}
                for row in rows:
                    try:
                        payload = json.loads(row['payload'])
                    except (ValueError, TypeError):
                        payload = {}
                    state = 'processing' if row['state'] == 'working' else 'retry' if row['error'] else 'queued'
                    result['queue_details'].append({
                        'camera': payload.get('camera_id', ''), 'event': payload.get('event_id', ''),
                        'filename': payload.get('filename', ''), 'state': state,
                        'attempts': row['attempts'], 'current_batch': row['key'] in current,
                        'workflow': 'MD復元 → SpeciesNet' if payload.get('recover_legacy') else 'SpeciesNet',
                        'retry_seconds': max(0, int(row['available'] - now)) if state == 'retry' else None,
                        'error': error_summary(row['error'])})
            result['updated_at'] = now
            return result

    def control(self, action, identity):
        with self.lock:
            if identity != self.state.get('id'):
                raise HTTPException(409, '表示を更新してください。対象が変わっています。')
            phase = self.state['phase']
            if action == 'start':
                if not enabled():
                    raise HTTPException(409, 'SpeciesNetを有効にしてサーバーを再起動してください。')
                if phase not in ('preview', 'paused'):
                    raise HTTPException(409, '開始できる状態ではありません。')
                self.state['phase'] = 'running'
                self.save()
                if self.thread is None or not self.thread.is_alive():
                    self.thread = threading.Thread(target=self.run, daemon=True)
                    self.thread.start()
            elif action == 'pause' and phase in ('running', 'waiting'):
                self.state['phase'] = 'paused'
                self.save()
            elif action == 'finish' and phase in ('preview', 'paused', 'error'):
                self.state['phase'] = 'finished'
                self.save()
            else:
                raise HTTPException(409, '現在の状態では操作できません。')
            return self.status()

    def step(self):
        with self.lock:
            if self.state['phase'] not in ('running', 'waiting'):
                return
            if self.state['cursor'] >= len(self.state['items']):
                if self.state.get('selection', {}).get('all_pending'):
                    selection = Selection(**self.state['selection'])
                    identity = self.state['id']
                    added = self.state.get('previous_added', 0) + self.state.get('added', 0)
                    batches = self.state.get('completed_batches', 0) + 1
                    self.state['phase'] = 'finished'
                    self.preview(selection)
                    self.state.update(id=identity, previous_added=added, completed_batches=batches)
                    self.state['phase'] = 'running' if self.state['items'] else 'finished'
                    self.save()
                    return
                self.state['phase'] = 'finished'
                self.save()
                return
            if not enabled():
                self.state['phase'] = 'paused'
                self.save()
                return
            pending = sum(r['count'] for r in self.store.stats() if r['kind'] == 'species' and r['state'] != 'done')
            if pending >= 10:
                self.state['phase'] = 'waiting'
                return
            self.state['phase'] = 'running'
            item = self.state['items'][self.state['cursor']]
            payload = item['payload']
            try:
                camera, event, filename = payload['camera_id'], payload['event_id'], payload['filename']
                meta = json.loads((self.metadata / camera / (event + '.json')).read_text(encoding='utf-8'))
                if meta.get('is_test') and not self.state['selection']['include_test']:
                    self.state['changed'] += 1
                    self.state['cursor'] += 1
                    self.save()
                    return
                results = dict(meta.get('speciesnet') or {})
                results.update(read_results(self.metadata, camera, event))
                fresh, reason = self.payload(camera, event, filename, meta, results,
                                             self.state['selection'].get('recover_legacy', False))
                if fresh and not self.store.job(item['key']):
                    self.store.enqueue(item['key'], 'species', fresh)
                    self.state['added'] += 1
                else:
                    self.state['changed'] += 1
            except (OSError, ValueError, TypeError, AttributeError, HTTPException):
                self.state['changed'] += 1
            self.state['cursor'] += 1
            self.save()

    def run(self):
        while not self.stop.wait(.5):
            try:
                self.step()
            except Exception:
                logging.getLogger(__name__).exception('Historical classification enqueueing failed')
                with self.lock:
                    self.state['phase'] = 'error'
                    self.state['message'] = '追加処理でエラーが発生しました。保存先とサーバーログを確認してください。'
                return

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)


def install_backfill_routes(app, metadata, images, store, verify_admin):
    service = Backfill(metadata, images, store)

    @app.get('/api/admin/species-backfill')
    def status(admin=Depends(verify_admin)):
        return service.status()

    @app.post('/api/admin/species-backfill/preview')
    def preview(selection: Selection, admin=Depends(verify_admin)):
        return service.preview(selection)

    @app.post('/api/admin/species-backfill/{action}')
    def control(action: str, identity: str, admin=Depends(verify_admin)):
        return service.control(action, identity)

    app.router.add_event_handler('shutdown', service.close)
    return service
