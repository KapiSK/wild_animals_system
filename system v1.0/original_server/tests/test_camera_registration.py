import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from original_server.camera_registration import save_mapping


class CameraRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'mapping.json'
        save_mapping(self.path, {'edge1': 'CAM_001'})

    def test_add_and_unregister_keep_other_camera(self):
        save_mapping(self.path, {'edge1': 'CAM_001', 'aa:bb:cc': 'CAM_002'})
        save_mapping(self.path, {'aa:bb:cc': 'CAM_002'})
        self.assertEqual(json.loads(self.path.read_text()), {'aa:bb:cc': 'CAM_002'})

    def test_reject_invalid_duplicate_and_rename_without_changing_file(self):
        original = self.path.read_bytes()
        for mapping in ({'edge1': 'CAM_001', 'edge2': 'CAM_001'},
                        {'edge1': 'CAM_002'}, {'../edge': 'CAM_002'},
                        {'edge2': '../outside'}, {'edge2': 'unknown'}, {'edge2': None}):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                save_mapping(self.path, mapping)
            self.assertEqual(self.path.read_bytes(), original)

    def test_replace_failure_preserves_existing_file_and_removes_temp(self):
        original = self.path.read_bytes()
        with patch('original_server.camera_registration.os.replace', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                save_mapping(self.path, {'edge1': 'CAM_001', 'edge2': 'CAM_002'})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_existing_aliases_are_preserved(self):
        legacy = {'edge1': 'CAM_001', 'edge2': 'CAM_001'}
        self.path.write_text(json.dumps(legacy))
        save_mapping(self.path, {**legacy, 'edge3': 'CAM_003'})
        self.assertEqual(json.loads(self.path.read_text())['edge3'], 'CAM_003')
