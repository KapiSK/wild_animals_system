import ast
import logging
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np


class PersonBoxes(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.raw = self.root / 'raw.jpg'
        self.assertTrue(cv2.imwrite(str(self.raw), np.zeros((160, 320, 3), dtype=np.uint8)))
        src = Path(__file__).resolve().parents[1] / 'server.py'
        tree = ast.parse(src.read_bytes())
        fn = next(node for node in tree.body if getattr(node, 'name', '') == '_analyze_image_for_cycle')
        self.model = Mock()
        ns = dict(os=os, cv2=cv2, re=re, model=self.model, TARGET_CLASSES=[0, 1],
                  logger=logging.getLogger(__name__), PROCESSED_DIR=str(self.root),
                  extract_cycle_id=lambda n: 'cam_1', get_camera_id=lambda n: n)
        filt = next(node for node in tree.body if getattr(node, 'name', '') == 'correct_vertical_stripes')
        exec(compile(ast.Module(body=[filt, fn], type_ignores=[]), str(src), 'exec'), ns)
        self.analyze = ns[fn.name]

    @patch.dict(os.environ, CLOUD_DESTRIPE_CAMERAS='cam')
    def test_stripes_without_detections(self):
        img = np.full((160, 320, 3), (40, 80, 120), dtype=np.uint8)
        img[:, ::4] += 12
        self.assertTrue(cv2.imwrite(str(self.raw), img))
        raw = self.raw.read_bytes()
        df = SimpleNamespace(iterrows=lambda: iter([]))
        self.model.return_value.pandas.return_value = SimpleNamespace(xyxy=[df], xyxyn=[df])
        for cam, source in [('other', 'pi'), ('cam', 'satos'), ('cam', 'pi')]:
            result = self.analyze(str(self.raw), cam + '_20261217072205_0026_3d.jpg', source)
            output = Path(result['annotated_path'])
            if cam == 'cam' and source == 'pi':
                rgb = self.model.call_args.args[0]
                self.assertGreater(rgb[:, :, 0].mean(), rgb[:, :, 2].mean())
                self.assertLess(cv2.imread(str(output))[:, :, 1].std(), img[:, :, 1].std())
            else:
                self.model.assert_called_with(str(self.raw))
                self.assertEqual(output.read_bytes(), raw)
            self.assertEqual(self.raw.read_bytes(), raw)

    def run_frame(self, source, classes):
        rows = [{'class': c, 'name': ['animal', 'person', 'vehicle'][c], 'confidence': .91,
                 'xmin': 10 + 100*c, 'xmax': 90 + 100*c, 'ymin': 0, 'ymax': 125}
                for c in classes]
        df = SimpleNamespace(iterrows=lambda: enumerate(rows))
        norm = SimpleNamespace(iloc=[dict(xmin=.1, ymin=0, xmax=.3, ymax=.8) for _ in rows])
        self.model.return_value.pandas.return_value = SimpleNamespace(xyxy=[df], xyxyn=[norm])
        result = self.analyze(str(self.raw), 'cam_20261216130000_1.jpg', source)
        img = cv2.imread(result['annotated_path'])
        self.assertGreater(int(img[60, 110, 1]), 150)
        self.assertLess(int(img[60, 210].max()), 40)
        return result, img

    def test_edge_person_only(self):
        result, _ = self.run_frame('pi', [1, 2])
        self.assertEqual(result['target_count'], 0)
        self.assertEqual(result['labels'], ['person'])
        self.assertEqual(result['person_conf'], .91)
        self.assertEqual(result['detections'], [])

    def test_edge_mixed(self):
        result, img = self.run_frame('pi', [0, 1])
        self.assertGreater(int(img[60, 10, 2]), 150)
        self.assertEqual(result['labels'], ['animal', 'person'])
        self.assertEqual(result['target_count'], 1)

    def test_satos_person(self):
        result, _ = self.run_frame('satos', [1])
        self.assertEqual(result['labels'], ['person'])
