"""Verified-key SFTP uploads; success requires the receiver's durable API receipt.

Remote directories/SSH accounts are provisioned separately. No host-key TOFU,
password fallback, HTTP fallback, or deletion of local source files is performed.
"""
import errno
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import time
import uuid

from transfer_protocol import validate_manifest


def config_from_env():
    return {'host': os.getenv('SFTP_HOST'), 'port': os.getenv('SFTP_PORT', '22'),
            'username': os.getenv('SFTP_USER'), 'key_filename': os.getenv('SFTP_KEY_FILE'),
            'known_hosts': os.getenv('SFTP_KNOWN_HOSTS'),
            'remote_root': os.getenv('SFTP_REMOTE_ROOT', '/transfer'),
            'passphrase': os.getenv('SFTP_KEY_PASSPHRASE') or None,
            'timeout': os.getenv('SFTP_TIMEOUT', '30'),
            'receipt_timeout': os.getenv('SFTP_RECEIPT_TIMEOUT', '120')}


def validate_config(config):
    result = dict(config)
    for key in ('host', 'username', 'key_filename', 'known_hosts'):
        if not result.get(key):
            raise ValueError('Missing SFTP setting: ' + key)
    result['port'] = int(result.get('port', 22))
    result['timeout'] = float(result.get('timeout', 30))
    result['receipt_timeout'] = float(result.get('receipt_timeout', 120))
    if not 1 <= result['port'] <= 65535:
        raise ValueError('Invalid SFTP port')
    for key in ('timeout', 'receipt_timeout'):
        if not 0 < result[key] <= 3600:
            raise ValueError('Invalid SFTP timeout')
    for key in ('key_filename', 'known_hosts'):
        result[key] = str(Path(result[key]).expanduser().resolve())
        if not Path(result[key]).is_file():
            raise ValueError('SFTP file is missing: ' + key)
    remote = PurePosixPath(result.get('remote_root', '/transfer'))
    if not remote.is_absolute() or '..' in remote.parts or '\\' in str(remote):
        raise ValueError('SFTP_REMOTE_ROOT must be an absolute path inside the SSH chroot')
    result['remote_root'] = str(remote)
    return result


def _read_json(sftp, path):
    with sftp.open(path, 'rb') as source:
        data = source.read(16385)
    if len(data) > 16384:
        raise ValueError('Remote status/receipt too large')
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError('Invalid remote status/receipt')
    return value


def _send(stream, manifest, config):
    import paramiko

    config = validate_config(config)
    receipt_id = validate_manifest(manifest)
    encoded = json.dumps(manifest, ensure_ascii=True, separators=(',', ':')).encode()
    if len(encoded) > 16384:
        raise ValueError('Manifest too large')
    root = PurePosixPath(config['remote_root'])
    token = uuid.uuid4().hex
    base = str(root / 'incoming' / token)
    # Fresh token per attempt avoids two concurrent retries rewriting one upload.
    # The API deduplicates by image identity + hash, independently of this token.
    with paramiko.SSHClient() as ssh:
        ssh.load_host_keys(config['known_hosts'])
        ssh.set_missing_host_key_policy(paramiko.RejectPolicy())
        ssh.connect(config['host'], port=config['port'], username=config['username'],
                    key_filename=config['key_filename'], passphrase=config.get('passphrase') or None,
                    look_for_keys=False, allow_agent=False, timeout=config['timeout'],
                    banner_timeout=config['timeout'], auth_timeout=config['timeout'])
        with ssh.open_sftp() as sftp:
            sftp.get_channel().settimeout(config['timeout'])
            status = _read_json(sftp, str(root / 'status.json'))
            epoch = status.get('utc_epoch')
            if (status.get('status') != 'ok' or type(epoch) not in (int, float)
                    or not -30 <= time.time() - epoch <= 60):
                raise RuntimeError('Receiver is unavailable or its status is stale; retaining upload')
            if status.get('role') != 'cloud' or manifest['kind'] not in status.get('kinds', []):
                raise RuntimeError('Expected a cloud SFTP inbox supporting this payload kind')
            deadline = time.monotonic() + config['receipt_timeout']
            def progress(sent, total):
                if time.monotonic() >= deadline:
                    raise TimeoutError('SFTP transfer budget exceeded')
            sftp.putfo(stream, base + '.data.part', file_size=manifest['size'], callback=progress, confirm=True)
            sftp.rename(base + '.data.part', base + '.data')
            with sftp.open(base + '.json.part', 'wb') as destination:
                destination.write(encoded)
            sftp.rename(base + '.json.part', base + '.ready')
            # A completed SSH write is not an application acknowledgement.
            while time.monotonic() < deadline:
                try:
                    receipt = _read_json(sftp, str(root / 'receipts' / (token + '.json')))
                except OSError as exc:
                    if exc.errno != errno.ENOENT:
                        raise
                else:
                    if (receipt.get('status') != 'ok' or receipt.get('sha256') != manifest['sha256']
                            or receipt.get('receipt_id') != receipt_id):
                        raise ValueError('Receiver returned a mismatched application receipt')
                    return receipt
                time.sleep(0.25)
            raise TimeoutError('SFTP application receipt timed out; retaining upload')


def send_sftp(path, manifest, config):
    """Send an existing file without changing it. Exceptions leave its job pending."""
    manifest = dict(manifest)
    with Path(path).open('rb') as stream:
        digest, size = hashlib.sha256(), 0
        while chunk := stream.read(64 * 1024):
            digest.update(chunk)
            size += len(chunk)
        if manifest.get('size', size) != size or manifest.get('sha256', digest.hexdigest()) != digest.hexdigest():
            raise ValueError('Local file no longer matches its queued manifest')
        manifest.update(version=1, size=size, sha256=digest.hexdigest())
        stream.seek(0)
        return _send(stream, manifest, config)


def send_sftp_json(payload, kind, config):
    data = json.dumps(payload, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode()
    manifest = {'version': 1, 'kind': kind, 'filename': kind + '.json',
                'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    return _send(io.BytesIO(data), manifest, config)
