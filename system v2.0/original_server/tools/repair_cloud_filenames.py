"""Offline migration for oversized cloud storage sequence numbers (preview by default)."""
import argparse
import collections
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile

from dotenv import dotenv_values


LIMIT = 2**63


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def local_paths(root):
    env = {**dotenv_values(root / '.env'), **os.environ}
    def path(key, default):
        return (root / Path(env.get(key) or default).expanduser()).resolve()
    return (path('PIPELINE_DB', 'pipeline.sqlite3'), path('SERVER_SEQUENCE_FILE', 'server_sequence.json'),
            path('EVENT_METADATA_DIR', 'event_metadata'),
            [path('UPLOAD_DIR', 'received_images'), path('PROCESSED_DIR', 'processed_images'),
             path('VIDEO_DIR', 'received_videos')])


def build(root, camera, db, counter, meta, media):
    # Build one mapping per camera before changing any persistent state.
    seqs = list(db.execute('SELECT event,value FROM sequences WHERE camera=?', (camera,)))
    counters = load(counter) if counter.exists() else {}
    floor = int(counters.get(camera, {}).get('current_server_seq', 0))
    if floor >= LIMIT:
        raise ValueError('Run the corrected cloud server once to recover its counter first')
    floor = max([floor] + [int(v) for _, v in seqs if int(v) < LIMIT])
    media_re = re.compile(re.escape(camera) + r'_(\d{14})_(\d+)(_[123][nd]?\.jpg|\.(?:mov|mp4))', re.I)
    event_re = re.compile(re.escape(camera) + r'_(\d+)')
    side = meta.parent
    species = side / 'speciesnet_results' / camera
    annotations = side / 'observation_annotations' / camera
    for folder in (meta / camera, annotations, species):
        if folder.is_dir():
            for p in folder.iterdir():
                m = event_re.fullmatch(p.stem)
                if m and int(m[1]) < LIMIT:
                    floor = max(floor, int(m[1]))
    groups = collections.defaultdict(list)
    for folder in media:
        for path in (folder / camera).glob('*'):
            match = media_re.fullmatch(path.name)
            if match:
                seq = int(match[2])
                if seq >= LIMIT:
                    groups[seq].append((path, match[1], match[3]))
                else:
                    floor = max(floor, seq)
    # A result may survive retention of the last media file. Include such mapped events.
    for _, value in seqs:
        if int(value) >= LIMIT:
            groups[int(value)]
    order = sorted(groups, key=lambda n: (min((t for _, t, _ in groups[n]), default='99999999999999'), n))
    if floor + len(order) >= LIMIT:
        raise ValueError('No room for ordinary server sequence numbers')

    files, statements, names, mapping = {}, [], {}, {}
    def change(src, dst, content=None):
        if src in files or src.is_symlink() or dst.is_symlink() or (src != dst and dst.exists()):
            raise ValueError(f'Conflicting or linked file: {src} -> {dst}')
        files[src] = (dst, content)

    for i, number in enumerate(order, floor + 1):
        old, new = f'{camera}_{number}', f'{camera}_{i:04d}'
        matches = [e for e, v in seqs if int(v) == number]
        if len(matches) != 1:
            raise ValueError(f'{old}: expected one SQLite assignment, found {len(matches)}')
        mapping[old] = new
        names[old] = new
        statements.append(('UPDATE sequences SET value=? WHERE camera=? AND event=?', (i, camera, matches[0])))
        for src, stamp, tail in groups[number]:
            dest = src.with_name(f'{camera}_{stamp}_{i:04d}{tail}')
            names[src.name] = dest.name
            change(src, dest)

    if not mapping:
        return mapping, files, statements

    # Include filenames recorded only in metadata (e.g. a cleaned up processed image).
    def rewrite_str(s):
        s = re.sub(r'(?<![A-Za-z0-9_-])' + re.escape(camera) + r'_(\d{14})_(\d+)(?=_[123][nd]?\.jpg|\.(?:mov|mp4))',
                   lambda m: camera+'_'+m[1]+'_'+mapping.get(camera+'_'+m[2], camera+'_'+m[2]).rsplit('_', 1)[1],
                   s, flags=re.I)
        return names.get(s, s)

    def rewrite(obj):
        if isinstance(obj, list):
            return [rewrite(v) for v in obj]
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                key = rewrite_str(k)
                if key in out:
                    raise ValueError(f'Duplicate metadata key: {key}')
                out[key] = v if k in ('origin_cycle', 'origin_cycle_id', 'cycle', 'receipt_id', 'message_id',
                                         'last_edge_event_id') else rewrite(v)
            return out
        return rewrite_str(obj) if isinstance(obj, str) else obj

    def document(src, dst, data):
        change(src, dst, (json.dumps(data, ensure_ascii=False, indent=2)+'\n').encode())

    for old, new in mapping.items():
        for folder in (meta / camera, annotations):
            src = folder / (old+'.json')
            if src.exists():
                obj = load(src)
                if (folder == meta / camera and obj.get('source') == 'satos'
                        and obj.get('has_video') and not obj.get('images')
                        and any(old == f'{camera}_{event}' for event, _ in seqs)):
                    raise ValueError(f'{src}: origin video ID overlaps a storage ID; review before migration')
                document(src, folder / (new+'.json'), rewrite(obj))
        for src in (species / old).glob('*.json'):
            data = rewrite(load(src))
            document(src, species / new / (sha(data['filename'])+'.json'), data)

    entry = counters.setdefault(camera, {})
    entry['current_server_seq'] = floor + len(order)
    document(counter, counter, counters)

    for key, path, payload, result in db.execute('SELECT key,path,payload,result FROM images'):
        p = json.loads(payload)
        r = json.loads(result) if result else None
        np, nr, dest = rewrite(p), rewrite(r), rewrite_str(path)
        if (np, nr, dest) != (p, r, path):
            statements.append(('UPDATE images SET path=?,payload=?,result=? WHERE key=?',
                               (dest, json.dumps(np), json.dumps(nr) if nr is not None else None, key)))

    def species_key(p):
        return 'species:'+sha('\0'.join((p['camera_id'], p['event_id'], p['filename'])))

    for key, kind, payload in db.execute('SELECT key,kind,payload FROM jobs'):
        p = json.loads(payload)
        updated = rewrite(p)
        if updated != p:
            newkey = species_key(updated) if kind == 'species' else key
            statements.append(('UPDATE jobs SET key=?,payload=? WHERE key=?', (newkey, json.dumps(updated), key)))

    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='video_receipts'").fetchone():
        for key, path in db.execute('SELECT key,path FROM video_receipts'):
            if rewrite_str(path) != path:
                statements.append(('UPDATE video_receipts SET path=? WHERE key=?', (rewrite_str(path), key)))

    backfill = side / 'species_backfill.json'
    if backfill.exists():
        orig = load(backfill)
        data = rewrite(orig)
        if data != orig:
            for item in data.get('items', []):
                item['key'] = species_key(item['payload'])
            document(backfill, backfill, data)
    metrics = root / 'cloud_metrics_v2.csv'
    if metrics.is_file():
        lines = metrics.read_bytes().splitlines(keepends=True)
        updated = []
        for line in lines:
            fields = line.split(b',', 2)
            if len(fields) == 3:
                event = fields[1].decode('utf-8')
                if event in mapping:
                    fields[1] = mapping[event].encode()
            updated.append(b','.join(fields))
        if updated != lines:
            change(metrics, metrics, b''.join(updated))
    if len({dst for dst, _ in files.values()}) != len(files):
        raise ValueError('Duplicate destination in migration plan')
    return mapping, files, statements


def restore(backup):
    manifest = load(backup / 'files.json')
    for item in manifest['files']:
        src, dst = Path(item['src']), Path(item['dst'])
        saved = backup / item['saved']
        if dst != src and dst.exists():
            dst.unlink()
        if saved.exists():
            if src.exists() and os.path.samefile(src, saved):
                continue
            src.unlink(missing_ok=True)
            os.link(saved, src)
        else:
            src.unlink(missing_ok=True)
    for directory in reversed(manifest.get('created_dirs', [])):
        path = Path(directory)
        if path.exists():
            path.rmdir()
    with closing(sqlite3.connect(backup / 'pipeline.sqlite3')) as saved, closing(sqlite3.connect(manifest['db'])) as db:
        saved.backup(db)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--camera', required=True)
    parser.add_argument('--apply', metavar='PLAN_ID')
    parser.add_argument('--recover', type=Path, help='Undo interrupted offline run BEFORE restarting services')
    args = parser.parse_args()
    root = args.state.resolve(strict=True)
    if not re.fullmatch(r'[A-Za-z0-9_-]+', args.camera):
        parser.error('Invalid camera ID')
    dbpath, counter, meta, media = local_paths(root)
    if args.recover:
        backup = args.recover.resolve(strict=True)
        if backup.parent != root or not backup.name.startswith('.filename-backup-') or not (backup/'pending').exists():
            parser.error('Expected an interrupted backup under the state directory')
        restore(backup)
        (backup/'pending').unlink()
        print('Original state restored.')
        return
    if list(root.glob('.filename-backup-*/pending')):
        parser.error('Interrupted migration: keep services stopped and use --recover BACKUP_DIR')
    mode = 'rw' if args.apply else 'ro'
    with closing(sqlite3.connect(dbpath.as_uri()+'?mode='+mode, uri=True)) as db:
        db.execute('BEGIN IMMEDIATE' if args.apply else 'BEGIN')
        mapping, files, sql = build(root, args.camera, db, counter, meta, media)
        for old, new in mapping.items():
            print(old, '->', new)
        plan = sha(json.dumps(mapping, sort_keys=True))[:16]
        print(f'{len(mapping)} cycles, {len(files)} files, {len(sql)} database updates; plan {plan}')
        if not args.apply or not mapping:
            return
        if args.apply != plan:
            parser.error('Mapping changed: preview again')
        backup = Path(tempfile.mkdtemp(dir=root, prefix='.filename-backup-'))
        print('Backup:', backup, flush=True)
        with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro', uri=True)) as reader, closing(sqlite3.connect(backup/'pipeline.sqlite3')) as saved:
            reader.backup(saved)
        entries = []
        for ix, (src, (dst, _)) in enumerate(files.items()):
            # Hard links keep original bytes without duplicating large photos/videos.
            name = str(ix)
            if src.exists():
                os.link(src, backup/name)
            entries.append(dict(src=str(src), dst=str(dst), saved=name))
        missing_dirs = set()
        for dst, _ in files.values():
            directory = dst.parent
            while not directory.exists():
                missing_dirs.add(directory)
                directory = directory.parent
        dirs = [str(d) for d in sorted(missing_dirs, key=lambda d: (len(d.parts), str(d)))]
        (backup/'files.json').write_text(json.dumps(dict(db=str(dbpath), files=entries, created_dirs=dirs)))
        (backup/'pending').touch()
        try:
            for query, params in sql:
                if db.execute(query, params).rowcount != 1:
                    raise ValueError('Database row changed; rolling back')
            for src, (dst, content) in files.items():
                dst.parent.mkdir(parents=True, exist_ok=True)
                if content is None:
                    os.link(src, dst)
                else:
                    with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as out:
                        out.write(content)
                    if src.exists():
                        shutil.copymode(src, out.name)
                    os.replace(out.name, dst)
                if src != dst:
                    src.unlink()
            db.commit()
            (backup/'pending').unlink()
        except BaseException:
            db.rollback()
            restore(backup)
            (backup/'pending').unlink()
            raise
        print('Applied. Keep the backup until gallery and receipts are checked.')


if __name__ == '__main__':
    main()
