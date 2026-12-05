"""Lazy CPU-only detector owned by the species child, never the live detector."""
from datetime import datetime, timezone
from pathlib import Path
import os
from contextlib import contextmanager


@contextmanager
def trusted_md_checkpoint(torch, model_path):
    """Compatibility for the operator-installed MD checkpoint only.

    MD v5 stores a pickled model, not just tensors. Only use trusted weights.
    This runs in the sequential species child, never the realtime server.
    """
    original = torch.load
    expected = Path(model_path).resolve()

    def load(*args, **kwargs):
        source = args[0] if args else kwargs.get('f')
        if isinstance(source, (str, os.PathLike)) and Path(source).resolve() == expected:
            if 'weights_only' not in kwargs:
                kwargs['weights_only'] = False
        return original(*args, **kwargs)

    torch.load = load
    try:
        yield
    finally:
        torch.load = original


class LegacyDetector:
    def __init__(self):
        self.model = None
        self.path = Path(os.getenv('SPECIESNET_LEGACY_MD_MODEL', 'md_v5a.0.0.pt')).resolve()

    def detect(self, image_path, threshold):
        if self.model is None:
            if not self.path.is_file():
                raise FileNotFoundError('Legacy MD weights not found: ' + str(self.path))
            import yolov5
            import torch
            with trusted_md_checkpoint(torch, self.path):
                self.model = yolov5.load(str(self.path), device='cpu')
        self.model.conf = threshold
        output = self.model(str(image_path))
        detections = []
        for row in output.pandas().xyxyn[0].to_dict('records'):
            if int(row['class']) != 0:
                continue
            detections.append({'label': 'animal', 'category': 0, 'conf': float(row['confidence']),
                               'bbox': [float(row['xmin']), float(row['ymin']),
                                        float(row['xmax'] - row['xmin']), float(row['ymax'] - row['ymin'])]})
        return {'model': self.path.name, 'threshold': threshold, 'detections': detections,
                'detected_at': datetime.now(timezone.utc).isoformat()}
