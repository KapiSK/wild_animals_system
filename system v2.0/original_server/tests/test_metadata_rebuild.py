"""Metadata maintenance must retain evidence needed for historical classification."""
import ast
import os
from pathlib import Path
import re
from datetime import datetime
import unittest


class MetadataRebuildTests(unittest.TestCase):
    def test_rebuild_retains_detector_boxes_and_scores(self):
        source = Path(__file__).parents[1] / 'server.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                        and n.name == 'build_event_metadata_payload')
        filename = 'A_20261130120000_0001_1.jpg'
        detections = {filename: [{'label': 'animal', 'conf': .93, 'bbox': [.1, .2, .3, .4]}]}
        existing = {'detections': detections, 'speciesnet': {filename: {'status': 'pending'}}}
        namespace = {'os': os, 're': re, 'datetime': datetime,
                     'get_related_processed_images': lambda *_: ['A/' + filename],
                     'get_related_raw_images': lambda *_: ['A/' + filename],
                     'load_event_metadata': lambda *_: existing,
                     'get_video_relpaths_for_event': lambda *_: []}
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), 'exec'), namespace)
        result = namespace['build_event_metadata_payload']('A', 'event')
        self.assertEqual(result['detections'], detections)
        self.assertEqual(result['speciesnet'], existing['speciesnet'])
        self.assertEqual(result['cycle_time'], '2026/11/30 12:00:00')


if __name__ == '__main__':
    unittest.main()
