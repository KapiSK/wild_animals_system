"""Validate and atomically persist camera routing changes."""
import json
import os
from pathlib import Path
import re
import tempfile
import threading

_lock = threading.Lock()


def save_mapping(filename, mapping):
    path = Path(filename)
    with _lock:
        previous = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        for source, camera in mapping.items():
            if not isinstance(camera, str):
                raise ValueError('管理用IDは文字列で指定してください')
            if previous.get(source) == camera:
                continue  # Preserve existing installations, including historical aliases.
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_:-]{0,127}', source):
                raise ValueError('送信元IDの形式が正しくありません')
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', camera) or camera == 'unknown':
                raise ValueError('管理用IDの形式が正しくありません')
            if source in previous:
                raise ValueError('登録後の管理用IDは変更できません。表示名を編集してください')
            if any(other != source and value == camera for other, value in mapping.items()):
                raise ValueError('管理用IDが重複しています')
        fd, temporary = tempfile.mkstemp(prefix='.camera-mapping-', dir=path.parent)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(mapping, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
