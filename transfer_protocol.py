"""Version 1 file manifests shared by camera, edge sender and SFTP importers."""
import re

from pipeline_common import image_identity


LIMITS = {'image': 16 * 1024 * 1024, 'log': 2 * 1024 * 1024, 'heartbeat': 16384,
          'video': 256 * 1024 * 1024, 'telemetry': 16384}
ROLE_KINDS = {'edge': {'image', 'log'}, 'cloud': {'image', 'heartbeat', 'video', 'telemetry'}}
VIDEO_HEADERS = {'camera_id': 'X-Camera-Id', 'sequence': 'X-Sequence', 'event_id': 'X-Event-Id'}
IMAGE_HEADERS = {'captured_at': 'X-Captured-At', 'edge_received_at': 'X-Edge-Received-At',
                 'edge_decision': 'X-Edge-Decision', 'transfer_reason': 'X-Transfer-Reason'}


def validate_manifest(manifest, role=None):
    if not isinstance(manifest, dict) or manifest.get('version') != 1:
        raise ValueError('Unsupported manifest version')
    kind = manifest.get('kind')
    if kind not in LIMITS or (role is not None and kind not in ROLE_KINDS[role]):
        raise ValueError('Unsupported manifest kind for receiver role')
    size, digest = manifest.get('size'), manifest.get('sha256')
    if type(size) is not int or not 0 < size <= LIMITS[kind]:
        raise ValueError('Invalid file size')
    if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('Invalid SHA256')
    filename = manifest.get('filename')
    if (not isinstance(filename, str) or not filename or len(filename) > 240
            or filename in ('.', '..') or any(c in filename for c in '/\\\r\n\x00')):
        raise ValueError('Invalid filename')
    for name in IMAGE_HEADERS:
        if name in manifest and manifest[name] is not None:
            value = str(manifest[name])
            if len(value) > 256 or not value.isascii() or any(c in value for c in '\r\n\x00'):
                raise ValueError('Invalid image metadata')
    if kind == 'image':
        return image_identity(filename, manifest.get('cycle_id'), manifest.get('image_index'))[2]
    if kind == 'video':
        camera, sequence = manifest.get('camera_id'), manifest.get('sequence')
        if (not isinstance(camera, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', camera)
                or not isinstance(sequence, str) or not re.fullmatch(r'[0-9]{1,80}', sequence)
                or manifest.get('event_id') != camera + '_' + sequence
                or not filename.lower().endswith(('.mov', '.mp4'))):
            raise ValueError('Invalid video camera/event metadata')
        return 'video:' + camera + ':' + sequence
    return kind + ':' + digest
