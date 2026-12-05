"""Read-only inventory for deployment checks. Never runs inference or writes data."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading

from fastapi import Depends, HTTPException
from .camera_map import Locations
from .observations import classification_state
from .species_jobs import read_results
from .taxonomy_groups import enrich_result


def inspect_storage(paths, mapping_file):
    issues = []
    issue_count = 0
    cameras = set()
    classifications = Counter()
    event_count = 0

    def issue(message):
        nonlocal issue_count
        issue_count += 1
        if len(issues) < 50:
            issues.append(message)

    try:
        mapping = json.loads(Path(mapping_file).read_text(encoding='utf-8')) if Path(mapping_file).exists() else {}
        if not isinstance(mapping, dict) or not all(isinstance(v, str) for v in mapping.values()):
            raise ValueError('Invalid mapping')
    except (OSError, ValueError):
        mapping = {}
        issue('カメラ登録設定を読み込めません。登録情報を確認してください。')
    reverse = defaultdict(list)
    for source, target in mapping.items():
        reverse[target].append(source)
        cameras.add(target)
    duplicates = [{'id': target, 'sources': sources} for target, sources in reverse.items() if len(sources) > 1]
    stores = []
    for label, root in paths.items():
        root = Path(root)
        count = size = ignored = 0
        exists = root.is_dir()
        if not exists:
            issue(f'{label}の保存先が存在しないか、参照できません。')
        def walk_error(error):
            issue(f'{label}内のフォルダーを参照できません。')
        entries = os.walk(root, followlinks=False, onerror=walk_error) if exists else ()
        for directory, dirs, files in entries:
            kept = [d for d in dirs if not d.startswith('.') and not (Path(directory) / d).is_symlink()]
            ignored += len(dirs) - len(kept)
            dirs[:] = kept
            relative = Path(directory).relative_to(root)
            if relative.parts:
                cameras.add(relative.parts[0])
            for name in files:
                path = Path(directory) / name
                if path.is_symlink() or name.startswith('.'):
                    ignored += 1
                    continue
                try:
                    size += path.stat().st_size
                    count += 1
                    if label == '観測記録' and len(relative.parts) == 1 and path.suffix == '.json':
                        meta = json.loads(path.read_text(encoding='utf-8'))
                        if not isinstance(meta, dict):
                            raise ValueError('Invalid metadata')
                        predictions = dict(meta.get('speciesnet') or {})
                        predictions.update(read_results(root, relative.parts[0], path.stem))
                        state = classification_state({k: enrich_result(v) for k, v in predictions.items()})
                        classifications[state] += 1
                        event_count += 1
                except (OSError, ValueError, TypeError, AttributeError, HTTPException):
                    issue(f'{label}: {path.relative_to(root)} を読み込めません。')
        stores.append({'label': label, 'path': str(root.resolve()), 'exists': exists,
                       'files': count, 'bytes': size, 'ignored': ignored})
    locations = Locations(Path(paths['観測記録']).parent / 'camera_locations')
    unlocated = []
    for camera in sorted(cameras - {'unknown'}):
        try:
            if locations.read(camera).latitude is None:
                unlocated.append(camera)
        except (OSError, ValueError, HTTPException):
            unlocated.append(camera)
            issue(f'{camera}: 位置設定を読み込めないか、位置登録に使えないIDです。')
    return {'checked_at': datetime.now(timezone.utc).isoformat(), 'stores': stores,
            'camera_count': len(cameras - {'unknown'}), 'events': event_count,
            'unregistered': sorted(cameras - set(mapping) - set(mapping.values()) - {'unknown'}),
            'unlocated': unlocated, 'duplicate_ids': duplicates,
            'classification_counts': dict(classifications), 'issues': issues, 'issue_count': issue_count}


def install_integration_routes(app, paths, mapping_file, verify_admin):
    lock = threading.Lock()

    @app.get('/api/admin/integration-check')
    def check(admin=Depends(verify_admin)):
        if not lock.acquire(blocking=False):
            raise HTTPException(409, 'チェックを実行中です。完了後に再度お試しください。')
        try:
            return inspect_storage(paths, mapping_file)
        finally:
            lock.release()
