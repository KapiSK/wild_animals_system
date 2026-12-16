"""Durable species jobs and isolated worker supervision (no ML imports)."""
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

logger = logging.getLogger(__name__)


def enabled():
    return os.getenv('SPECIESNET_ENABLED', 'true').lower() in ('1', 'true', 'yes')


def classification_progress(row, lookup):
    """Expose bounded job status, never raw worker errors or local paths."""
    progress = []
    for filename, result in row.get('speciesnet', {}).items():
        key = 'species:' + hashlib.sha256('\0'.join((row['camera_id'], row['event_id'], filename)).encode()).hexdigest()
        try:
            job = lookup(key)
        except Exception:
            job = None
        state = result.get('status', 'not_run')
        if job and job['state'] != 'done':
            state = 'processing' if job['state'] == 'working' else 'retry' if job.get('error') else 'queued'
        progress.append({'filename': filename, 'state': state,
                         'attempts': job.get('attempts', 0) if job else 0})
    return progress


def safe_id(value):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', value):
        raise ValueError('Invalid camera/event ID')
    return value


def result_directory(metadata_dir, camera, event):
    return Path(metadata_dir).parent / 'speciesnet_results' / safe_id(camera) / safe_id(event)


def read_results(metadata_dir, camera, event, initial=None):
    results = dict(initial or {})
    for path in result_directory(metadata_dir, camera, event).glob('*.json'):
        data = json.loads(path.read_text(encoding='utf-8'))
        results[data['filename']] = data['result']
    if initial and accepted(results):
        for name, result in results.items():
            if result.get('representative_only') and result.get('status') == 'pending':
                results[name] = {'status': 'skipped', 'detections': []}
    return results


def write_result(metadata_dir, payload, result):
    directory = result_directory(metadata_dir, payload['camera_id'], payload['event_id'])
    directory.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(payload['filename'].encode()).hexdigest() + '.json'
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory,
                                         suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            json.dump({'filename': payload['filename'], 'result': result}, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, directory / name)
        if os.name != 'nt':
            fd = os.open(str(directory), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def animal_score(result):
    return max((float(d.get('conf', 0)) for d in result.get('detections', [])
                if str(d.get('label', '')).lower() == 'animal' or
                (not d.get('label') and str(d.get('category')) == '0')), default=None)


def accepted(results):
    return any(d.get('accepted') for r in results.values() if r.get('status') == 'ok'
               for d in r.get('detections', []))


def schedule_cycle(store, metadata_dir, cycle, camera, event):
    """Re-evaluate after aggregation, late frames and durable worker retries."""
    if not enabled():
        return
    path = Path(metadata_dir) / safe_id(camera) / (safe_id(event) + '.json')
    if not path.is_file():
        return
    meta = json.loads(path.read_text(encoding='utf-8'))
    frames = meta.get('speciesnet', {})
    results = read_results(metadata_dir, camera, event, frames)
    if accepted(results):
        return
    candidates = []
    for row in store.images(cycle):
        result = row['result']
        if not result or result['filename'] not in frames:
            continue
        name = result['filename']
        previous = results[name]
        if previous.get('status') in ('ok', 'no_animals') or previous.get('error') == 'source_image_missing':
            continue
        score = animal_score(result)
        if score is not None:
            candidates.append((score, row))
    if candidates:
        # Store.images returns index order, so ties select the earliest frame.
        _, row = max(candidates, key=lambda pair: pair[0])
        enqueue_classification(store, camera, event, row['path'], row['result'], cycle)


def enqueue_classification(store, camera, event, image_path, result, cycle=None):
    if not enabled() or result.get('speciesnet', {}).get('status') in ('ok', 'no_animals'):
        return
    if animal_score(result) is None:
        return
    identity = '\0'.join((camera, event, result['filename']))
    key = 'species:' + hashlib.sha256(identity.encode()).hexdigest()
    store.enqueue(key, 'species', {
        'camera_id': safe_id(camera), 'event_id': safe_id(event),
        'filename': result['filename'], 'path': str(Path(image_path).resolve()),
        'detections': result.get('detections', []),
        **({'live_cycle': cycle} if cycle else {})})


async def consume_species(store, metadata_dir, payload, classifier, legacy_detector):
    cycle = payload.get('live_cycle')
    if not cycle:
        # Explicit historical backfills still classify each requested image.
        return await classify_job(metadata_dir, payload, classifier, legacy_detector)
    camera, event = payload['camera_id'], payload['event_id']
    previous = await asyncio.to_thread(read_results, metadata_dir, camera, event)
    if accepted(previous):
        return
    if previous.get(payload['filename'], {}).get('status') != 'ok':
        await classify_job(metadata_dir, payload, classifier, legacy_detector)
    # Queue a separate job before acknowledging this one. MD gets priority
    # between attempts, and a crash after writing the result is replayable.
    await asyncio.to_thread(schedule_cycle, store, metadata_dir, cycle, camera, event)


async def classify_job(metadata_dir, payload, classifier, legacy_detector=None):
    metadata = Path(metadata_dir) / safe_id(payload['camera_id']) / (safe_id(payload['event_id']) + '.json')
    if not metadata.is_file():
        # Event deleted while waiting; never recreate it.
        return
    if not Path(payload['path']).is_file():
        await asyncio.to_thread(write_result, metadata_dir, payload,
                                {'status': 'error', 'error': 'source_image_missing', 'detections': []})
        return
    recovery = None
    detections = payload['detections']
    if payload.get('recover_legacy'):
        previous = await asyncio.to_thread(read_results, metadata_dir, payload['camera_id'], payload['event_id'])
        recovery = previous.get(payload['filename'], {}).get('md_recovery')
        if recovery is None:
            if legacy_detector is None:
                raise RuntimeError('Legacy detector is unavailable')
            recovery = await asyncio.to_thread(legacy_detector.detect, payload['path'], payload['md_threshold'])
            recovery['legacy_summary'] = payload.get('legacy_summary', '')
            if not metadata.is_file():
                return
            await asyncio.to_thread(write_result, metadata_dir, payload,
                                    {'status': 'pending', 'md_recovery': recovery, 'detections': []})
        detections = recovery['detections']
    result = await asyncio.to_thread(classifier.classify, payload['path'], detections)
    if recovery is not None:
        result['md_recovery'] = recovery
    if not metadata.is_file():
        return
    await asyncio.to_thread(write_result, metadata_dir, payload, result)
    if result['status'] == 'error':
        # Shared durable worker renews leases and retries with exponential backoff.
        raise RuntimeError('SpeciesNet: ' + result.get('error', 'classification_failed'))


async def supervise_worker(database, metadata_dir):
    """One CPU-limited child per server process; never import server.py in child."""
    if not enabled():
        return
    from pipeline_common import Store
    store = Store(database)
    environment = os.environ.copy()
    threads = int(environment.get('SPECIESNET_CPU_THREADS', '1'))
    if threads < 1:
        raise ValueError('SPECIESNET_CPU_THREADS must be positive')
    for name in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        environment[name] = str(threads)
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
    while True:
        process = None
        try:
            if not await asyncio.to_thread(store.has_claimable, 'species'):
                await asyncio.sleep(5)
                continue
            process = await asyncio.create_subprocess_exec(
                sys.executable, str(Path(__file__).with_name('species_worker.py')),
                '--database', str(Path(database).resolve()), '--metadata-dir', str(Path(metadata_dir).resolve()),
                env=environment, **options)
            logger.info('SpeciesNet worker started (pid=%s)', process.pid)
            code = await process.wait()
            if code:
                logger.error('SpeciesNet worker exited (%s); checking queue again', code)
            else:
                logger.info('SpeciesNet worker released after idle timeout')
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception('Unable to start SpeciesNet worker; retrying')
        finally:
            if process is not None and process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=5)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
        await asyncio.sleep(5)
