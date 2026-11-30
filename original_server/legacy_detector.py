"""Lazy CPU-only detector owned by the species child, never the live detector."""
from datetime import datetime, timezone
from pathlib import Path
import os


class LegacyDetector:
    def __init__(self):
        self.model = None
        self.path = Path(os.getenv('SPECIESNET_LEGACY_MD_MODEL', 'md_v5a.0.0.pt')).resolve()

    def detect(self, image_path, threshold):
        if self.model is None:
            if not self.path.is_file():
                raise FileNotFoundError('Legacy MD weights not found: ' + str(self.path))
            import yolov5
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
